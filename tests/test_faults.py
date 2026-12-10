"""Comprehensive unit and integration tests for Phase 6 fault injection."""

import dataclasses
import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from controller import BaselineLKAController, CandidateLKAController
from controller.base import Controller
from faults import (
    DEFAULT_FAULT_CONFIG,
    FaultActivation,
    FaultDefaults,
    FaultEvent,
    FaultInjectionConfig,
    FaultInjector,
    FaultType,
    FaultyLaneSensor,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
    fault_from_dict,
)
from scenarios import get_preset
from simulator import (
    ALL_TELEMETRY_COLUMNS,
    FAULT_TELEMETRY_COLUMNS,
    TELEMETRY_COLUMNS,
    LaneSensor,
    Road,
    SimulationEngine,
    run_simulation,
    save_result_csv,
    save_telemetry_csv,
)
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import Observation, ScenarioConfig, SimulationStatus, VehicleState

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHORT = SimulationConfig(duration_s=5.0)


class ConstantSteering(Controller):
    def __init__(self, steering_rad: float = 0.0) -> None:
        self._steering = steering_rad

    @property
    def name(self) -> str:
        return "constant_test"

    def steer(self, observation: Observation, speed_mps: float) -> float:
        return self._steering


def straight_scenario(**kwargs) -> ScenarioConfig:
    base = dict(scenario_id="straight_fault_t", road_type="straight", speed=20.0, lane_width=3.5)
    base.update(kwargs)
    return ScenarioConfig(**base)


def curved_scenario(**kwargs) -> ScenarioConfig:
    base = dict(
        scenario_id="curved_fault_t",
        road_type="curved",
        speed=20.0,
        lane_width=3.5,
        curvature=0.005,
    )
    base.update(kwargs)
    return ScenarioConfig(**base)


# ---- 1. Centralized defaults & serialization --------------------------------


def test_centralized_fault_defaults_and_override():
    assert DEFAULT_FAULT_CONFIG.start_time_s == 2.0
    assert DEFAULT_FAULT_CONFIG.duration_s == 2.0
    assert DEFAULT_FAULT_CONFIG.lateral_bias_m == 0.35
    assert DEFAULT_FAULT_CONFIG.heading_bias_rad == 0.03
    assert DEFAULT_FAULT_CONFIG.curvature_bias_1pm == 0.0025
    assert DEFAULT_FAULT_CONFIG.missing_data_fill_mode == "nan"
    assert DEFAULT_FAULT_CONFIG.missing_data_dropout_probability == 1.0
    assert DEFAULT_FAULT_CONFIG.signal_delay_s == 0.10
    assert DEFAULT_FAULT_CONFIG.random_seed == DEFAULT_CONFIG.random_seed

    custom = FaultDefaults(start_time_s=1.5, duration_s=4.0, signal_delay_s=0.20)
    assert custom.start_time_s == 1.5
    assert custom.duration_s == 4.0
    assert custom.signal_delay_s == 0.20

    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_FAULT_CONFIG.start_time_s = 10.0


def test_fault_config_dict_and_json_round_trip():
    cfg = FaultInjectionConfig(
        name="suite_profile",
        enabled=True,
        scenario_ids=("S1", "S3"),
        faults=(
            SensorBiasFault(
                fault_id="bias_1",
                lateral_bias_m=0.25,
                heading_bias_rad=-0.02,
                curvature_bias_1pm=0.001,
                start_time_s=1.0,
                duration_s=2.0,
            ),
            MissingDataFault(
                fault_id="drop_1",
                fill_mode="hold_last",
                dropout_probability=0.5,
                seed=7,
                activation=FaultActivation.when_distance_x_ge(30.0, duration_s=1.0),
            ),
            SignalDelayFault(
                fault_id="delay_1",
                delay_s=0.08,
                start_time_s=0.5,
                duration_s=None,
            ),
        ),
    )
    payload = json.loads(json.dumps(cfg.to_dict()))
    restored = FaultInjectionConfig.from_dict(payload)
    assert restored == cfg
    assert fault_from_dict(cfg.faults[0].to_dict()) == cfg.faults[0]


# ---- 2. Invalid configuration & input validation ----------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(start_time_s=-0.1),
        dict(start_time_s=float("nan")),
        dict(duration_s=0.0),
        dict(duration_s=-1.0),
        dict(duration_s=float("inf")),
        dict(lateral_bias_m=0.0),
        dict(heading_bias_rad=0.0),
        dict(curvature_bias_1pm=0.0),
        dict(missing_data_fill_mode="interpolate"),
        dict(missing_data_dropout_probability=0.0),
        dict(missing_data_dropout_probability=1.2),
        dict(signal_delay_s=0.0),
        dict(random_seed=-1),
    ],
)
def test_invalid_fault_defaults_rejected(kwargs):
    with pytest.raises(ValueError):
        FaultDefaults(**kwargs)


def test_invalid_fault_specifications_rejected():
    # Zero bias across all channels is invalid.
    with pytest.raises(ValueError):
        SensorBiasFault()
    with pytest.raises(ValueError):
        SensorBiasFault(lateral_bias_m=float("nan"))
    with pytest.raises(TypeError):
        SensorBiasFault(lateral_bias_m=True)
    with pytest.raises(TypeError):
        SensorBiasFault(lateral_bias_m=0.2, enabled="yes")
    with pytest.raises(ValueError):
        SensorBiasFault(lateral_bias_m=0.2, fault_id="   ")
    with pytest.raises(ValueError):
        SensorBiasFault(lateral_bias_m=0.2, start_time_s=-1.0)
    with pytest.raises(ValueError):
        SensorBiasFault(lateral_bias_m=0.2, duration_s=0.0)
    with pytest.raises(TypeError):
        SensorBiasFault(lateral_bias_m=0.2, activation="at_2s")

    # MissingDataFault validation.
    with pytest.raises(ValueError):
        MissingDataFault(fill_mode="bad")
    with pytest.raises(ValueError):
        MissingDataFault(dropout_probability=0.0)
    with pytest.raises(ValueError):
        MissingDataFault(dropout_probability=1.1)
    with pytest.raises(TypeError):
        MissingDataFault(seed=True)
    with pytest.raises(ValueError):
        MissingDataFault(seed=-5)

    # SignalDelayFault validation.
    with pytest.raises(ValueError):
        SignalDelayFault(delay_s=0.0)
    with pytest.raises(ValueError):
        SignalDelayFault(delay_s=-0.1)
    with pytest.raises(ValueError):
        SignalDelayFault(delay_s=float("inf"))

    # Delay smaller than simulator timestep must fail in injector/engine.
    with pytest.raises(ValueError):
        FaultInjector(SignalDelayFault(delay_s=0.005), time_step_s=0.02)
    with pytest.raises(ValueError):
        SimulationEngine(straight_scenario(), SHORT, faults=SignalDelayFault(delay_s=0.005))

    # FaultActivation validation.
    with pytest.raises(ValueError):
        FaultActivation(trigger_type="unknown")
    with pytest.raises(ValueError):
        FaultActivation.when_abs_lateral_error_ge(-0.1)
    with pytest.raises(TypeError):
        FaultActivation.at_step(True)

    # FaultInjectionConfig validation.
    with pytest.raises(ValueError):
        FaultInjectionConfig(
            faults=(
                SensorBiasFault(fault_id="dup", lateral_bias_m=0.1),
                MissingDataFault(fault_id="dup"),
            )
        )
    with pytest.raises(ValueError):
        FaultInjectionConfig(scenario_ids=())
    with pytest.raises(ValueError):
        FaultInjectionConfig(scenario_ids=("S1",), disabled_scenario_ids=("S1",))
    with pytest.raises(TypeError):
        FaultInjectionConfig(faults="not_a_fault")


def test_fault_injector_runtime_and_engine_binding_validation():
    injector = FaultInjector(
        SensorBiasFault(lateral_bias_m=0.2),
        time_step_s=0.02,
        scenario_id="S1",
    )
    state = VehicleState(0.0, 0.0, 0.0, 20.0)
    obs = Observation(0.0, 0.0, True, 0.0)

    # Skipping step 0 raises ValueError.
    with pytest.raises(ValueError):
        injector.apply(1, 0.02, state, obs)

    # Mismatched time_step_s or scenario_id rejected by SimulationEngine.
    with pytest.raises(ValueError):
        SimulationEngine(straight_scenario(scenario_id="S1"), SimulationConfig(time_step_s=0.05, duration_s=1.0), faults=injector)
    with pytest.raises(ValueError):
        SimulationEngine(straight_scenario(scenario_id="S2"), SHORT, faults=injector)

    with pytest.raises(TypeError):
        FaultyLaneSensor("not_a_sensor", injector)
    with pytest.raises(TypeError):
        FaultyLaneSensor(LaneSensor(Road(3.5)), "not_an_injector")


# ---- 3. Individual fault types ----------------------------------------------


def test_sensor_bias_fault_offsets_and_recovery():
    cfg = SimulationConfig(duration_s=5.0)
    bias = SensorBiasFault(
        lateral_bias_m=0.35,
        heading_bias_rad=-0.04,
        curvature_bias_1pm=0.002,
        start_time_s=1.0,
        duration_s=2.0,
    )
    matched_delta = math.atan(cfg.wheelbase_m * 0.005)
    result = run_simulation(curved_scenario(), ConstantSteering(matched_delta), cfg, faults=bias)
    assert result.simulation_status is SimulationStatus.COMPLETED
    df = result.telemetry

    before = df[df["time_s"] < 1.0 - 1e-9]
    active = df[(df["time_s"] >= 1.0 - 1e-9) & (df["time_s"] < 3.0 - 1e-9)]
    after = df[df["time_s"] >= 3.0 - 1e-9]
    assert len(before) == 50
    assert len(active) == 100
    assert len(after) == 101

    assert not before["fault_active"].any()
    assert active["fault_active"].all()
    assert not after["fault_active"].any()

    assert (before["lateral_error_m"] - before["true_lateral_error_m"]).abs().max() == 0.0
    assert (active["lateral_error_m"] - active["true_lateral_error_m"] - 0.35).abs().max() < 1e-12
    assert (active["heading_error_rad"] - active["true_heading_error_rad"] + 0.04).abs().max() < 1e-12
    assert (after["lateral_error_m"] - after["true_lateral_error_m"]).abs().max() == 0.0


def test_missing_data_fault_fill_modes_and_intermittent_dropout():
    cfg = SimulationConfig(duration_s=3.0)
    scenario = straight_scenario(initial_lateral_position=0.3)

    # 1. Default "nan" fill mode.
    nan_res = run_simulation(
        scenario,
        ConstantSteering(0.0),
        cfg,
        faults=MissingDataFault(fill_mode="nan", start_time_s=1.0, duration_s=1.0),
    )
    df_nan = nan_res.telemetry
    active_nan = df_nan[df_nan["fault_active"]]
    inactive_nan = df_nan[~df_nan["fault_active"]]
    assert len(active_nan) == 50  # 1.0s / 0.02s
    assert (~active_nan["sensor_valid"]).all()
    assert active_nan["lateral_error_m"].isna().all()
    assert active_nan["heading_error_rad"].isna().all()
    assert active_nan["true_lateral_error_m"].notna().all()
    assert inactive_nan["sensor_valid"].all()

    # 2. "zero" fill mode.
    zero_res = run_simulation(
        scenario,
        ConstantSteering(0.0),
        cfg,
        faults=MissingDataFault(fill_mode="zero", start_time_s=1.0, duration_s=1.0),
    )
    active_zero = zero_res.telemetry[zero_res.telemetry["fault_active"]]
    assert (~active_zero["sensor_valid"]).all()
    assert (active_zero["lateral_error_m"] == 0.0).all()
    assert (active_zero["heading_error_rad"] == 0.0).all()

    # 3. "hold_last" fill mode with changing lateral error.
    drift_scenario = straight_scenario(initial_lateral_position=0.2, initial_heading=0.05)
    hold_res = run_simulation(
        drift_scenario,
        ConstantSteering(0.0),
        cfg,
        faults=MissingDataFault(fill_mode="hold_last", start_time_s=1.0, duration_s=1.0),
    )
    df_hold = hold_res.telemetry
    last_valid_lat = df_hold.loc[df_hold["time_s"] < 1.0 - 1e-9, "lateral_error_m"].iloc[-1]
    active_hold = df_hold[df_hold["fault_active"]]
    assert (~active_hold["sensor_valid"]).all()
    assert (active_hold["lateral_error_m"] - last_valid_lat).abs().max() < 1e-12
    # Vehicle physically kept drifting while held value stayed frozen.
    assert abs(active_hold["true_lateral_error_m"].iloc[-1] - last_valid_lat) > 0.5

    # 4. Intermittent dropout with seeded reproducibility.
    intermittent_a = MissingDataFault(
        fill_mode="nan",
        dropout_probability=0.5,
        seed=123,
        start_time_s=0.5,
        duration_s=2.0,
    )
    intermittent_b = MissingDataFault(
        fill_mode="nan",
        dropout_probability=0.5,
        seed=123,
        start_time_s=0.5,
        duration_s=2.0,
    )
    intermittent_c = MissingDataFault(
        fill_mode="nan",
        dropout_probability=0.5,
        seed=999,
        start_time_s=0.5,
        duration_s=2.0,
    )
    res_a = run_simulation(scenario, BaselineLKAController(), cfg, faults=intermittent_a)
    res_b = run_simulation(scenario, BaselineLKAController(), cfg, faults=intermittent_b)
    res_c = run_simulation(scenario, BaselineLKAController(), cfg, faults=intermittent_c)
    pd.testing.assert_frame_equal(res_a.telemetry, res_b.telemetry)
    active_a = res_a.telemetry[res_a.telemetry["fault_active"]]
    assert 0 < (~active_a["sensor_valid"]).sum() < len(active_a)
    assert not res_a.telemetry["sensor_valid"].equals(res_c.telemetry["sensor_valid"])


def test_signal_delay_fault_exact_lag_and_early_clamping():
    cfg = SimulationConfig(duration_s=2.0)  # 100 steps, dt = 0.02 s
    scenario = straight_scenario(initial_heading=0.05)  # lateral error grows linearly

    # Delay of 0.10 s = 5 steps starting at t = 0.40 s (step 20) for 0.60 s (30 steps).
    delay = SignalDelayFault(delay_s=0.10, start_time_s=0.40, duration_s=0.60)
    res = run_simulation(scenario, ConstantSteering(0.0), cfg, faults=delay)
    df = res.telemetry

    # During [0.40, 1.00) (steps 20..49), observation equals true value from 5 steps earlier.
    for step in range(20, 50):
        assert math.isclose(
            df.loc[step, "lateral_error_m"],
            df.loc[step - 5, "true_lateral_error_m"],
            abs_tol=1e-12,
        )
        assert math.isclose(
            df.loc[step, "heading_error_rad"],
            df.loc[step - 5, "true_heading_error_rad"],
            abs_tol=1e-12,
        )
    # At step 50 (t = 1.00 s), delay deactivated -> immediately current true value.
    assert math.isclose(
        df.loc[50, "lateral_error_m"],
        df.loc[50, "true_lateral_error_m"],
        abs_tol=1e-12,
    )

    # Delay active from t = 0.0 s clamps to step 0 before 5 steps of history exist.
    delay_t0 = SignalDelayFault(delay_s=0.10, start_time_s=0.0, duration_s=0.20)
    df_t0 = run_simulation(scenario, ConstantSteering(0.0), cfg, faults=delay_t0).telemetry
    for step in range(0, 6):
        assert math.isclose(df_t0.loc[step, "lateral_error_m"], df_t0.loc[0, "true_lateral_error_m"], abs_tol=1e-12)
    for step in range(6, 10):
        assert math.isclose(df_t0.loc[step, "lateral_error_m"], df_t0.loc[step - 5, "true_lateral_error_m"], abs_tol=1e-12)


# ---- 4. Activation conditions, duration & floating-point boundaries ---------


def test_time_duration_floating_point_precision_and_events():
    # Classic IEEE-754 trap: 0.1 + 0.2 == 0.30000000000000004.
    cfg = SimulationConfig(duration_s=1.0, time_step_s=0.02)
    fault = SensorBiasFault(lateral_bias_m=0.2, start_time_s=0.1, duration_s=0.2)
    engine = SimulationEngine(straight_scenario(), cfg, faults=fault)
    result = engine.run(ConstantSteering(0.0))
    df = result.telemetry

    # Exact 10 steps active: steps 5..14 (t = 0.10..0.28).
    assert int(df["fault_active"].sum()) == 10
    assert df.loc[5, "fault_activated"] == "sensor_bias"
    assert df.loc[15, "fault_deactivated"] == "sensor_bias"
    assert len(engine.fault_events) == 2
    assert engine.fault_events[0].event_type == "activated"
    assert engine.fault_events[0].step == 5
    assert engine.fault_events[1].event_type == "deactivated"
    assert engine.fault_events[1].step == 15


def test_indefinite_duration_and_non_time_activation_conditions():
    cfg = SimulationConfig(duration_s=3.0)

    # Step-based activation with indefinite duration (duration_s=None).
    step_fault = SensorBiasFault(
        fault_id="step_bias",
        lateral_bias_m=0.2,
        activation=FaultActivation.at_step(25, duration_s=None),
    )
    engine_step = SimulationEngine(straight_scenario(), cfg, faults=step_fault)
    df_step = engine_step.run(ConstantSteering(0.0)).telemetry
    assert not df_step.loc[:24, "fault_active"].any()
    assert df_step.loc[25:, "fault_active"].all()
    assert len(engine_step.fault_events) == 1  # activated only, never deactivated

    # Distance-x activation (speed = 20 m/s -> x = 20 m at t = 1.0 s, step 50).
    dist_fault = MissingDataFault(
        fault_id="dist_drop",
        activation=FaultActivation.when_distance_x_ge(20.0, duration_s=0.5),
    )
    df_dist = run_simulation(straight_scenario(), ConstantSteering(0.0), cfg, faults=dist_fault).telemetry
    assert df_dist.loc[df_dist["fault_activated"] == "dist_drop", "x_m"].iloc[0] >= 20.0
    assert int(df_dist["fault_active"].sum()) == 25  # 0.5 s / 0.02 s

    # Lateral-error threshold activation (latches once and does not re-trigger after deactivation).
    drift_scn = straight_scenario(initial_heading=0.02)
    lat_fault = SensorBiasFault(
        fault_id="lat_trigger",
        lateral_bias_m=0.1,
        activation=FaultActivation.when_abs_lateral_error_ge(0.25, duration_s=0.5),
    )
    engine_lat = SimulationEngine(drift_scn, cfg, faults=lat_fault)
    df_lat = engine_lat.run(ConstantSteering(0.0)).telemetry
    assert len(engine_lat.fault_events) == 2
    assert int(df_lat["fault_active"].sum()) == 25

    # Heading-error threshold and curvature threshold activations.
    head_fault = SensorBiasFault(
        fault_id="head_trigger",
        heading_bias_rad=0.02,
        activation=FaultActivation.when_abs_heading_error_ge(0.05, duration_s=0.4),
    )
    df_head = run_simulation(
        straight_scenario(initial_heading=0.06), ConstantSteering(0.0), cfg, faults=head_fault
    ).telemetry
    assert df_head.loc[0, "fault_activated"] == "head_trigger"
    assert int(df_head["fault_active"].sum()) == 20

    curv_fault = SignalDelayFault(
        fault_id="curv_delay",
        delay_s=0.06,
        activation=FaultActivation.when_abs_curvature_ge(0.004, duration_s=0.5),
    )
    df_curv = run_simulation(curved_scenario(curvature=0.005), ConstantSteering(0.0), cfg, faults=curv_fault).telemetry
    assert df_curv.loc[0, "fault_activated"] == "curv_delay"
    assert int(df_curv["fault_active"].sum()) == 25


# ---- 5. Multiple faults & composition rules -------------------------------


def test_multiple_faults_composition_and_sequencing():
    cfg = SimulationConfig(duration_s=4.0)
    scenario = straight_scenario(initial_heading=0.03)

    # Overlapping SensorBiasFaults add; SignalDelayFault runs before Bias;
    # MissingDataFault overrides sensor_valid=False over its shorter sub-window.
    faults = FaultInjectionConfig(
        faults=(
            SignalDelayFault(fault_id="delay", delay_s=0.06, start_time_s=0.5, duration_s=1.5),
            SensorBiasFault(fault_id="bias_a", lateral_bias_m=0.20, start_time_s=0.5, duration_s=2.0),
            SensorBiasFault(fault_id="bias_b", lateral_bias_m=0.10, start_time_s=1.0, duration_s=1.5),
            MissingDataFault(fault_id="drop", fill_mode="nan", start_time_s=1.2, duration_s=0.4),
        )
    )
    df = run_simulation(scenario, ConstantSteering(0.0), cfg, faults=faults).telemetry

    # At step 30 (t = 0.60 s): delay (3 steps) + bias_a (+0.20 m) active.
    assert df.loc[30, "active_faults"] == "delay,bias_a"
    assert math.isclose(df.loc[30, "lateral_error_m"], df.loc[27, "true_lateral_error_m"] + 0.20, abs_tol=1e-12)

    # At step 55 (t = 1.10 s): delay (3 steps) + bias_a (+0.20 m) + bias_b (+0.10 m) active.
    assert df.loc[55, "active_faults"] == "delay,bias_a,bias_b"
    assert math.isclose(df.loc[55, "lateral_error_m"], df.loc[52, "true_lateral_error_m"] + 0.30, abs_tol=1e-12)

    # At step 65 (t = 1.30 s): MissingDataFault dominates -> sensor_valid=False, NaN output.
    assert df.loc[65, "active_faults"] == "delay,bias_a,bias_b,drop"
    assert bool(df.loc[65, "sensor_valid"]) is False
    assert math.isnan(df.loc[65, "lateral_error_m"])

    # At step 110 (t = 2.20 s): delay and drop have deactivated; only bias_a + bias_b remain.
    assert df.loc[110, "active_faults"] == "bias_a,bias_b"
    assert bool(df.loc[110, "sensor_valid"]) is True
    assert math.isclose(df.loc[110, "lateral_error_m"], df.loc[110, "true_lateral_error_m"] + 0.30, abs_tol=1e-12)

    # Multiple overlapping SignalDelayFaults use the maximum active delay.
    overlap_delays = (
        SignalDelayFault(fault_id="d_short", delay_s=0.04, start_time_s=0.5, duration_s=1.0),
        SignalDelayFault(fault_id="d_long", delay_s=0.10, start_time_s=0.8, duration_s=0.4),
    )
    df_delay = run_simulation(scenario, ConstantSteering(0.0), cfg, faults=overlap_delays).telemetry
    # At step 30 (t = 0.60 s): before d_long activates, only d_short is active -> 2 steps (0.04 s).
    assert df_delay.loc[30, "active_faults"] == "d_short"
    assert math.isclose(df_delay.loc[30, "lateral_error_m"], df_delay.loc[28, "true_lateral_error_m"], abs_tol=1e-12)
    # At step 45 (t = 0.90 s): both active -> max delay = 5 steps (0.10 s).
    assert df_delay.loc[45, "active_faults"] == "d_short,d_long"
    assert math.isclose(df_delay.loc[45, "lateral_error_m"], df_delay.loc[40, "true_lateral_error_m"], abs_tol=1e-12)
    # At step 65 (t = 1.30 s): after d_long deactivates (at 1.20 s), d_short still applies -> 2 steps (0.04 s).
    assert df_delay.loc[65, "active_faults"] == "d_short"
    assert math.isclose(df_delay.loc[65, "lateral_error_m"], df_delay.loc[63, "true_lateral_error_m"], abs_tol=1e-12)
    # At step 80 (t = 1.60 s): after both deactivate (d_short ends at 1.50 s), current true observation is returned.
    assert df_delay.loc[80, "active_faults"] == ""
    assert bool(df_delay.loc[80, "fault_active"]) is False
    assert math.isclose(df_delay.loc[80, "lateral_error_m"], df_delay.loc[80, "true_lateral_error_m"], abs_tol=1e-12)


# ---- 6. Disabled faults, per-scenario control & repeatability --------------


def test_disabled_faults_and_per_scenario_enable_disable():
    cfg = SimulationConfig(duration_s=5.0)
    s1 = get_preset("S1")
    s3 = get_preset("S3")

    # Baseline runs with faults=None use exact Phase 2 TELEMETRY_COLUMNS.
    clean_s1 = run_simulation(s1, BaselineLKAController(), cfg)
    clean_s3 = run_simulation(s3, BaselineLKAController(), cfg)
    assert list(clean_s1.telemetry.columns) == list(TELEMETRY_COLUMNS)

    # Disabled FaultInjectionConfig produces identical vehicle trajectory & steering.
    disabled_cfg = FaultInjectionConfig(
        enabled=False,
        faults=(SensorBiasFault(lateral_bias_m=0.5, start_time_s=0.5, duration_s=2.0),),
    )
    dis_s1 = run_simulation(s1, BaselineLKAController(), cfg, faults=disabled_cfg)
    assert list(dis_s1.telemetry.columns) == list(ALL_TELEMETRY_COLUMNS)
    assert not dis_s1.telemetry["fault_active"].any()
    pd.testing.assert_frame_equal(dis_s1.telemetry[list(TELEMETRY_COLUMNS)], clean_s1.telemetry)

    # Per-scenario selection: enabled for S3, disabled for S1.
    per_scenario = FaultInjectionConfig(
        scenario_ids=("S3",),
        faults=(SensorBiasFault(lateral_bias_m=0.4, start_time_s=1.0, duration_s=2.0),),
    )
    res_s1 = run_simulation(s1, CandidateLKAController(), cfg, faults=per_scenario)
    res_s3 = run_simulation(s3, CandidateLKAController(), cfg, faults=per_scenario)
    clean_cand_s1 = run_simulation(s1, CandidateLKAController(), cfg)
    assert not res_s1.telemetry["fault_active"].any()
    pd.testing.assert_frame_equal(res_s1.telemetry[list(TELEMETRY_COLUMNS)], clean_cand_s1.telemetry)
    assert res_s3.telemetry["fault_active"].any()

    # disabled_scenario_ids disables a specific scenario while leaving others enabled.
    deny_cfg = FaultInjectionConfig(
        disabled_scenario_ids=("S1",),
        faults=(MissingDataFault(start_time_s=1.0, duration_s=1.0),),
    )
    assert not deny_cfg.is_enabled_for_scenario("S1")
    assert deny_cfg.is_enabled_for_scenario("S3")

    # Individual fault enabled=False acts as disabled.
    indiv_disabled = SensorBiasFault(lateral_bias_m=0.4, enabled=False)
    res_indiv = run_simulation(s1, BaselineLKAController(), cfg, faults=indiv_disabled)
    assert not res_indiv.telemetry["fault_active"].any()
    pd.testing.assert_frame_equal(res_indiv.telemetry[list(TELEMETRY_COLUMNS)], clean_s1.telemetry)


def test_deterministic_repeatable_runs_and_engine_reset():
    cfg = SimulationConfig(duration_s=5.0)
    scenario = get_preset("S4")
    faults = FaultInjectionConfig(
        faults=(
            SensorBiasFault(fault_id="b1", lateral_bias_m=0.25, start_time_s=1.0, duration_s=1.5),
            MissingDataFault(fault_id="m1", dropout_probability=0.3, seed=77, start_time_s=2.0, duration_s=1.0),
            SignalDelayFault(fault_id="d1", delay_s=0.08, start_time_s=3.0, duration_s=1.0),
        )
    )
    first = run_simulation(scenario, CandidateLKAController(), cfg, faults=faults).telemetry
    second = run_simulation(scenario, CandidateLKAController(), cfg, faults=faults).telemetry
    pd.testing.assert_frame_equal(first, second)

    engine = SimulationEngine(scenario, cfg, faults=faults)
    run_a = engine.run(BaselineLKAController()).telemetry
    events_a = engine.fault_events
    run_b = engine.run(BaselineLKAController()).telemetry
    events_b = engine.fault_events
    pd.testing.assert_frame_equal(run_a, run_b)
    assert events_a == events_b


# ---- 7. Integration with both LKA controllers & physics separation ---------


@pytest.mark.parametrize("controller_cls", [BaselineLKAController, CandidateLKAController])
def test_both_controllers_respond_to_all_fault_types(controller_cls):
    cfg = SimulationConfig(duration_s=6.0)
    scenario = get_preset("S3")  # gentle curve

    # Sensor bias shifts steady-state tracking away from lane centre.
    bias_res = run_simulation(
        scenario,
        controller_cls(),
        cfg,
        faults=SensorBiasFault(lateral_bias_m=0.40, start_time_s=1.0, duration_s=3.0),
    )
    assert bias_res.simulation_status is SimulationStatus.COMPLETED
    active_bias = bias_res.telemetry[bias_res.telemetry["fault_active"]]
    assert active_bias["true_lateral_error_m"].abs().max() > 0.2

    # Missing data causes neutral steering (0.0 rad) during dropout window.
    drop_res = run_simulation(
        scenario,
        controller_cls(),
        cfg,
        faults=MissingDataFault(fill_mode="nan", start_time_s=1.0, duration_s=1.0),
    )
    df_drop = drop_res.telemetry
    dropped_rows = df_drop[~df_drop["sensor_valid"]]
    assert len(dropped_rows) > 0
    # Ignore final terminal row when checking active command steps.
    assert (dropped_rows.iloc[:-1]["steering_angle_rad"] == 0.0).all()

    # Signal delay runs cleanly without errors on both controllers.
    delay_res = run_simulation(
        scenario,
        controller_cls(),
        cfg,
        faults=SignalDelayFault(delay_s=0.10, start_time_s=1.0, duration_s=2.0),
    )
    assert delay_res.simulation_status in (
        SimulationStatus.COMPLETED,
        SimulationStatus.TERMINATED_EARLY,
    )
    assert delay_res.telemetry["fault_active"].any()


def test_curvature_bias_affects_candidate_feedforward_only():
    cfg = SimulationConfig(duration_s=2.0)
    scenario = straight_scenario()
    curv_bias = SensorBiasFault(curvature_bias_1pm=0.01, start_time_s=0.0, duration_s=1.0)

    base_res = run_simulation(scenario, BaselineLKAController(), cfg, faults=curv_bias)
    cand_res = run_simulation(scenario, CandidateLKAController(), cfg, faults=curv_bias)

    # Baseline ignores curvature -> zero steering on straight centreline.
    assert base_res.telemetry["steering_angle_rad"].abs().max() == 0.0
    # Candidate uses curvature feedforward -> steers left despite zero true curvature.
    assert cand_res.telemetry["steering_angle_rad"].iloc[0] > 0.0


def test_fault_injection_is_separated_from_vehicle_physics_offroad_check():
    cfg = SimulationConfig(duration_s=2.0)

    # 1. Huge sensor bias (+5.0 m > offroad limit) while vehicle stays physically at y=0
    #    must NOT trigger false TERMINATED_EARLY.
    huge_bias = SensorBiasFault(lateral_bias_m=5.0, start_time_s=0.5, duration_s=0.5)
    bias_res = run_simulation(straight_scenario(), ConstantSteering(0.0), cfg, faults=huge_bias)
    assert bias_res.simulation_status is SimulationStatus.COMPLETED
    assert bias_res.telemetry["true_lateral_error_m"].abs().max() == 0.0

    # 2. Missing data with fill_mode="zero" reporting lateral_error_m=0.0 must STILL
    #    terminate early when the physical vehicle leaves the lane!
    drifting = straight_scenario(initial_heading=0.3)
    zero_drop = MissingDataFault(fill_mode="zero", start_time_s=0.0, duration_s=None)
    drop_res = run_simulation(drifting, BaselineLKAController(), cfg, faults=zero_drop)
    assert drop_res.simulation_status is SimulationStatus.TERMINATED_EARLY
    assert (drop_res.telemetry["lateral_error_m"] == 0.0).all()
    assert abs(drop_res.telemetry["true_lateral_error_m"].iloc[-1]) > (3.5 / 2.0 + cfg.offroad_margin_m)
    assert drop_res.telemetry["fault_activated"].iloc[0] == "missing_data"


# ---- 8. Standalone sensor wrapper, CSV saving & package isolation ----------


def test_faulty_lane_sensor_wrapper_and_csv_persistence(tmp_path):
    road = Road(3.5)
    base = LaneSensor(road)
    injector = FaultInjector(SensorBiasFault(lateral_bias_m=0.5, start_time_s=0.02, duration_s=0.04), time_step_s=0.02)
    wrapped = FaultyLaneSensor(base, injector)
    assert wrapped.road is road

    state = VehicleState(0.0, 0.1, 0.0, 20.0)
    obs0 = wrapped.observe(state)
    obs1 = wrapped.observe(state)
    obs2 = wrapped.observe(state)
    obs3 = wrapped.observe(state)
    assert math.isclose(obs0.lateral_error, 0.1, abs_tol=1e-12)
    assert math.isclose(obs1.lateral_error, 0.6, abs_tol=1e-12)
    assert math.isclose(obs2.lateral_error, 0.6, abs_tol=1e-12)
    assert math.isclose(obs3.lateral_error, 0.1, abs_tol=1e-12)
    assert len(wrapped.events) == 2

    # Save fault telemetry CSV and reload all columns cleanly.
    res = run_simulation(
        straight_scenario(),
        BaselineLKAController(),
        SimulationConfig(duration_s=1.0),
        faults=SensorBiasFault(lateral_bias_m=0.35, start_time_s=0.2, duration_s=0.4),
    )
    csv_path = save_result_csv(res, tmp_path)
    reloaded = pd.read_csv(csv_path, keep_default_na=False)
    assert list(reloaded.columns) == list(ALL_TELEMETRY_COLUMNS)
    assert any(col in reloaded.columns for col in FAULT_TELEMETRY_COLUMNS)

    # Plain 9-column telemetry CSV still writes exact 9 columns.
    plain_res = run_simulation(straight_scenario(), BaselineLKAController(), SimulationConfig(duration_s=0.5))
    plain_path = save_telemetry_csv(plain_res.telemetry, tmp_path / "plain.csv")
    plain_reloaded = pd.read_csv(plain_path)
    assert list(plain_reloaded.columns) == list(TELEMETRY_COLUMNS)


def test_faults_package_is_independent_of_simulator_and_controllers():
    code = (
        "import sys; "
        "import faults; "
        "bad = [m for m in ('simulator', 'controller', 'scenarios', 'pygame', 'streamlit') "
        "if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "sys.exit(1 if bad else 0)"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT))
    assert completed.returncode == 0
