"""Kinematic bicycle model (no Pygame needed).

Equations (rear axle is the reference point)::

    dx/dt   = v * cos(psi)
    dy/dt   = v * sin(psi)
    dpsi/dt = (v / L) * tan(delta)

with x, y in metres, v in m/s, psi (heading) in radians, L (wheelbase) in
metres and delta (front-wheel steering angle) in radians.

Conventions: x forward, y left, psi counter-clockwise from +x, so a POSITIVE
steering angle turns the vehicle LEFT.

Numerical integration: explicit (forward) Euler with the configured fixed time
step. Speed is held constant (there is no longitudinal dynamics in Phase 2).
The heading is wrapped to [-pi, pi) after every step.

Limitations: no tyre slip, no body dimensions, no actuator delay.
"""

import math

from simulator.road import wrap_angle
from utils.data_models import VehicleState


def _check_number(name: str, value) -> float:
    is_number = isinstance(value, (int, float)) or hasattr(value, "__float__")
    if isinstance(value, bool) or not is_number:
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value}")
    return value


class KinematicBicycleModel:
    """Kinematic bicycle model with a steering-angle limit.

    Args:
        wheelbase_m: Distance between axles in metres (> 0).
        max_steering_angle_rad: Steering limit in radians, 0 < limit < pi/2
            (an illustrative value from SimulationConfig).
    """

    def __init__(self, wheelbase_m: float, max_steering_angle_rad: float) -> None:
        self.wheelbase_m = _check_number("wheelbase_m", wheelbase_m)
        self.max_steering_angle_rad = _check_number("max_steering_angle_rad", max_steering_angle_rad)
        if self.wheelbase_m <= 0:
            raise ValueError("wheelbase_m must be > 0")
        if not 0 < self.max_steering_angle_rad < math.pi / 2:
            raise ValueError("max_steering_angle_rad must be between 0 and pi/2")

    def clamp_steering(self, steering_rad: float) -> float:
        """Validate a steering command and limit it to +-max_steering_angle_rad."""
        steering = _check_number("steering_rad", steering_rad)
        limit = self.max_steering_angle_rad
        return max(-limit, min(limit, steering))

    def step(self, state: VehicleState, steering_rad: float, dt_s: float) -> VehicleState:
        """Advance the vehicle by one Euler step and return the NEW state.

        The input state is not modified. The steering command is clamped.

        Raises:
            TypeError / ValueError: for invalid or non-finite inputs, or if the
                new state would not be finite.
        """
        if not isinstance(state, VehicleState):
            raise TypeError("state must be a VehicleState")
        x = _check_number("state.x", state.x)
        y = _check_number("state.y", state.y)
        psi = _check_number("state.heading", state.heading)
        v = _check_number("state.speed", state.speed)
        if v < 0:
            raise ValueError(f"state.speed must be >= 0, got {v}")
        dt = _check_number("dt_s", dt_s)
        if dt <= 0:
            raise ValueError(f"dt_s must be > 0, got {dt}")
        delta = self.clamp_steering(steering_rad)

        new_x = x + v * math.cos(psi) * dt
        new_y = y + v * math.sin(psi) * dt
        new_psi = float(wrap_angle(psi + (v / self.wheelbase_m) * math.tan(delta) * dt))

        if not all(math.isfinite(value) for value in (new_x, new_y, new_psi)):
            raise ValueError("vehicle state became non-finite")
        return VehicleState(x=new_x, y=new_y, heading=new_psi, speed=v)
