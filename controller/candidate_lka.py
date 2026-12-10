"""Candidate Lane Keeping Assist (LKA) controller for TrustDrive (Phase 4).

This module implements a classical curvature-aware feedback controller combining
kinematic curvature feedforward with lateral-error and heading-error proportional
feedback, following the coordinate and sign conventions defined in
``utils/data_models.py``, ``simulator/road.py``, and ``simulator/vehicle_model.py``:

* ``lateral_error`` (m): positive = vehicle is LEFT of the lane centreline.
* ``heading_error`` (rad): vehicle heading minus road tangent heading;
  positive = vehicle points LEFT of the lane direction.
* ``curvature`` (1/m): positive = road curves LEFT, negative = road curves RIGHT,
  0 = straight.
* ``steering`` (rad): positive = steer LEFT, negative = steer RIGHT.

Feedforward verification against the simulator bicycle model:
    The rear-axle kinematic bicycle model integrates yaw rate as
    ``dpsi/dt = (v / L) * tan(delta)``, while a constant-curvature road of
    curvature ``k`` rotates its tangent heading at ``dtheta/dt = v * k``.
    Matching yaw rate to road curvature requires ``tan(delta_ff) = L * k``, so:

        delta_ff = atan(wheelbase_m * curvature)

    Positive curvature (left turn) yields positive feedforward steering (left),
    and negative curvature (right turn) yields negative feedforward steering (right).

Control law (SI units, radians)::

    wrapped_heading = wrap_angle(heading_error)   # wrapped into [-pi, pi)
    delta_ff = atan(wheelbase_m * curvature)
    delta_fb = -(k_lat * lateral_error + k_heading * wrapped_heading)
    raw_steering = delta_ff + delta_fb
    steering = clamp(raw_steering, -max_steering_angle_rad, +max_steering_angle_rad)

Speed handling:
    ``speed_mps`` is validated on every call (non-numeric, non-finite, and
    negative speed values are rejected), but it is NOT used in the steering
    calculation because both the kinematic feedforward ``atan(L * k)`` and the
    proportional error feedback are speed-independent.

Sensor validity fallback:
    When ``observation.sensor_valid`` is ``False``, the lane observation is
    treated as untrusted and the controller applies a neutral steering fallback
    of ``0.0`` rad (neutral steering does not guarantee vehicle safety).

This module does not depend on ``simulator``, Pygame, or Streamlit.
"""

from dataclasses import dataclass, replace
import math
from typing import Optional

from controller._common import require_finite_number, wrap_angle
from controller.base import Controller
from utils.config import DEFAULT_CONFIG
from utils.data_models import Observation


@dataclass(frozen=True)
class CandidateLKAConfig:
    """Configuration parameters for :class:`CandidateLKAController`.

    Attributes:
        k_lat: Lateral error feedback gain in rad/m (must be > 0).
        k_heading: Heading error feedback gain in rad/rad (must be > 0).
        wheelbase_m: Vehicle wheelbase ``L`` in metres used for curvature
            feedforward ``atan(L * curvature)`` (must be > 0). Defaults to
            ``DEFAULT_CONFIG.wheelbase_m``.
        max_steering_angle_rad: Symmetric front-wheel steering limit in radians
            (0 < limit < pi/2). Defaults to ``DEFAULT_CONFIG.max_steering_angle_rad``.
        name: Controller identifier recorded in telemetry/results.
    """

    k_lat: float = 0.20
    k_heading: float = 1.4
    wheelbase_m: float = DEFAULT_CONFIG.wheelbase_m
    max_steering_angle_rad: float = DEFAULT_CONFIG.max_steering_angle_rad
    name: str = "candidate_lka"

    def __post_init__(self) -> None:
        k_lat = require_finite_number("k_lat", self.k_lat)
        if k_lat <= 0.0:
            raise ValueError(f"k_lat must be > 0, got {k_lat}")

        k_heading = require_finite_number("k_heading", self.k_heading)
        if k_heading <= 0.0:
            raise ValueError(f"k_heading must be > 0, got {k_heading}")

        wheelbase_m = require_finite_number("wheelbase_m", self.wheelbase_m)
        if wheelbase_m <= 0.0:
            raise ValueError(f"wheelbase_m must be > 0, got {wheelbase_m}")

        limit = require_finite_number("max_steering_angle_rad", self.max_steering_angle_rad)
        if not 0.0 < limit < math.pi / 2.0:
            raise ValueError(
                f"max_steering_angle_rad must be between 0 and pi/2, got {limit}"
            )

        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string")

        object.__setattr__(self, "k_lat", k_lat)
        object.__setattr__(self, "k_heading", k_heading)
        object.__setattr__(self, "wheelbase_m", wheelbase_m)
        object.__setattr__(self, "max_steering_angle_rad", limit)
        object.__setattr__(self, "name", self.name.strip())


class CandidateLKAController(Controller):
    """Curvature-aware LKA controller combining feedforward and error feedback."""

    def __init__(
        self,
        config: Optional[CandidateLKAConfig] = None,
        *,
        k_lat: Optional[float] = None,
        k_heading: Optional[float] = None,
        wheelbase_m: Optional[float] = None,
        max_steering_angle_rad: Optional[float] = None,
        name: Optional[str] = None,
    ) -> None:
        if config is None:
            resolved = CandidateLKAConfig()
        elif isinstance(config, CandidateLKAConfig):
            resolved = config
        else:
            raise TypeError(
                f"config must be a CandidateLKAConfig, got {type(config).__name__}"
            )

        overrides = {}
        if k_lat is not None:
            overrides["k_lat"] = k_lat
        if k_heading is not None:
            overrides["k_heading"] = k_heading
        if wheelbase_m is not None:
            overrides["wheelbase_m"] = wheelbase_m
        if max_steering_angle_rad is not None:
            overrides["max_steering_angle_rad"] = max_steering_angle_rad
        if name is not None:
            overrides["name"] = name
        if overrides:
            resolved = replace(resolved, **overrides)

        self._config = resolved
        self._last_steering_rad = 0.0
        self._last_feedforward_rad = 0.0
        self._last_feedback_rad = 0.0

    @property
    def name(self) -> str:
        """Short identifier used in telemetry and result files."""
        return self._config.name

    @property
    def config(self) -> CandidateLKAConfig:
        """Read-only controller configuration."""
        return self._config

    @property
    def last_steering_rad(self) -> float:
        """Most recent steering command produced by ``steer()`` (0.0 after reset)."""
        return self._last_steering_rad

    @property
    def last_feedforward_rad(self) -> float:
        """Most recent curvature feedforward term in radians (0.0 after reset)."""
        return self._last_feedforward_rad

    @property
    def last_feedback_rad(self) -> float:
        """Most recent error feedback term in radians (0.0 after reset)."""
        return self._last_feedback_rad

    def reset(self) -> None:
        """Reset internal diagnostic state before a new simulation run."""
        self._last_steering_rad = 0.0
        self._last_feedforward_rad = 0.0
        self._last_feedback_rad = 0.0

    def steer(self, observation: Observation, speed_mps: float) -> float:
        """Compute bounded curvature-aware steering angle in radians.

        ``speed_mps`` is validated (negative and non-finite values are rejected)
        but is not used in the steering calculation.

        If ``observation.sensor_valid`` is ``False``, the lane observation is
        considered untrusted and a neutral steering fallback of ``0.0`` rad is
        returned (neutral steering does not guarantee vehicle safety).
        """
        if not isinstance(observation, Observation):
            raise TypeError(
                f"observation must be an Observation, got {type(observation).__name__}"
            )
        if not isinstance(observation.sensor_valid, bool):
            raise TypeError(
                "observation.sensor_valid must be a bool, "
                f"got {type(observation.sensor_valid).__name__}"
            )

        speed = require_finite_number("speed_mps", speed_mps)
        if speed < 0.0:
            raise ValueError(f"speed_mps must be >= 0, got {speed}")

        if not observation.sensor_valid:
            self._last_steering_rad = 0.0
            self._last_feedforward_rad = 0.0
            self._last_feedback_rad = 0.0
            return 0.0

        lateral_error = require_finite_number("observation.lateral_error", observation.lateral_error)
        heading_error = require_finite_number("observation.heading_error", observation.heading_error)
        curvature = require_finite_number("observation.curvature", observation.curvature)

        wrapped_heading = wrap_angle(heading_error)
        delta_ff = math.atan(self._config.wheelbase_m * curvature)
        delta_fb = -(
            self._config.k_lat * lateral_error
            + self._config.k_heading * wrapped_heading
        )
        raw_steering = delta_ff + delta_fb

        limit = self._config.max_steering_angle_rad
        steering = max(-limit, min(limit, raw_steering))
        if steering == 0.0:
            steering = 0.0

        self._last_feedforward_rad = 0.0 if delta_ff == 0.0 else float(delta_ff)
        self._last_feedback_rad = 0.0 if delta_fb == 0.0 else float(delta_fb)
        self._last_steering_rad = steering
        return steering
