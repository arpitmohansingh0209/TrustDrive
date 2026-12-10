"""Predefined TrustDrive LKA validation scenarios (Phase 5).

Defines the six approved baseline scenarios (S1-S6) using the coordinate frame
and sign conventions of ``utils/data_models.py``:

* Positive curvature = left turn, negative = right turn, 0.0 = straight.
* Positive initial_lateral_position = left of lane centreline (m).
* Positive initial_heading = pointing left of lane direction (rad).
* Speed in m/s, lane width in m.

Callers receive fresh, independent :class:`~utils.data_models.ScenarioConfig`
instances so mutating a returned object never alters the shared preset
definitions.
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple

from utils.data_models import ScenarioConfig


@dataclass(frozen=True)
class PresetDefinition:
    """Immutable specification for one predefined scenario."""

    scenario_id: str
    name: str
    road_type: str
    speed: float
    lane_width: float
    curvature: float
    initial_lateral_position: float
    initial_heading: float

    def to_scenario_config(self) -> ScenarioConfig:
        """Return a fresh, independent ScenarioConfig instance."""
        return ScenarioConfig(
            scenario_id=self.scenario_id,
            road_type=self.road_type,
            speed=self.speed,
            lane_width=self.lane_width,
            curvature=self.curvature,
            initial_lateral_position=self.initial_lateral_position,
            initial_heading=self.initial_heading,
        )


PRESET_DEFINITIONS: Tuple[PresetDefinition, ...] = (
    PresetDefinition(
        scenario_id="S1",
        name="Straight – Low Speed",
        road_type="straight",
        speed=8.33,
        lane_width=3.5,
        curvature=0.0,
        initial_lateral_position=0.0,
        initial_heading=0.0,
    ),
    PresetDefinition(
        scenario_id="S2",
        name="Straight – High Speed",
        road_type="straight",
        speed=27.78,
        lane_width=3.5,
        curvature=0.0,
        initial_lateral_position=0.0,
        initial_heading=0.0,
    ),
    PresetDefinition(
        scenario_id="S3",
        name="Gentle Curve",
        road_type="curved",
        speed=13.89,
        lane_width=3.5,
        curvature=0.0025,
        initial_lateral_position=0.25,
        initial_heading=0.02,
    ),
    PresetDefinition(
        scenario_id="S4",
        name="Sharp Curve – High Speed",
        road_type="curved",
        speed=22.22,
        lane_width=3.5,
        curvature=0.010,
        initial_lateral_position=0.30,
        initial_heading=0.03,
    ),
    PresetDefinition(
        scenario_id="S5",
        name="Narrow Lane",
        road_type="straight",
        speed=13.89,
        lane_width=3.0,
        curvature=0.0,
        initial_lateral_position=0.40,
        initial_heading=0.03,
    ),
    PresetDefinition(
        scenario_id="S6",
        name="Sharp Curve – Right",
        road_type="curved",
        speed=13.89,
        lane_width=3.5,
        curvature=-0.010,
        initial_lateral_position=-0.30,
        initial_heading=-0.03,
    ),
)

PRESET_IDS: Tuple[str, ...] = tuple(p.scenario_id for p in PRESET_DEFINITIONS)
PRESET_NAMES: Dict[str, str] = {p.scenario_id: p.name for p in PRESET_DEFINITIONS}
_PRESETS_BY_ID: Dict[str, PresetDefinition] = {p.scenario_id: p for p in PRESET_DEFINITIONS}


def get_presets() -> List[ScenarioConfig]:
    """Return all six predefined scenarios as independent ScenarioConfig objects."""
    return [definition.to_scenario_config() for definition in PRESET_DEFINITIONS]


def get_preset(scenario_id: str) -> ScenarioConfig:
    """Return one predefined scenario by ID (e.g. ``'S1'``) as a fresh object.

    Raises:
        TypeError: if ``scenario_id`` is not a string.
        ValueError: if ``scenario_id`` is empty or does not match a known preset.
    """
    if not isinstance(scenario_id, str):
        raise TypeError(f"scenario_id must be a str, got {type(scenario_id).__name__}")
    if not scenario_id.strip():
        raise ValueError("scenario_id must be a non-empty string")
    definition = _PRESETS_BY_ID.get(scenario_id)
    if definition is None:
        raise ValueError(
            f"Unknown preset scenario_id {scenario_id!r}; expected one of {PRESET_IDS}"
        )
    return definition.to_scenario_config()


def get_preset_name(scenario_id: str) -> str:
    """Return the human-readable preset name for ``scenario_id``."""
    if not isinstance(scenario_id, str):
        raise TypeError(f"scenario_id must be a str, got {type(scenario_id).__name__}")
    if not scenario_id.strip():
        raise ValueError("scenario_id must be a non-empty string")
    name = PRESET_NAMES.get(scenario_id)
    if name is None:
        raise ValueError(
            f"Unknown preset scenario_id {scenario_id!r}; expected one of {PRESET_IDS}"
        )
    return name
