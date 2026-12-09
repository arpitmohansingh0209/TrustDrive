"""Tests for simulator.engine.SimulationEngine and run_simulation."""

import math

import pandas as pd
import pytest

from controller.base import Controller
from simulator import SimulationEngine, run_simulation
from simulator.telemetry import TELEMETRY_COLUMNS
from utils.config import SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus

SHORT = SimulationConfig(duration_s=5.0)       # 250 steps; keeps tests fast


class ConstantSteering(Controller):
    """Test double: always commands the same steering angle (NOT an LKA controller)."""

    def __init__(self, steering_rad=0.0, controller_name="constant"):
        self._steering = steering_rad
        self._name = controller_name
        self.reset_calls = 0

    @property
    def name(self):
        return self._name

    def steer(self, observation, speed_mps):
        return self._steering

    def reset(self):
        self.reset_calls += 1


def straight(**kwargs):
    base = dict(scenario_id="straight_t", road_type="straight", speed=20.0, lane_width=3.5)
    base.update(kwargs)
    return ScenarioConfig(**base)


def test_initial_state_from_scenario():
    engine = SimulationEngine(straight(initial_lateral_position=0.5, initial_heading=0.1), SHORT)
    state = engine.state
    assert (state.x, state.y, state.speed) == (0.0, 0.5, 20.0) and abs(state.heading - 0.1) < 1e-12
    obs = engine.observe()
    assert abs(obs.lateral_error - 0.5) < 1e-12 and abs(obs.heading_error - 0.1) < 1e-12
    assert engine.time_s == 0.0 and engine.step_count == 0 and engine.status is None


def test_state_property_returns_a_copy():
    engine = SimulationEngine(straight(), SHORT)
    engine.state.x = 999.0
    assert engine.state.x == 0.0


def test_timestep_behaviour():
    engine = SimulationEngine(straight(), SHORT)
    for k in range(1, 11):
        engine.step(0.0)
        assert engine.step_count == k
        assert abs(engine.time_s - k * SHORT.time_step_s) < 1e-12
        assert abs(engine.state.x - 20.0 * k * SHORT.time_step_s) < 1e-9     # v * t


def test_straight_run_completes_with_expected_rows():
    result = run_simulation(straight(), ConstantSteering(0.0), SHORT)
    assert isinstance(result, SimulationResult)
    assert result.simulation_status is SimulationStatus.COMPLETED
    df = result.telemetry
    assert list(df.columns) == list(TELEMETRY_COLUMNS)
    assert len(df) == SHORT.num_steps + 1                         # N steps -> N + 1 samples
    assert df["time_s"].iloc[0] == 0.0 and abs(df["time_s"].iloc[-1] - 5.0) < 1e-9
    assert abs(df["x_m"].iloc[-1] - 100.0) < 1e-6                 # 20 m/s * 5 s
    assert df["lateral_error_m"].abs().max() == 0.0 and df["sensor_valid"].all()
    assert result.scenario_id == "straight_t" and result.controller_name == "constant"


def test_left_and_right_steering_change_lateral_error_signs():
    left = run_simulation(straight(), ConstantSteering(+0.02), SimulationConfig(duration_s=1.0))
    right = run_simulation(straight(), ConstantSteering(-0.02), SimulationConfig(duration_s=1.0))
    assert left.telemetry["lateral_error_m"].iloc[-1] > 0 > right.telemetry["lateral_error_m"].iloc[-1]
    assert left.telemetry["heading_error_rad"].iloc[-1] > 0 > right.telemetry["heading_error_rad"].iloc[-1]


def test_zero_steering_on_left_curve_drifts_to_the_right_of_lane_centre():
    scenario = ScenarioConfig("curve_t", "curved", speed=20.0, lane_width=3.5, curvature=0.01)
    result = run_simulation(scenario, ConstantSteering(0.0), SimulationConfig(duration_s=1.0))
    df = result.telemetry
    assert df["lateral_error_m"].iloc[-1] < 0          # road bends left, vehicle goes straight -> right of centre
    assert df["heading_error_rad"].iloc[-1] < 0        # vehicle points right of road direction


def test_steering_matched_to_curve_stays_close_to_centreline():
    # Steering that follows the circle (tan(delta) = L * curvature) should keep errors small.
    cfg = SimulationConfig(duration_s=5.0)
    delta = math.atan(cfg.wheelbase_m * 0.01)
    scenario = ScenarioConfig("curve_t", "curved", speed=20.0, lane_width=3.5, curvature=0.01)
    df = run_simulation(scenario, ConstantSteering(delta), cfg).telemetry
    assert df["lateral_error_m"].abs().max() < 0.5      # Euler lag of about one step length


def test_deterministic_execution():
    scenario = straight(initial_lateral_position=0.3, initial_heading=-0.02)
    first = run_simulation(scenario, ConstantSteering(0.01), SHORT).telemetry
    second = run_simulation(scenario, ConstantSteering(0.01), SHORT).telemetry
    pd.testing.assert_frame_equal(first, second)
    # Re-running on the SAME engine object also reproduces the result.
    engine = SimulationEngine(scenario, SHORT)
    a = engine.run(ConstantSteering(0.01)).telemetry
    b = engine.run(ConstantSteering(0.01)).telemetry
    pd.testing.assert_frame_equal(a, b)
    pd.testing.assert_frame_equal(a, first)


def test_steering_is_clamped_and_reported():
    engine = SimulationEngine(straight(), SHORT)
    engine.step(2.0)
    assert engine.last_steering_rad == SHORT.max_steering_angle_rad and engine.steering_was_clamped
    engine.step(0.1)
    assert engine.last_steering_rad == 0.1 and not engine.steering_was_clamped


def test_early_termination_when_rear_axle_leaves_the_road():
    scenario = straight(initial_heading=0.3)                       # drifts left, no correction
    result = run_simulation(scenario, ConstantSteering(0.0), SHORT)
    assert result.simulation_status is SimulationStatus.TERMINATED_EARLY
    df = result.telemetry
    limit = 3.5 / 2 + SHORT.offroad_margin_m
    assert len(df) < SHORT.num_steps + 1
    assert abs(df["lateral_error_m"].iloc[-1]) > limit             # terminal sample is logged
    assert (df["lateral_error_m"].iloc[:-1].abs() <= limit).all()  # not earlier


def test_offroad_check_uses_scenario_lane_width_and_margin():
    narrow = straight(lane_width=2.0, initial_heading=0.3)
    wide_margin = SimulationConfig(duration_s=5.0, offroad_margin_m=5.0)
    r_default = run_simulation(narrow, ConstantSteering(0.0), SHORT)
    r_margin = run_simulation(narrow, ConstantSteering(0.0), wide_margin)
    assert len(r_default.telemetry) < len(r_margin.telemetry)
    assert SimulationEngine(narrow, SHORT).offroad_limit_m == 1.0 + 0.5


def test_step_after_finish_requires_reset():
    engine = SimulationEngine(straight(initial_heading=0.3), SHORT)
    while not engine.is_finished:
        engine.step(0.0)
    with pytest.raises(RuntimeError):
        engine.step(0.0)
    engine.reset()
    assert engine.status is None and engine.step_count == 0 and engine.state.y == 0.0
    assert len(engine.telemetry_dataframe()) == 0
    engine.step(0.0)                                               # works again


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), None, "left"])
def test_invalid_steering_in_step_raises_and_leaves_engine_unchanged(bad):
    engine = SimulationEngine(straight(), SHORT)
    with pytest.raises((ValueError, TypeError)):
        engine.step(bad)
    assert engine.step_count == 0 and len(engine.telemetry_dataframe()) == 0


def test_run_reports_error_status_for_non_finite_controller_output():
    result = run_simulation(straight(), ConstantSteering(float("nan")), SHORT)
    assert result.simulation_status is SimulationStatus.ERROR
    engine = SimulationEngine(straight(), SHORT)
    engine.run(ConstantSteering(float("nan")))
    assert engine.last_error is not None and "finite" in engine.last_error


def test_run_calls_controller_reset():
    controller = ConstantSteering(0.0)
    SimulationEngine(straight(), SHORT).run(controller)
    assert controller.reset_calls == 1


def test_invalid_constructor_and_run_inputs():
    with pytest.raises(TypeError):
        SimulationEngine({"scenario_id": "x"}, SHORT)
    with pytest.raises(TypeError):
        SimulationEngine(straight(), "config")
    with pytest.raises(TypeError):
        SimulationEngine(straight(), SHORT).run(object())
    with pytest.raises(ValueError):                                # start beyond the centre of curvature
        SimulationEngine(ScenarioConfig("c", "curved", 20.0, 3.5, curvature=0.01,
                                        initial_lateral_position=150.0), SHORT)


def test_invalid_scenario_values_are_rejected_by_phase1_validation():
    with pytest.raises(ValueError):
        straight(lane_width=-1.0)
    with pytest.raises(ValueError):
        straight(speed=-5.0)
