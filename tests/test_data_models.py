"""Tests for utils.data_models."""

import json

import pandas as pd
import pytest

from utils.data_models import (Observation, ScenarioConfig, SimulationResult,
                               SimulationStatus, VehicleState)


def test_vehicle_state_defaults_and_fields():
    state = VehicleState()
    assert (state.x, state.y, state.heading, state.speed) == (0.0, 0.0, 0.0, 0.0)
    state = VehicleState(x=1.0, y=-0.5, heading=0.1, speed=20.0)
    assert state.y == -0.5


def test_observation_defaults():
    obs = Observation()
    assert obs.lateral_error == 0.0
    assert obs.heading_error == 0.0
    assert obs.sensor_valid is True


def test_scenario_config_valid_and_defaults():
    cfg = ScenarioConfig("s1", "straight", speed=20.0, lane_width=3.5)
    assert cfg.curvature == 0.0
    assert cfg.initial_lateral_position == 0.0
    assert cfg.initial_heading == 0.0


@pytest.mark.parametrize("kwargs", [
    dict(scenario_id="", road_type="straight", speed=20, lane_width=3.5),
    dict(scenario_id="s1", road_type=" ", speed=20, lane_width=3.5),
    dict(scenario_id="s1", road_type="straight", speed=-1, lane_width=3.5),
    dict(scenario_id="s1", road_type="straight", speed=20, lane_width=0),
    dict(scenario_id="s1", road_type="straight", speed=20, lane_width=3.5,
         curvature=float("nan")),
])
def test_scenario_config_invalid_values_rejected(kwargs):
    with pytest.raises(ValueError):
        ScenarioConfig(**kwargs)


def test_scenario_config_wrong_type_rejected():
    with pytest.raises(TypeError):
        ScenarioConfig("s1", "straight", speed="fast", lane_width=3.5)


def test_scenario_config_json_round_trip():
    cfg = ScenarioConfig("curve_01", "curved", 15.0, 3.7, curvature=0.01,
                         initial_lateral_position=0.3, initial_heading=-0.02)
    restored = ScenarioConfig.from_dict(json.loads(json.dumps(cfg.to_dict())))
    assert restored == cfg


def test_scenario_config_from_dict_errors():
    with pytest.raises(ValueError):
        ScenarioConfig.from_dict({"scenario_id": "s1", "road_type": "straight",
                                  "speed": 20})            # missing lane_width
    with pytest.raises(ValueError):
        ScenarioConfig.from_dict({"scenario_id": "s1", "road_type": "straight",
                                  "speed": 20, "lane_width": 3.5, "colour": "red"})
    with pytest.raises(ValueError):
        ScenarioConfig.from_dict("not a dict")


def test_simulation_result_defaults():
    result = SimulationResult("s1", "baseline")
    assert result.telemetry.empty
    assert result.simulation_status == SimulationStatus.COMPLETED


def test_simulation_result_status_from_string_and_telemetry():
    df = pd.DataFrame({"time_s": [0.0, 0.02], "lateral_error_m": [0.1, 0.09]})
    result = SimulationResult("s1", "candidate", df, "terminated_early")
    assert result.simulation_status is SimulationStatus.TERMINATED_EARLY
    assert len(result.telemetry) == 2


def test_simulation_result_invalid_inputs():
    with pytest.raises(ValueError):
        SimulationResult("s1", "baseline", simulation_status="exploded")
    with pytest.raises(TypeError):
        SimulationResult("s1", "baseline", telemetry=[1, 2, 3])
