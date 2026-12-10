"""Unit and closed-loop simulation tests for the Phase 3 baseline LKA controller."""

import dataclasses
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from controller import BaselineLKAConfig, BaselineLKAController, Controller
from controller.run_baseline import build_parser, main as run_baseline_main
from simulator import SimulationEngine, run_simulation
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import Observation, ScenarioConfig, SimulationStatus

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---- Initialization and configuration ---------------------------------------


def test_controller_initialization_defaults_and_interface():
    ctrl = BaselineLKAController()
    assert isinstance(ctrl, Controller)
    assert issubclass(BaselineLKAController, Controller)
    assert ctrl.name == "baseline_lka"
    assert ctrl.config.k_lat == 0.15
    assert ctrl.config.k_heading == 1.2
    assert ctrl.config.max_steering_angle_rad == DEFAULT_CONFIG.max_steering_angle_rad
    assert ctrl.last_steering_rad == 0.0


def test_controller_initialization_custom_config_and_overrides():
    cfg = BaselineLKAConfig(k_lat=0.2, k_heading=1.5, max_steering_angle_rad=0.4, name="custom_lka")
    ctrl = BaselineLKAController(cfg)
    assert ctrl.config == cfg
    assert ctrl.name == "custom_lka"

    overridden = BaselineLKAController(cfg, k_lat=0.1, name="tuned")
    assert overridden.config.k_lat == 0.1
    assert overridden.config.k_heading == 1.5
    assert overridden.config.max_steering_angle_rad == 0.4
    assert overridden.name == "tuned"

    with pytest.raises(dataclasses.FrozenInstanceError):
        ctrl.config.k_lat = 0.5


@pytest.mark.parametrize("bad_kwargs", [
    {"k_lat": 0.0},
    {"k_lat": -0.1},
    {"k_lat": float("nan")},
    {"k_lat": float("inf")},
    {"k_heading": 0.0},
    {"k_heading": -1.0},
    {"k_heading": float("nan")},
    {"max_steering_angle_rad": 0.0},
    {"max_steering_angle_rad": -0.2},
    {"max_steering_angle_rad": math.pi / 2.0},
    {"name": ""},
    {"name": "   "},
])
def test_invalid_config_values_rejected(bad_kwargs):
    with pytest.raises(ValueError):
        BaselineLKAConfig(**bad_kwargs)


@pytest.mark.parametrize("bad_kwargs", [
    {"k_lat": True},
    {"k_lat": "0.1"},
    {"k_heading": None},
    {"max_steering_angle_rad": False},
    {"name": 123},
])
def test_invalid_config_types_rejected(bad_kwargs):
    with pytest.raises((TypeError, ValueError)):
        BaselineLKAConfig(**bad_kwargs)


def test_controller_rejects_invalid_config_object():
    with pytest.raises(TypeError):
        BaselineLKAController(config={"k_lat": 0.1})


# ---- Observation handling and steering math ---------------------------------


def test_zero_error_produces_exact_zero_steering():
    ctrl = BaselineLKAController()
    cmd = ctrl.steer(Observation(lateral_error=0.0, heading_error=0.0, sensor_valid=True), 20.0)
    assert isinstance(cmd, float)
    assert cmd == 0.0
    assert math.copysign(1.0, cmd) == 1.0  # +0.0, not -0.0


def test_valid_observation_exact_control_law_and_no_mutation():
    ctrl = BaselineLKAController(k_lat=0.2, k_heading=1.0)
    obs = Observation(lateral_error=0.5, heading_error=0.1, sensor_valid=True)
    cmd = ctrl.steer(obs, speed_mps=20.0)
    expected = -(0.2 * 0.5 + 1.0 * 0.1)
    assert math.isclose(cmd, expected, rel_tol=0.0, abs_tol=1e-12)
    assert ctrl.last_steering_rad == cmd
    assert obs.lateral_error == 0.5 and obs.heading_error == 0.1 and obs.sensor_valid is True


def test_corrective_steering_for_positive_and_negative_lateral_error():
    ctrl = BaselineLKAController()
    # Positive lateral error = left of centre -> negative steering (turn right).
    cmd_left_offset = ctrl.steer(Observation(lateral_error=0.8, heading_error=0.0), 20.0)
    assert cmd_left_offset < 0.0

    # Negative lateral error = right of centre -> positive steering (turn left).
    cmd_right_offset = ctrl.steer(Observation(lateral_error=-0.8, heading_error=0.0), 20.0)
    assert cmd_right_offset > 0.0
    assert math.isclose(cmd_left_offset, -cmd_right_offset, abs_tol=1e-12)


def test_heading_error_correction_and_angle_wrapping():
    ctrl = BaselineLKAController(k_lat=0.1, k_heading=0.5)
    # Positive heading error = pointing left -> negative steering (turn right).
    assert ctrl.steer(Observation(lateral_error=0.0, heading_error=0.2), 20.0) < 0.0
    # Negative heading error = pointing right -> positive steering (turn left).
    assert ctrl.steer(Observation(lateral_error=0.0, heading_error=-0.2), 20.0) > 0.0

    # Wrapping consistency: +2*pi + 0.1 wraps to +0.1; 1.75*pi wraps to -0.25*pi.
    wrapped_pos = ctrl.steer(Observation(0.0, 2.0 * math.pi + 0.1), 20.0)
    direct_pos = ctrl.steer(Observation(0.0, 0.1), 20.0)
    assert math.isclose(wrapped_pos, direct_pos, abs_tol=1e-12)

    wrapped_neg = ctrl.steer(Observation(0.0, 1.75 * math.pi), 20.0)
    direct_neg = ctrl.steer(Observation(0.0, -0.25 * math.pi), 20.0)
    assert math.isclose(wrapped_neg, direct_neg, abs_tol=1e-12)


def test_steering_saturation_respects_configured_limits():
    limit = 0.35
    ctrl = BaselineLKAController(k_lat=0.5, k_heading=2.0, max_steering_angle_rad=limit)
    assert ctrl.steer(Observation(lateral_error=5.0, heading_error=1.0), 20.0) == -limit
    assert ctrl.steer(Observation(lateral_error=-5.0, heading_error=-1.0), 20.0) == limit


def test_invalid_observation_and_speed_inputs():
    ctrl = BaselineLKAController()

    with pytest.raises(TypeError):
        ctrl.steer({"lateral_error": 0.1, "heading_error": 0.0}, 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0, sensor_valid=1), 20.0)  # non-bool sensor_valid
    with pytest.raises(TypeError):
        ctrl.steer(Observation("0.1", 0.0), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, False), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0), True)

    with pytest.raises(ValueError):
        ctrl.steer(Observation(float("nan"), 0.0), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, float("inf")), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0), -1.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0), float("nan"))

    # Untrusted sensor observation (sensor_valid=False) uses neutral steering fallback (0.0 rad).
    assert ctrl.steer(Observation(lateral_error=1.5, heading_error=0.4, sensor_valid=False), 20.0) == 0.0
    assert ctrl.steer(Observation(lateral_error=float("nan"), heading_error=0.0, sensor_valid=False), 20.0) == 0.0


def test_reset_clears_diagnostic_state():
    ctrl = BaselineLKAController()
    cmd = ctrl.steer(Observation(0.5, 0.1), 20.0)
    assert cmd != 0.0 and ctrl.last_steering_rad == cmd
    ctrl.reset()
    assert ctrl.last_steering_rad == 0.0


# ---- Closed-loop simulations ------------------------------------------------


@pytest.mark.parametrize("init_lat,init_head", [
    (1.0, 0.0),     # starting left of centre
    (-1.0, 0.0),    # starting right of centre
    (0.0, 0.2),     # positive heading error
    (0.0, -0.2),    # negative heading error
    (0.8, 0.15),    # combined offset and heading error
])
def test_straight_road_closed_loop_convergence(init_lat, init_head):
    scenario = ScenarioConfig(
        scenario_id="straight_lka",
        road_type="straight",
        speed=20.0,
        lane_width=3.5,
        curvature=0.0,
        initial_lateral_position=init_lat,
        initial_heading=init_head,
    )
    cfg = SimulationConfig(duration_s=15.0)
    ctrl = BaselineLKAController(max_steering_angle_rad=cfg.max_steering_angle_rad)

    result = run_simulation(scenario, ctrl, cfg)
    df = result.telemetry

    assert result.simulation_status is SimulationStatus.COMPLETED
    assert result.controller_name == "baseline_lka"
    assert abs(df["lateral_error_m"].iloc[-1]) < 0.01
    assert abs(df["heading_error_rad"].iloc[-1]) < 0.01
    assert df["steering_angle_rad"].abs().max() <= cfg.max_steering_angle_rad
    # Verify no severe overshoot or late oscillation after settling (last 5 s).
    tail = df[df["time_s"] >= 10.0]
    assert tail["lateral_error_m"].abs().max() < 0.01


def test_straight_road_zero_initial_error_stays_centred():
    scenario = ScenarioConfig("straight_zero", "straight", speed=20.0, lane_width=3.5)
    result = run_simulation(scenario, BaselineLKAController(), SimulationConfig(duration_s=10.0))
    assert result.simulation_status is SimulationStatus.COMPLETED
    assert result.telemetry["lateral_error_m"].abs().max() == 0.0
    assert result.telemetry["heading_error_rad"].abs().max() == 0.0
    assert result.telemetry["steering_angle_rad"].abs().max() == 0.0


@pytest.mark.parametrize("curvature,init_lat,init_head", [
    (0.005, 0.6, 0.0),      # gentle left curve, left offset
    (-0.005, -0.6, 0.0),    # gentle right curve, right offset
    (0.01, -0.5, 0.05),     # moderate left curve
    (-0.01, 0.5, -0.05),    # moderate right curve
])
def test_curved_road_closed_loop_stays_in_lane(curvature, init_lat, init_head):
    scenario = ScenarioConfig(
        scenario_id="curved_lka",
        road_type="curved",
        speed=18.0,
        lane_width=3.5,
        curvature=curvature,
        initial_lateral_position=init_lat,
        initial_heading=init_head,
    )
    cfg = SimulationConfig(duration_s=20.0)
    ctrl = BaselineLKAController(max_steering_angle_rad=cfg.max_steering_angle_rad)

    result = run_simulation(scenario, ctrl, cfg)
    df = result.telemetry

    assert result.simulation_status is SimulationStatus.COMPLETED
    assert df["lateral_error_m"].abs().max() < scenario.lane_width / 2.0
    assert abs(df["lateral_error_m"].iloc[-1]) < 0.35
    assert abs(df["heading_error_rad"].iloc[-1]) < 0.05
    assert df["steering_angle_rad"].abs().max() <= cfg.max_steering_angle_rad
    # Verify late-run stability (no divergence or large oscillation in final 5 s).
    tail = df[df["time_s"] >= 15.0]
    assert (tail["lateral_error_m"].max() - tail["lateral_error_m"].min()) < 0.01


def test_deterministic_closed_loop_execution():
    scenario = ScenarioConfig(
        scenario_id="det_curve",
        road_type="curved",
        speed=20.0,
        lane_width=3.5,
        curvature=0.008,
        initial_lateral_position=0.7,
        initial_heading=-0.08,
    )
    cfg = SimulationConfig(duration_s=10.0)
    ctrl = BaselineLKAController()

    engine = SimulationEngine(scenario, cfg)
    first = engine.run(ctrl).telemetry
    second = engine.run(ctrl).telemetry
    third = run_simulation(scenario, BaselineLKAController(), cfg).telemetry

    pd.testing.assert_frame_equal(first, second)
    pd.testing.assert_frame_equal(first, third)


# ---- Architecture independence and CLI runner -------------------------------


def test_controller_package_does_not_import_simulator_pygame_or_streamlit():
    code = (
        "import sys; import controller; "
        "bad = [m for m in ('simulator', 'pygame', 'streamlit') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT))
    assert completed.returncode == 0


def test_run_baseline_cli_parser_and_execution(tmp_path, monkeypatch):
    args = build_parser().parse_args(["--curvature", "0.005", "--speed", "15", "--duration", "2.0"])
    assert args.curvature == 0.005 and args.speed == 15.0 and args.duration == 2.0

    assert run_baseline_main(["--duration", "2.0", "--lateral", "0.5"]) == 0
    assert run_baseline_main(["--lane-width", "-1"]) == 2
