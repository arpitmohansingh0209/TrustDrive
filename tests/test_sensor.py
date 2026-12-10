"""Tests for simulator.sensor.LaneSensor."""

import math

import pytest

from simulator.road import Road
from simulator.sensor import LaneSensor
from utils.data_models import Observation, VehicleState


def test_observation_on_straight_road():
    sensor = LaneSensor(Road(3.5))
    obs = sensor.observe(VehicleState(x=5.0, y=0.4, heading=-0.05, speed=20.0))
    assert isinstance(obs, Observation)
    assert abs(obs.lateral_error - 0.4) < 1e-12          # left of centre -> positive
    assert abs(obs.heading_error + 0.05) < 1e-12         # pointing right of road -> negative
    assert obs.sensor_valid is True


def test_observation_on_curved_road_matches_road_geometry():
    road = Road(3.5, 0.01)
    state = VehicleState(x=20.0, y=3.0, heading=0.1, speed=15.0)
    obs = LaneSensor(road).observe(state)
    expected = road.lane_errors(state.x, state.y, state.heading)
    assert (obs.lateral_error, obs.heading_error) == expected


def test_sensor_is_noise_free_and_repeatable():
    sensor = LaneSensor(Road(3.5, -0.005))
    state = VehicleState(10.0, -1.0, 0.02, 20.0)
    assert sensor.observe(state) == sensor.observe(state)


@pytest.mark.parametrize("state", [VehicleState(float("nan"), 0, 0, 10), VehicleState(0, 0, float("nan"), 10),
                                   VehicleState(0, float("inf"), 0, 10)])

def test_non_finite_state_is_rejected_not_zeroed(state):
    with pytest.raises(ValueError):
        LaneSensor(Road(3.5)).observe(state)


def test_input_types_are_checked():
    with pytest.raises(TypeError):
        LaneSensor("road")
    with pytest.raises(TypeError):
        LaneSensor(Road(3.5)).observe((0, 0, 0, 0))


def test_sensor_exposes_road():
    road = Road(3.5)
    assert LaneSensor(road).road is road

def test_non_finite_speed_raises():
    sensor = LaneSensor(Road(3.5))

    with pytest.raises(ValueError):
        sensor.observe(VehicleState(0, 0, 0, float("nan")))

    with pytest.raises(ValueError):
        sensor.observe(VehicleState(0, 0, 0, float("inf")))
