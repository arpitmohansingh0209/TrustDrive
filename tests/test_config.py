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
