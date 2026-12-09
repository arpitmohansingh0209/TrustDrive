"""Tests for utils.config."""

import dataclasses

import pytest

from utils.config import DEFAULT_CONFIG, SimulationConfig


def test_default_values():
    assert DEFAULT_CONFIG.time_step_s == 0.02
    assert DEFAULT_CONFIG.duration_s == 30.0
    assert DEFAULT_CONFIG.wheelbase_m == 2.7
    assert DEFAULT_CONFIG.lane_width_m == 3.5
    assert DEFAULT_CONFIG.default_speed_mps == 20.0


def test_num_steps():
    assert DEFAULT_CONFIG.num_steps == 1500


def test_config_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CONFIG.time_step_s = 0.1


@pytest.mark.parametrize("field_name", ["time_step_s", "duration_s", "wheelbase_m",
                                        "lane_width_m", "default_speed_mps"])
def test_non_positive_values_rejected(field_name):
    with pytest.raises(ValueError):
        SimulationConfig(**{field_name: 0})


def test_non_numeric_value_rejected():
    with pytest.raises(TypeError):
        SimulationConfig(wheelbase_m="long")


def test_time_step_larger_than_duration_rejected():
    with pytest.raises(ValueError):
        SimulationConfig(time_step_s=5.0, duration_s=1.0)


# ---- Phase 2 additions: steering limit and off-road margin -------------------

def test_phase2_defaults():
    assert DEFAULT_CONFIG.max_steering_angle_rad == 0.5
    assert DEFAULT_CONFIG.offroad_margin_m == 0.5


def test_old_style_construction_still_works():
    cfg = SimulationConfig(time_step_s=0.01, duration_s=10.0)   # Phase 1 style call
    assert cfg.max_steering_angle_rad == 0.5


@pytest.mark.parametrize("bad_value", [0.0, -0.1, 1.5707963267948966, 2.0])
def test_invalid_steering_limit_rejected(bad_value):
    with pytest.raises(ValueError):
        SimulationConfig(max_steering_angle_rad=bad_value)


def test_offroad_margin_validation():
    assert SimulationConfig(offroad_margin_m=0.0).offroad_margin_m == 0.0   # zero allowed
    with pytest.raises(ValueError):
        SimulationConfig(offroad_margin_m=-0.1)
    with pytest.raises(TypeError):
        SimulationConfig(offroad_margin_m="wide")
