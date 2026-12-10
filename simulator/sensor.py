"""Noise-free lane-geometry sensor (no Pygame needed).

Turns the true vehicle state into an Observation (lateral error, heading error,
sensor_valid) using the road geometry. Sign conventions follow
utils/data_models.py: positive lateral_error = left of lane centre, positive
heading_error = pointing left of the road direction.

Future fault injection (a later phase) should wrap or replace `LaneSensor.observe`,
because it is the single place where the controller's input is produced.
`sensor_valid` is False-capable for that purpose; this Phase 2 sensor always
reports True for a valid state.

An invalid vehicle state (non-finite values) raises ValueError. Invalid values
are NEVER silently replaced with zero.
"""

import math

from simulator.road import Road
from utils.data_models import Observation, VehicleState


class LaneSensor:
    """Computes lane-relative observations for a given road."""

    def __init__(self, road: Road) -> None:
        if not isinstance(road, Road):
            raise TypeError("road must be a Road")
        self._road = road

    @property
    def road(self) -> Road:
        return self._road

    def observe(self, state: VehicleState) -> Observation:
        """Return the Observation for the rear-axle pose in `state`."""
        if not isinstance(state, VehicleState):
            raise TypeError("state must be a VehicleState")
        if not math.isfinite(state.speed):
            raise ValueError("Vehicle speed must be finite.")
        lateral_error, heading_error = self._road.lane_errors(state.x, state.y, state.heading)
        return Observation(lateral_error=lateral_error,
                           heading_error=heading_error,
                           sensor_valid=True,
                           curvature=self._road.curvature_1pm)
