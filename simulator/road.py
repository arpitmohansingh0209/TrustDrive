"""Road geometry: straight and constant-curvature roads (no Pygame needed).

Coordinate frame and sign conventions (same as utils/data_models.py)
--------------------------------------------------------------------
* World frame: x forward, y to the LEFT, heading counter-clockwise from +x.
* The lane CENTRELINE starts at the world origin (0, 0) pointing along +x.
* curvature_1pm (1/m): POSITIVE = road turns LEFT, NEGATIVE = right, 0 = straight.
* lateral_error (m): POSITIVE = vehicle is LEFT of the centreline.
* heading_error (rad): vehicle heading minus road tangent heading; POSITIVE =
  vehicle points more to the left than the road direction.

Geometry of a curved road
-------------------------
A constant-curvature centreline is a circle of radius R = 1/|curvature| whose
centre is at (0, 1/curvature) (so the centre is on the left for left turns).
At arc length s the centreline point and tangent heading are::

    x(s) = sin(k*s)/k        y(s) = (1 - cos(k*s))/k        heading(s) = k*s

Lane boundaries are the centreline shifted sideways by +-lane_width/2.

Angles are in radians, distances in metres.
"""

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np

# Curvatures smaller than this (in absolute value, 1/m) are treated as straight.
CURVATURE_EPSILON = 1e-9
# A point closer than this to the circle's centre cannot be projected onto it.
_CENTRE_EPSILON_M = 1e-9
_SIDE_SIGN = {"left": 1.0, "right": -1.0}


def wrap_angle(angle_rad):
    """Wrap an angle (float or NumPy array) into the range [-pi, pi).

    Shared by road geometry and the vehicle model so there is one implementation.
    """
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


def _require_finite_number(name: str, value) -> float:
    """Return value as float, raising for non-numbers and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value}")
    return value


@dataclass(frozen=True)
class Road:
    """A single-lane road with a straight or constant-curvature centreline.

    Attributes:
        lane_width_m: Width of the lane in metres (> 0).
        curvature_1pm: Centreline curvature in 1/m (positive = left turn).
    """

    lane_width_m: float
    curvature_1pm: float = 0.0

    def __post_init__(self) -> None:
        width = _require_finite_number("lane_width_m", self.lane_width_m)
        _require_finite_number("curvature_1pm", self.curvature_1pm)
        if width <= 0:
            raise ValueError(f"lane_width_m must be > 0, got {width}")

    # ---- basic properties --------------------------------------------------
    @property
    def is_straight(self) -> bool:
        """True if the road is (numerically) straight."""
        return abs(self.curvature_1pm) < CURVATURE_EPSILON

    @property
    def radius_m(self) -> float:
        """Centreline radius in metres (infinity for a straight road)."""
        return math.inf if self.is_straight else 1.0 / abs(self.curvature_1pm)

    # ---- geometry as a function of arc length s ------------------------------
    def tangent_angle_at(self, s_m):
        """Unwrapped tangent angle k*s (rad) at arc length s (0 if straight)."""
        s = np.asarray(s_m, dtype=float)
        return np.zeros_like(s) if self.is_straight else self.curvature_1pm * s

    def heading_at(self, s_m):
        """Road tangent heading (rad, wrapped to [-pi, pi)) at arc length s."""
        return wrap_angle(self.tangent_angle_at(s_m))

    def centreline_xy(self, s_m) -> Tuple[np.ndarray, np.ndarray]:
        """World (x, y) of the centreline at arc length s (m). Accepts arrays."""
        s = np.asarray(s_m, dtype=float)
        if self.is_straight:
            return s.copy(), np.zeros_like(s)
        k = self.curvature_1pm
        return np.sin(k * s) / k, (1.0 - np.cos(k * s)) / k

    def boundary_xy(self, s_m, side: str) -> Tuple[np.ndarray, np.ndarray]:
        """World (x, y) of the "left" or "right" lane boundary at arc length s."""
        if side not in _SIDE_SIGN:
            raise ValueError("side must be 'left' or 'right'")
        offset = _SIDE_SIGN[side] * self.lane_width_m / 2.0
        theta = self.tangent_angle_at(s_m)
        x, y = self.centreline_xy(s_m)
        # The left normal of a path with heading theta is (-sin(theta), cos(theta)).
        return x - offset * np.sin(theta), y + offset * np.cos(theta)

    # ---- projection of a vehicle position onto the road ----------------------
    def project(self, x_m: float, y_m: float) -> Tuple[float, float, float]:
        """Project a world position onto the centreline.

        Returns:
            (s_m, lateral_error_m, road_heading_rad)

            * s_m: arc length of the nearest centreline point. On a curved road
              it is periodic (it wraps after half a lap), so use it only for
              local calculations such as choosing which road section to draw.
            * lateral_error_m: signed distance to the centreline (left = +).
            * road_heading_rad: tangent heading there, wrapped to [-pi, pi).

        Raises:
            ValueError: if the position is not finite, or is exactly at the
                centre of a curved road's circle (no unique nearest point).
        """
        x = _require_finite_number("x_m", x_m)
        y = _require_finite_number("y_m", y_m)
        if self.is_straight:
            return x, y, 0.0

        k = self.curvature_1pm
        sign = 1.0 if k > 0 else -1.0
        signed_radius = 1.0 / k
        # Vector from the circle's centre (0, signed_radius) to the position.
        px, py = x, y - signed_radius
        distance = math.hypot(px, py)
        if distance < _CENTRE_EPSILON_M:
            raise ValueError("position is at the centre of curvature; no nearest road point")
        # Inside the circle is on the left for a left turn (k > 0), on the right
        # for a right turn (k < 0). The sign factor handles both cases.
        lateral = sign * (abs(signed_radius) - distance)
        road_heading = float(wrap_angle(math.atan2(py, px) + sign * math.pi / 2.0))
        return road_heading / k, lateral, road_heading

    def lane_errors(self, x_m: float, y_m: float, heading_rad: float) -> Tuple[float, float]:
        """Return (lateral_error_m, heading_error_rad) for a vehicle pose.

        The pose is the rear-axle position and the vehicle heading. A non-finite
        pose raises ValueError; it is never replaced by zero.
        """
        heading = _require_finite_number("heading_rad", heading_rad)
        _, lateral, road_heading = self.project(x_m, y_m)
        return lateral, float(wrap_angle(heading - road_heading))
