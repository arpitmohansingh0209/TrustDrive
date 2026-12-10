"""Common simulation parameters for TrustDrive.

Units (used everywhere in the project)
--------------------------------------
* distance      : metres (m)
* time          : seconds (s)
* speed         : metres per second (m/s)
* angle         : radians (rad)
* curvature     : 1/metres (1/m)

All default values below are ILLUSTRATIVE project settings for the proof of
concept. They are not taken from any automotive standard.

This module imports nothing from other TrustDrive packages, so every other
module can import it safely (no circular imports).
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SimulationConfig:
    """Global simulation parameters. Frozen, so it cannot change mid-run.

    Attributes:
        time_step_s: Simulation step size in seconds (0.02 s = 50 Hz).
        duration_s: Total simulated time in seconds.
        wheelbase_m: Distance between front and rear axle in metres.
        lane_width_m: Default lane width in metres.
        default_speed_mps: Default vehicle speed in m/s (20 m/s = 72 km/h).
        random_seed: Default seed so that simulations are reproducible.
        max_steering_angle_rad: Largest allowed front-wheel steering angle in
            radians (0.5 rad is about 28.6 degrees). Illustrative limit.
        offroad_margin_m: Extra distance in metres beyond the lane edge that the
            rear axle may travel before a run is ended early (see the
            simulator engine). Illustrative value, must be >= 0.
    """

    time_step_s: float = 0.02
    duration_s: float = 30.0
    wheelbase_m: float = 2.7
    lane_width_m: float = 3.5
    default_speed_mps: float = 20.0
    random_seed: int = 42
    max_steering_angle_rad: float = 0.5
    offroad_margin_m: float = 0.5

    def __post_init__(self) -> None:
        positive_fields = {
            "time_step_s": self.time_step_s,
            "duration_s": self.duration_s,
            "wheelbase_m": self.wheelbase_m,
            "lane_width_m": self.lane_width_m,
            "default_speed_mps": self.default_speed_mps,
            "max_steering_angle_rad": self.max_steering_angle_rad,
        }

        for name, value in positive_fields.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise TypeError(f"{name} must be a number, got {type(value).__name__}")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite, got {value}")
            if value <= 0:
                raise ValueError(f"{name} must be greater than 0, got {value}")

        if self.max_steering_angle_rad >= math.pi / 2:
            raise ValueError("max_steering_angle_rad must be less than pi/2")

        if not isinstance(self.offroad_margin_m, (int, float)) or isinstance(self.offroad_margin_m, bool):
            raise TypeError("offroad_margin_m must be a number")
        if not math.isfinite(self.offroad_margin_m):
            raise ValueError("offroad_margin_m must be finite")
        if self.offroad_margin_m < 0:
            raise ValueError(f"offroad_margin_m must be >= 0, got {self.offroad_margin_m}")

        if self.time_step_s > self.duration_s:
            raise ValueError("time_step_s must not be larger than duration_s")

    @property
    def num_steps(self) -> int:
        """Number of simulation steps in one run (rounded to nearest step)."""
        return int(round(self.duration_s / self.time_step_s))


# Shared default configuration used unless a caller supplies its own.
DEFAULT_CONFIG = SimulationConfig()
