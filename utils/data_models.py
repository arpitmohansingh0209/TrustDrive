"""Common data structures shared by all TrustDrive modules.

Coordinate frame and sign conventions
-------------------------------------
* World frame: x points along the initial driving direction (forward, m),
  y points to the LEFT of x (m). This is a right-handed 2D frame.
* heading: vehicle yaw angle in radians, measured COUNTER-CLOCKWISE from the
  +x axis. 0 = pointing along +x, +pi/2 = pointing left.
* lateral_error: signed distance from the lane centre line in metres.
  POSITIVE = vehicle is to the LEFT of the lane centre, NEGATIVE = right.
* heading_error: vehicle heading minus lane heading, in radians.
  POSITIVE = vehicle points more to the LEFT than the lane direction.
* curvature: 1/m. POSITIVE = lane curves to the LEFT (anti-clockwise),
  NEGATIVE = to the right, 0 = straight.
* initial_lateral_position: metres, same sign as lateral_error.
* initial_heading: radians, relative to the lane direction, same sign as
  heading_error.

Units: metres, seconds, metres per second, radians.

This module imports nothing from other TrustDrive packages (no circular
imports). It only depends on the standard library and pandas.
"""

from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any, Dict

import pandas as pd


@dataclass
class VehicleState:
    """Vehicle pose and speed at one instant.

    Attributes:
        x: Position along the world x axis (m).
        y: Position along the world y axis, left is positive (m).
        heading: Yaw angle, counter-clockwise from +x (rad).
        speed: Forward speed (m/s).
    """

    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0
    speed: float = 0.0


@dataclass
class ScenarioConfig:
    """Description of one driving scenario (stored as JSON in data/scenarios).

    Attributes:
        scenario_id: Unique, non-empty identifier, e.g. "straight_001".
        road_type: Road category, e.g. "straight" or "curved" (non-empty text).
        speed: Vehicle speed for the scenario (m/s, must be >= 0).
        lane_width: Lane width (m, must be > 0).
        curvature: Road curvature (1/m); positive = left, 0 = straight.
        initial_lateral_position: Starting offset from lane centre (m);
            positive = left of centre.
        initial_heading: Starting heading relative to the lane direction (rad);
            positive = pointing left of the lane direction.
    """

    scenario_id: str
    road_type: str
    speed: float
    lane_width: float
    curvature: float = 0.0
    initial_lateral_position: float = 0.0
    initial_heading: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.scenario_id, str) or not self.scenario_id.strip():
            raise ValueError("scenario_id must be a non-empty string")
        if not isinstance(self.road_type, str) or not self.road_type.strip():
            raise ValueError("road_type must be a non-empty string")
        for name in ("speed", "lane_width", "curvature",
                     "initial_lateral_position", "initial_heading"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise TypeError(f"{name} must be a number, got {type(value).__name__}")
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(f"{name} must be a finite number")
        if self.speed < 0:
            raise ValueError(f"speed must be >= 0, got {self.speed}")
        if self.lane_width <= 0:
            raise ValueError(f"lane_width must be > 0, got {self.lane_width}")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to a plain dictionary (ready for json.dump)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScenarioConfig":
        """Build a ScenarioConfig from a dictionary (e.g. loaded from JSON).

        Raises:
            ValueError: if a required key is missing or an unknown key is found.
        """
        if not isinstance(data, dict):
            raise ValueError("Scenario data must be a dictionary")
        allowed = {f.name for f in fields(cls)}
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"Unknown scenario field(s): {sorted(unknown)}")
        # Required keys are the fields that have no default value.
        for name in ("scenario_id", "road_type", "speed", "lane_width"):
            if name not in data:
                raise ValueError(f"Missing required scenario field: {name}")
        return cls(**data)


@dataclass
class Observation:
    """What the controller is given at each step (sensor view of the lane).

    Attributes:
        lateral_error: Offset from lane centre (m); positive = left of centre.
        heading_error: Vehicle heading minus lane heading (rad); positive = left.
        sensor_valid: False if the lane sensor output must not be trusted
            (for example after a dropout fault).
        curvature: Road curvature at the current position in 1/m;
            positive = lane curves left, 0 = straight.
    """

    lateral_error: float = 0.0
    heading_error: float = 0.0
    sensor_valid: bool = True
    curvature: float = 0.0


class SimulationStatus(str, Enum):
    """Overall outcome of one simulation run."""

    COMPLETED = "completed"                # ran for the full duration
    TERMINATED_EARLY = "terminated_early"  # stopped before duration (e.g. left road)
    ERROR = "error"                        # run crashed or got invalid values


@dataclass
class SimulationResult:
    """Result of running one controller on one scenario.

    Attributes:
        scenario_id: Identifier of the scenario that was run.
        controller_name: Name of the controller (e.g. "baseline").
        telemetry: One row per time step (pandas DataFrame). The column set is
            defined by the simulator in a later phase; empty until then.
        simulation_status: How the run ended (see SimulationStatus).
    """

    scenario_id: str
    controller_name: str
    telemetry: pd.DataFrame = field(default_factory=pd.DataFrame)
    simulation_status: SimulationStatus = SimulationStatus.COMPLETED

    def __post_init__(self) -> None:
        if not isinstance(self.telemetry, pd.DataFrame):
            raise TypeError("telemetry must be a pandas DataFrame")
        # Accept plain strings such as "completed" and convert them.
        self.simulation_status = SimulationStatus(self.simulation_status)
