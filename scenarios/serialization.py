"""JSON serialization and loading for TrustDrive scenarios (Phase 5).

Default storage directory is ``data/scenarios/`` with standard filenames:
``presets.json``, ``grid_scenarios.json``, and ``random_scenarios.json``.

All loaded scenarios are reconstructed via :meth:`ScenarioConfig.from_dict` and
validated via :func:`scenarios.generator.validate_scenario` before being
returned.
"""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple, Union

from scenarios.generator import (
    grid_generation_settings,
    preset_generation_settings,
    random_generation_settings,
    validate_random_params,
    validate_scenario,
)
from utils.data_models import ScenarioConfig

SCHEMA_VERSION = 1
VALID_GENERATION_MODES: Tuple[str, ...] = ("presets", "grid", "random", "custom")

_DEFAULT_FILENAMES: Dict[str, str] = {
    "presets": "presets.json",
    "grid": "grid_scenarios.json",
    "random": "random_scenarios.json",
    "custom": "custom_scenarios.json",
}
_ALLOWED_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "generation_mode",
        "seed",
        "scenario_count",
        "generation_settings",
        "scenarios",
    }
)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ScenarioBundle:
    """Validated collection of scenarios paired with generation metadata."""

    schema_version: int
    generation_mode: str
    seed: Optional[int]
    scenarios: Tuple[ScenarioConfig, ...]
    generation_settings: Optional[Dict[str, Any]] = None

    @property
    def scenario_count(self) -> int:
        """Number of scenarios in this bundle."""
        return len(self.scenarios)


def default_scenarios_dir() -> Path:
    """Return ``TrustDrive/data/scenarios``."""
    return _PROJECT_ROOT / "data" / "scenarios"


def default_scenario_path(
    mode: str,
    scenarios_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Return the default JSON path for a scenario generation mode."""
    if not isinstance(mode, str) or mode not in _DEFAULT_FILENAMES:
        raise ValueError(
            f"mode must be one of {tuple(_DEFAULT_FILENAMES)}, got {mode!r}"
        )
    folder = Path(scenarios_dir) if scenarios_dir is not None else default_scenarios_dir()
    return folder / _DEFAULT_FILENAMES[mode]


def _validate_mode_and_seed(
    generation_mode: str,
    seed: Optional[int],
    scenario_count: int,
) -> Tuple[str, Optional[int]]:
    if not isinstance(generation_mode, str) or generation_mode not in VALID_GENERATION_MODES:
        raise ValueError(
            f"generation_mode must be one of {VALID_GENERATION_MODES}, "
            f"got {generation_mode!r}"
        )

    if generation_mode == "random":
        if seed is None:
            raise ValueError("random generation_mode requires an explicit integer seed")
        _, valid_seed = validate_random_params(max(scenario_count, 1), seed)
        return generation_mode, valid_seed

    if generation_mode in ("presets", "grid"):
        if seed is not None:
            raise ValueError(
                f"seed must be None for generation_mode={generation_mode!r}, got {seed!r}"
            )
        return generation_mode, None

    if seed is not None:
        _, valid_seed = validate_random_params(max(scenario_count, 1), seed)
        return generation_mode, valid_seed
    return generation_mode, None


def _validate_scenarios_collection(scenarios: Iterable[ScenarioConfig]) -> List[ScenarioConfig]:
    if isinstance(scenarios, (str, bytes, Mapping)):
        raise TypeError("scenarios must be an iterable of ScenarioConfig objects")

    validated: List[ScenarioConfig] = []
    seen_ids = set()
    for item in scenarios:
        scenario = validate_scenario(item)
        if scenario.scenario_id in seen_ids:
            raise ValueError(f"Duplicate scenario_id: {scenario.scenario_id!r}")
        seen_ids.add(scenario.scenario_id)
        validated.append(scenario)
    return validated


def _default_settings_for_mode(
    generation_mode: str,
    scenario_count: int,
) -> Optional[Dict[str, Any]]:
    if generation_mode == "presets":
        return preset_generation_settings()
    if generation_mode == "grid":
        return grid_generation_settings()
    if generation_mode == "random" and scenario_count > 0:
        return random_generation_settings(scenario_count)
    return None


def scenario_bundle_to_dict(
    scenarios: Iterable[ScenarioConfig],
    *,
    generation_mode: str = "custom",
    seed: Optional[int] = None,
    generation_settings: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a validated, JSON-serializable dictionary payload for scenarios."""
    validated_scenarios = _validate_scenarios_collection(scenarios)
    mode, valid_seed = _validate_mode_and_seed(
        generation_mode, seed, len(validated_scenarios)
    )

    if generation_settings is None:
        settings_dict = _default_settings_for_mode(mode, len(validated_scenarios))
    else:
        if not isinstance(generation_settings, Mapping):
            raise TypeError("generation_settings must be a mapping or None")
        settings_dict = dict(generation_settings)

    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generation_mode": mode,
        "seed": valid_seed,
        "scenario_count": len(validated_scenarios),
    }
    if settings_dict is not None:
        payload["generation_settings"] = settings_dict
    payload["scenarios"] = [s.to_dict() for s in validated_scenarios]
    return payload


def save_scenarios(
    scenarios: Iterable[ScenarioConfig],
    path: Union[str, Path],
    *,
    generation_mode: str = "custom",
    seed: Optional[int] = None,
    generation_settings: Optional[Mapping[str, Any]] = None,
    overwrite: bool = False,
) -> Path:
    """Validate and save scenarios plus metadata to a JSON file.

    Raises:
        TypeError: if ``overwrite`` or input arguments have wrong types.
        ValueError: if scenarios or metadata fail validation.
        FileExistsError: if ``path`` exists and ``overwrite`` is ``False``.
    """
    if not isinstance(overwrite, bool):
        raise TypeError(f"overwrite must be a bool, got {type(overwrite).__name__}")
    if not isinstance(path, (str, Path)):
        raise TypeError(f"path must be a str or Path, got {type(path).__name__}")

    target = Path(path)
    if target.exists() and not overwrite:
        raise FileExistsError(
            f"Scenario file already exists: {target}. Pass overwrite=True to replace it."
        )

    payload = scenario_bundle_to_dict(
        scenarios,
        generation_mode=generation_mode,
        seed=seed,
        generation_settings=generation_settings,
    )
    serialized = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialized, encoding="utf-8")
    return target


def _reject_json_constant(constant: str) -> None:
    raise ValueError(f"Non-standard JSON constant {constant!r} is not allowed")


def load_scenario_bundle(path: Union[str, Path]) -> ScenarioBundle:
    """Load, parse, and validate a saved scenario JSON file with metadata.

    Raises:
        TypeError: if ``path`` is not a str or Path.
        FileNotFoundError: if the target file does not exist.
        ValueError: if the file contains malformed JSON, an unsupported schema
            version, invalid metadata, or invalid scenarios.
    """
    if not isinstance(path, (str, Path)):
        raise TypeError(f"path must be a str or Path, got {type(path).__name__}")
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Scenario file not found: {target}")
    if not target.is_file():
        raise ValueError(f"Scenario path is not a file: {target}")

    try:
        raw_text = target.read_text(encoding="utf-8")
        data = json.loads(raw_text, parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Malformed scenario JSON in {target}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Scenario JSON root must be an object in {target}")

    unknown_top = set(data) - _ALLOWED_TOP_LEVEL_KEYS
    if unknown_top:
        raise ValueError(
            f"Unknown top-level key(s) in {target}: {sorted(unknown_top)}"
        )

    if "schema_version" not in data:
        raise ValueError(f"Missing required field 'schema_version' in {target}")
    version = data["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError(f"schema_version must be an integer, got {version!r}")
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version {version}; expected {SCHEMA_VERSION}"
        )

    if "generation_mode" not in data:
        raise ValueError(f"Missing required field 'generation_mode' in {target}")
    generation_mode = data["generation_mode"]

    if "scenarios" not in data:
        raise ValueError(f"Missing required field 'scenarios' in {target}")
    raw_scenarios = data["scenarios"]
    if not isinstance(raw_scenarios, list):
        raise ValueError(f"'scenarios' must be a JSON array in {target}")

    if "scenario_count" in data:
        declared_count = data["scenario_count"]
        if isinstance(declared_count, bool) or not isinstance(declared_count, int):
            raise ValueError(
                f"scenario_count must be an integer, got {declared_count!r}"
            )
        if declared_count != len(raw_scenarios):
            raise ValueError(
                f"scenario_count ({declared_count}) does not match "
                f"len(scenarios) ({len(raw_scenarios)}) in {target}"
            )

    raw_settings = data.get("generation_settings")
    if raw_settings is not None and not isinstance(raw_settings, dict):
        raise ValueError("generation_settings must be a JSON object or null")

    raw_seed = data.get("seed")
    try:
        validated_mode, validated_seed = _validate_mode_and_seed(
            generation_mode, raw_seed, len(raw_scenarios)
        )
    except TypeError as exc:
        raise ValueError(f"Invalid metadata in {target}: {exc}") from exc

    scenarios: List[ScenarioConfig] = []
    seen_ids = set()
    for idx, item in enumerate(raw_scenarios):
        try:
            scenario = validate_scenario(ScenarioConfig.from_dict(item))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid scenario at index {idx}: {exc}") from exc
        if scenario.scenario_id in seen_ids:
            raise ValueError(
                f"Duplicate scenario_id {scenario.scenario_id!r} in {target}"
            )
        seen_ids.add(scenario.scenario_id)
        scenarios.append(scenario)

    return ScenarioBundle(
        schema_version=version,
        generation_mode=validated_mode,
        seed=validated_seed,
        scenarios=tuple(scenarios),
        generation_settings=dict(raw_settings) if raw_settings is not None else None,
    )


def load_scenarios(path: Union[str, Path]) -> List[ScenarioConfig]:
    """Load and validate scenarios from a JSON file as a list of ScenarioConfig."""
    return list(load_scenario_bundle(path).scenarios)
