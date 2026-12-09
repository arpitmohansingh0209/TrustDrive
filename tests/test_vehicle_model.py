"""Tests for simulator.vehicle_model (kinematic bicycle, explicit Euler)."""

import math

import pytest

from simulator.vehicle_model import KinematicBicycleModel
from utils.data_models import VehicleState

L = 2.7
DT = 0.02


def make_model():
    return KinematicBicycleModel(wheelbase_m=L, max_steering_angle_rad=0.5)


def run(model, state, steering, steps):
    for _ in range(steps):
        state = model.step(state, steering, DT)
    return state


def test_straight_line_motion():
    state = run(make_model(), VehicleState(0.0, 0.0, 0.0, 20.0), 0.0, 100)     # 2 s
    assert abs(state.x - 40.0) < 1e-9 and state.y == 0.0 and state.heading == 0.0


def test_straight_line_motion_with_heading():
    start = VehicleState(1.0, 2.0, math.pi / 2, 10.0)                          # pointing +y
    state = run(make_model(), start, 0.0, 50)                                  # 1 s
    assert abs(state.x - 1.0) < 1e-9 and abs(state.y - 12.0) < 1e-9


def test_step_does_not_modify_input_state():
    start = VehicleState(0.0, 0.0, 0.0, 20.0)
    make_model().step(start, 0.1, DT)
    assert (start.x, start.y, start.heading, start.speed) == (0.0, 0.0, 0.0, 20.0)


def test_left_and_right_steering_directions():
    left = run(make_model(), VehicleState(0, 0, 0, 10.0), +0.1, 50)
    right = run(make_model(), VehicleState(0, 0, 0, 10.0), -0.1, 50)
    assert left.heading > 0 and left.y > 0          # positive steering turns LEFT
    assert right.heading < 0 and right.y < 0
    assert abs(left.y + right.y) < 1e-9 and abs(left.x - right.x) < 1e-9   # mirror images


def test_yaw_rate_matches_equation():
    state = make_model().step(VehicleState(0, 0, 0, 20.0), 0.1, DT)
    expected = (20.0 / L) * math.tan(0.1) * DT
    assert abs(state.heading - expected) < 1e-12


def test_constant_steering_follows_a_circle():
    delta, v = 0.1, 20.0
    radius = L / math.tan(delta)
    dpsi = v / L * math.tan(delta) * DT
    model, state = make_model(), VehicleState(0.0, 0.0, 0.0, v)
    steps = int(round(2 * math.pi / dpsi))                  # about one full lap
    worst = 0.0
    for k in range(1, steps + 1):
        state = model.step(state, delta, DT)
        angle = k * dpsi
        ideal_x, ideal_y = radius * math.sin(angle), radius * (1 - math.cos(angle))
        worst = max(worst, math.hypot(state.x - ideal_x, state.y - ideal_y))
        assert abs(state.heading - float(((angle + math.pi) % (2 * math.pi)) - math.pi)) < 1e-9
    # Explicit Euler lags the exact arc by about one step length (v*dt = 0.4 m).
    assert worst < v * DT * 1.05
    # After about one lap the vehicle is back near the start.
    assert math.hypot(state.x, state.y) < 0.5


def test_steering_is_clamped():
    model = make_model()
    assert model.clamp_steering(2.0) == 0.5 and model.clamp_steering(-2.0) == -0.5
    assert model.clamp_steering(0.2) == 0.2
    clamped = model.step(VehicleState(0, 0, 0, 10.0), 1.0, DT)
    limited = model.step(VehicleState(0, 0, 0, 10.0), 0.5, DT)
    assert clamped.heading == limited.heading


def test_heading_is_wrapped():
    state = run(make_model(), VehicleState(0, 0, 3.1, 20.0), 0.5, 20)
    assert -math.pi <= state.heading < math.pi


@pytest.mark.parametrize("steering", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_steering_rejected(steering):
    with pytest.raises(ValueError):
        make_model().step(VehicleState(0, 0, 0, 10.0), steering, DT)


def test_invalid_steering_type_rejected():
    with pytest.raises(TypeError):
        make_model().step(VehicleState(0, 0, 0, 10.0), "left", DT)
    with pytest.raises(TypeError):
        make_model().step(VehicleState(0, 0, 0, 10.0), None, DT)


@pytest.mark.parametrize("state", [VehicleState(float("nan"), 0, 0, 10), VehicleState(0, float("inf"), 0, 10),
                                   VehicleState(0, 0, float("nan"), 10), VehicleState(0, 0, 0, float("nan")),
                                   VehicleState(0, 0, 0, -1.0)])
def test_invalid_state_rejected(state):
    with pytest.raises(ValueError):
        make_model().step(state, 0.0, DT)


@pytest.mark.parametrize("dt", [0.0, -0.02, float("nan"), float("inf")])
def test_invalid_time_step_rejected(dt):
    with pytest.raises(ValueError):
        make_model().step(VehicleState(0, 0, 0, 10.0), 0.0, dt)


def test_invalid_model_parameters_rejected():
    with pytest.raises(ValueError):
        KinematicBicycleModel(0.0, 0.5)
    with pytest.raises(ValueError):
        KinematicBicycleModel(2.7, 0.0)
    with pytest.raises(ValueError):
        KinematicBicycleModel(2.7, math.pi / 2)
    with pytest.raises(TypeError):
        KinematicBicycleModel("long", 0.5)


def test_state_type_checked():
    with pytest.raises(TypeError):
        make_model().step((0, 0, 0, 10), 0.0, DT)
