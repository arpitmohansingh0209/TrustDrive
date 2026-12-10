"""Unit, closed-loop simulation, and CLI tests for the Phase 4 candidate LKA controller."""

import dataclasses
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from controller import (
    BaselineLKAController,
    CandidateLKAConfig,
    CandidateLKAController,
    Controller,
)
from controller.run_candidate import build_parser, main as run_candidate_main
from simulator import SimulationEngine, run_simulation
from simulator.road import Road
from simulator.sensor import LaneSensor
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import Observation, ScenarioConfig, SimulationStatus, VehicleState

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---- 1 & 2 & 3. Initialization, defaults, and config validation --------------


def test_controller_initialization_defaults_and_interface():
    ctrl = CandidateLKAController()
    assert isinstance(ctrl, Controller)
    assert issubclass(CandidateLKAController, Controller)
    assert ctrl.name == "candidate_lka"
    assert ctrl.config.k_lat == 0.20
    assert ctrl.config.k_heading == 1.4
    assert ctrl.config.wheelbase_m == DEFAULT_CONFIG.wheelbase_m
    assert ctrl.config.max_steering_angle_rad == DEFAULT_CONFIG.max_steering_angle_rad
    assert ctrl.last_steering_rad == 0.0
    assert ctrl.last_feedforward_rad == 0.0
    assert ctrl.last_feedback_rad == 0.0


def test_controller_initialization_custom_config_and_overrides():
    cfg = CandidateLKAConfig(
        k_lat=0.25,
        k_heading=1.6,
        wheelbase_m=2.9,
        max_steering_angle_rad=0.4,
        name="custom_cand",
    )
    ctrl = CandidateLKAController(cfg)
    assert ctrl.config == cfg
    assert ctrl.name == "custom_cand"

    overridden = CandidateLKAController(cfg, k_lat=0.18, wheelbase_m=2.6, name="tuned_cand")
    assert overridden.config.k_lat == 0.18
    assert overridden.config.k_heading == 1.6
    assert overridden.config.wheelbase_m == 2.6
    assert overridden.config.max_steering_angle_rad == 0.4
    assert overridden.name == "tuned_cand"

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
    {"wheelbase_m": 0.0},
    {"wheelbase_m": -2.7},
    {"wheelbase_m": float("nan")},
    {"wheelbase_m": float("inf")},
    {"max_steering_angle_rad": 0.0},
    {"max_steering_angle_rad": -0.2},
    {"max_steering_angle_rad": math.pi / 2.0},
    {"name": ""},
    {"name": "   "},
])
def test_invalid_config_values_rejected(bad_kwargs):
    with pytest.raises(ValueError):
        CandidateLKAConfig(**bad_kwargs)


@pytest.mark.parametrize("bad_kwargs", [
    {"k_lat": True},
    {"k_lat": "0.2"},
    {"k_heading": None},
    {"wheelbase_m": False},
    {"wheelbase_m": "2.7"},
    {"max_steering_angle_rad": False},
    {"name": 123},
])
def test_invalid_config_types_rejected(bad_kwargs):
    with pytest.raises((TypeError, ValueError)):
        CandidateLKAConfig(**bad_kwargs)


def test_controller_rejects_invalid_config_object():
    with pytest.raises(TypeError):
        CandidateLKAController(config={"k_lat": 0.2})


# ---- 4 & 5. Invalid/non-finite input & invalid sensor handling ---------------


def test_invalid_observation_and_speed_inputs():
    ctrl = CandidateLKAController()

    with pytest.raises(TypeError):
        ctrl.steer({"lateral_error": 0.1, "heading_error": 0.0}, 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0, sensor_valid=1), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation("0.1", 0.0), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, False), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0, curvature="0.01"), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0, curvature=True), 20.0)
    with pytest.raises(TypeError):
        ctrl.steer(Observation(0.1, 0.0), True)

    with pytest.raises(ValueError):
        ctrl.steer(Observation(float("nan"), 0.0), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, float("inf")), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0, curvature=float("nan")), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0, curvature=float("-inf")), 20.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0), -1.0)
    with pytest.raises(ValueError):
        ctrl.steer(Observation(0.0, 0.0), float("nan"))


def test_invalid_sensor_returns_neutral_steering_and_clears_diagnostics():
    ctrl = CandidateLKAController()
    ctrl.steer(Observation(lateral_error=0.4, heading_error=0.1, curvature=0.01), 20.0)
    assert ctrl.last_steering_rad != 0.0

    cmd = ctrl.steer(
        Observation(lateral_error=1.5, heading_error=0.4, sensor_valid=False, curvature=0.02),
        20.0,
    )
    assert cmd == 0.0
    assert ctrl.last_steering_rad == 0.0
    assert ctrl.last_feedforward_rad == 0.0
    assert ctrl.last_feedback_rad == 0.0

    # Non-finite sensor values must not be trusted or raise when sensor_valid=False.
    assert (
        ctrl.steer(
            Observation(
                lateral_error=float("nan"),
                heading_error=float("inf"),
                sensor_valid=False,
                curvature=float("nan"),
            ),
            20.0,
        )
        == 0.0
    )


# ---- 6, 7, 8, 9, 10, 11, 12. Steering math, signs, saturation, wrapping, reset


def test_straight_road_steering_behavior():
    ctrl = CandidateLKAController(k_lat=0.2, k_heading=1.4)
    zero_cmd = ctrl.steer(Observation(0.0, 0.0, True, 0.0), 20.0)
    assert isinstance(zero_cmd, float)
    assert zero_cmd == 0.0
    assert math.copysign(1.0, zero_cmd) == 1.0  # +0.0, not -0.0

    obs = Observation(lateral_error=0.5, heading_error=0.1, sensor_valid=True, curvature=0.0)
    cmd = ctrl.steer(obs, speed_mps=20.0)
    expected = -(0.2 * 0.5 + 1.4 * 0.1)
    assert math.isclose(cmd, expected, rel_tol=0.0, abs_tol=1e-12)
    assert ctrl.last_feedforward_rad == 0.0
    assert math.isclose(ctrl.last_feedback_rad, expected, rel_tol=0.0, abs_tol=1e-12)
    assert ctrl.last_steering_rad == cmd
    # Observation is not mutated.
    assert obs == Observation(0.5, 0.1, True, 0.0)


def test_curved_road_feedforward_behavior_and_wheelbase():
    ctrl = CandidateLKAController(wheelbase_m=2.7)
    curvature = 0.01
    cmd = ctrl.steer(Observation(0.0, 0.0, True, curvature), 20.0)
    expected_ff = math.atan(2.7 * curvature)
    assert math.isclose(cmd, expected_ff, rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(ctrl.last_feedforward_rad, expected_ff, rel_tol=0.0, abs_tol=1e-12)
    assert ctrl.last_feedback_rad == 0.0

    # Combined feedforward + feedback on curved road with errors.
    ctrl_custom = CandidateLKAController(k_lat=0.2, k_heading=1.5, wheelbase_m=3.0)
    obs = Observation(lateral_error=0.4, heading_error=-0.05, sensor_valid=True, curvature=0.015)
    combined = ctrl_custom.steer(obs, 18.0)
    expected_combined = math.atan(3.0 * 0.015) - (0.2 * 0.4 + 1.5 * (-0.05))
    assert math.isclose(combined, expected_combined, rel_tol=0.0, abs_tol=1e-12)


def test_feedforward_sign_correctness():
    ctrl = CandidateLKAController()
    # Positive curvature = left turn -> positive steering (steer left).
    left_curve_cmd = ctrl.steer(Observation(0.0, 0.0, True, +0.01), 20.0)
    assert left_curve_cmd > 0.0

    # Negative curvature = right turn -> negative steering (steer right).
    right_curve_cmd = ctrl.steer(Observation(0.0, 0.0, True, -0.01), 20.0)
    assert right_curve_cmd < 0.0
    assert math.isclose(left_curve_cmd, -right_curve_cmd, abs_tol=1e-12)


def test_feedback_sign_correctness():
    ctrl = CandidateLKAController()
    # Positive lateral error (left of centre) -> negative steering (turn right).
    assert ctrl.steer(Observation(lateral_error=0.6, heading_error=0.0, curvature=0.0), 20.0) < 0.0
    # Negative lateral error (right of centre) -> positive steering (turn left).
    assert ctrl.steer(Observation(lateral_error=-0.6, heading_error=0.0, curvature=0.0), 20.0) > 0.0
    # Positive heading error (pointing left) -> negative steering (turn right).
    assert ctrl.steer(Observation(lateral_error=0.0, heading_error=0.15, curvature=0.0), 20.0) < 0.0
    # Negative heading error (pointing right) -> positive steering (turn left).
    assert ctrl.steer(Observation(lateral_error=0.0, heading_error=-0.15, curvature=0.0), 20.0) > 0.0


def test_steering_saturation_respects_configured_limits():
    limit = 0.35
    ctrl = CandidateLKAController(k_lat=0.5, k_heading=2.0, max_steering_angle_rad=limit)
    assert ctrl.steer(Observation(lateral_error=5.0, heading_error=1.0, curvature=-0.02), 20.0) == -limit
    assert ctrl.steer(Observation(lateral_error=-5.0, heading_error=-1.0, curvature=0.02), 20.0) == limit
    # Extreme curvature alone also saturates cleanly.
    assert ctrl.steer(Observation(0.0, 0.0, True, 1.0), 20.0) == limit
    assert ctrl.steer(Observation(0.0, 0.0, True, -1.0), 20.0) == -limit


def test_angle_wrapping_consistency():
    ctrl = CandidateLKAController(k_lat=0.1, k_heading=0.5)
    wrapped_pos = ctrl.steer(Observation(0.0, 2.0 * math.pi + 0.1, True, 0.01), 20.0)
    direct_pos = ctrl.steer(Observation(0.0, 0.1, True, 0.01), 20.0)
    assert math.isclose(wrapped_pos, direct_pos, abs_tol=1e-12)

    wrapped_neg = ctrl.steer(Observation(0.0, 1.75 * math.pi, True, -0.01), 20.0)
    direct_neg = ctrl.steer(Observation(0.0, -0.25 * math.pi, True, -0.01), 20.0)
    assert math.isclose(wrapped_neg, direct_neg, abs_tol=1e-12)


def test_reset_clears_diagnostic_state():
    ctrl = CandidateLKAController()
    cmd = ctrl.steer(Observation(0.5, 0.1, True, 0.01), 20.0)
    assert cmd != 0.0
    assert ctrl.last_steering_rad == cmd
    assert ctrl.last_feedforward_rad != 0.0
    assert ctrl.last_feedback_rad != 0.0

    ctrl.reset()
    assert ctrl.last_steering_rad == 0.0
    assert ctrl.last_feedforward_rad == 0.0
    assert ctrl.last_feedback_rad == 0.0


def test_deterministic_steer_and_closed_loop_output():
    ctrl_a = CandidateLKAController()
    ctrl_b = CandidateLKAController()
    obs = Observation(lateral_error=0.35, heading_error=-0.07, sensor_valid=True, curvature=0.008)
    assert ctrl_a.steer(obs, 20.0) == ctrl_b.steer(obs, 20.0)
    assert ctrl_a.steer(obs, 20.0) == ctrl_a.steer(obs, 20.0)

    scenario = ScenarioConfig(
        scenario_id="det_curve_cand",
        road_type="curved",
        speed=20.0,
        lane_width=3.5,
        curvature=0.008,
        initial_lateral_position=0.7,
        initial_heading=-0.08,
    )
    cfg = SimulationConfig(duration_s=10.0)

    engine = SimulationEngine(scenario, cfg)
    first = engine.run(ctrl_a).telemetry
    second = engine.run(ctrl_a).telemetry
    third = run_simulation(scenario, CandidateLKAController(), cfg).telemetry

    pd.testing.assert_frame_equal(first, second)
    pd.testing.assert_frame_equal(first, third)


# ---- Sensor curvature integration -------------------------------------------


def test_lane_sensor_exposes_road_curvature_in_observation():
    straight_obs = LaneSensor(Road(3.5, 0.0)).observe(VehicleState(0.0, 0.2, 0.0, 20.0))
    curved_obs = LaneSensor(Road(3.5, -0.012)).observe(VehicleState(0.0, 0.2, 0.0, 20.0))
    assert straight_obs.curvature == 0.0
    assert curved_obs.curvature == -0.012


# ---- 14 & 15. Closed-loop convergence and tracking --------------------------


@pytest.mark.parametrize("init_lat,init_head", [
    (1.0, 0.0),
    (-1.0, 0.0),
    (0.0, 0.2),
    (0.0, -0.2),
    (0.8, 0.15),
])
def test_straight_road_closed_loop_convergence(init_lat, init_head):
    scenario = ScenarioConfig(
        scenario_id="straight_cand",
        road_type="straight",
        speed=20.0,
        lane_width=3.5,
        curvature=0.0,
        initial_lateral_position=init_lat,
        initial_heading=init_head,
    )
    cfg = SimulationConfig(duration_s=15.0)
    ctrl = CandidateLKAController(
        wheelbase_m=cfg.wheelbase_m,
        max_steering_angle_rad=cfg.max_steering_angle_rad,
    )

    result = run_simulation(scenario, ctrl, cfg)
    df = result.telemetry

    assert result.simulation_status is SimulationStatus.COMPLETED
    assert result.controller_name == "candidate_lka"
    assert abs(df["lateral_error_m"].iloc[-1]) < 0.01
    assert abs(df["heading_error_rad"].iloc[-1]) < 0.01
    assert df["steering_angle_rad"].abs().max() <= cfg.max_steering_angle_rad
    tail = df[df["time_s"] >= 10.0]
    assert tail["lateral_error_m"].abs().max() < 0.01


def test_straight_road_zero_initial_error_stays_centred():
    scenario = ScenarioConfig("straight_zero_cand", "straight", speed=20.0, lane_width=3.5)
    result = run_simulation(scenario, CandidateLKAController(), SimulationConfig(duration_s=10.0))
    assert result.simulation_status is SimulationStatus.COMPLETED
    assert result.telemetry["lateral_error_m"].abs().max() == 0.0
    assert result.telemetry["heading_error_rad"].abs().max() == 0.0
    assert result.telemetry["steering_angle_rad"].abs().max() == 0.0


@pytest.mark.parametrize("curvature,init_lat,init_head", [
    (0.005, 0.6, 0.0),
    (-0.005, -0.6, 0.0),
    (0.01, -0.5, 0.05),
    (-0.01, 0.5, -0.05),
    (0.015, 0.0, 0.0),
])
def test_curved_road_closed_loop_tracking(curvature, init_lat, init_head):
    scenario = ScenarioConfig(
        scenario_id="curved_cand",
        road_type="curved",
        speed=18.0,
        lane_width=3.5,
        curvature=curvature,
        initial_lateral_position=init_lat,
        initial_heading=init_head,
    )
    cfg = SimulationConfig(duration_s=20.0)
    ctrl = CandidateLKAController(
        wheelbase_m=cfg.wheelbase_m,
        max_steering_angle_rad=cfg.max_steering_angle_rad,
    )

    result = run_simulation(scenario, ctrl, cfg)
    df = result.telemetry

    assert result.simulation_status is SimulationStatus.COMPLETED
    assert df["lateral_error_m"].abs().max() < scenario.lane_width / 2.0
    # Curvature feedforward keeps steady-state curved-road tracking tight.
    assert abs(df["lateral_error_m"].iloc[-1]) < 0.03
    assert abs(df["heading_error_rad"].iloc[-1]) < 0.01
    assert df["steering_angle_rad"].abs().max() <= cfg.max_steering_angle_rad
    tail = df[df["time_s"] >= 15.0]
    assert (tail["lateral_error_m"].max() - tail["lateral_error_m"].min()) < 0.01


def test_fair_comparison_compatibility_and_feedforward_benefit():
    scenario = ScenarioConfig(
        scenario_id="compare_curve",
        road_type="curved",
        speed=20.0,
        lane_width=3.5,
        curvature=0.01,
        initial_lateral_position=0.0,
        initial_heading=0.0,
    )
    cfg = SimulationConfig(duration_s=20.0)
    baseline = BaselineLKAController(max_steering_angle_rad=cfg.max_steering_angle_rad)
    candidate = CandidateLKAController(
        wheelbase_m=cfg.wheelbase_m,
        max_steering_angle_rad=cfg.max_steering_angle_rad,
    )

    res_base = run_simulation(scenario, baseline, cfg)
    res_cand = run_simulation(scenario, candidate, cfg)

    assert res_base.simulation_status is SimulationStatus.COMPLETED
    assert res_cand.simulation_status is SimulationStatus.COMPLETED
    assert list(res_base.telemetry.columns) == list(res_cand.telemetry.columns)
    # Candidate reduces steady-state curved-road lateral error compared to pure-feedback baseline.
    assert abs(res_cand.telemetry["lateral_error_m"].iloc[-1]) < abs(
        res_base.telemetry["lateral_error_m"].iloc[-1]
    )


# ---- 16. Architecture independence and CLI runner ---------------------------


def test_candidate_controller_has_no_ui_or_simulator_dependencies():
    code = (
        "import sys; import controller; from controller import candidate_lka; "
        "bad = [m for m in ('simulator', 'pygame', 'streamlit') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT))
    assert completed.returncode == 0


def test_run_candidate_cli_parser_and_execution(tmp_path, monkeypatch, capsys):
    args = build_parser().parse_args(
        ["--curvature", "0.005", "--speed", "15", "--duration", "2.0", "--wheelbase", "2.8"]
    )
    assert args.curvature == 0.005
    assert args.speed == 15.0
    assert args.duration == 2.0
    assert args.wheelbase == 2.8

    assert run_candidate_main(["--duration", "2.0", "--curvature", "0.01", "--lateral", "0.5"]) == 0
    captured = capsys.readouterr()
    assert "controller=candidate_lka" in captured.out
    assert "status=completed" in captured.out

    assert run_candidate_main(["--lane-width", "-1"]) == 2
    assert run_candidate_main(["--wheelbase", "0"]) == 2

    # Verify --save-csv option writes telemetry CSV via existing helper.
    monkeypatch.setattr(
        "controller.run_candidate.save_result_csv",
        lambda result: tmp_path / f"{result.scenario_id}__{result.controller_name}.csv",
    )
    assert run_candidate_main(["--duration", "1.0", "--save-csv"]) == 0
    captured_csv = capsys.readouterr()
    assert "saved_csv=" in captured_csv.out
