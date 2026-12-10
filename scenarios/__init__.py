"""Scenario generation, validation, and JSON serialization for TrustDrive (Phase 5)."""

import importlib
from typing import Dict, Tuple

_EXPORTS: Dict[str, Tuple[str, str]] = {
    # presets
    "PRESET_DEFINITIONS": ("scenarios.presets", "PRESET_DEFINITIONS"),
    "PRESET_IDS": ("scenarios.presets", "PRESET_IDS"),
    "PRESET_NAMES": ("scenarios.presets", "PRESET_NAMES"),
    "PresetDefinition": ("scenarios.presets", "PresetDefinition"),
    "get_preset": ("scenarios.presets", "get_preset"),
    "get_preset_name": ("scenarios.presets", "get_preset_name"),
    "get_presets": ("scenarios.presets", "get_presets"),
    # generator
    "APPROVED_CURVATURES_1PM": ("scenarios.generator", "APPROVED_CURVATURES_1PM"),
    "APPROVED_LANE_WIDTHS_M": ("scenarios.generator", "APPROVED_LANE_WIDTHS_M"),
    "APPROVED_SPEEDS_MPS": ("scenarios.generator", "APPROVED_SPEEDS_MPS"),
    "CURVATURE_EPSILON": ("scenarios.generator", "CURVATURE_EPSILON"),
    "DEFAULT_RANDOM_COUNT": ("scenarios.generator", "DEFAULT_RANDOM_COUNT"),
    "DISCRETE_HEADING_ERRORS_RAD": ("scenarios.generator", "DISCRETE_HEADING_ERRORS_RAD"),
    "DISCRETE_LATERAL_POSITIONS_M": ("scenarios.generator", "DISCRETE_LATERAL_POSITIONS_M"),
    "GRID_CURVATURES_1PM": ("scenarios.generator", "GRID_CURVATURES_1PM"),
    "GRID_SCENARIO_COUNT": ("scenarios.generator", "GRID_SCENARIO_COUNT"),
    "LANE_WIDTH_MAX_M": ("scenarios.generator", "LANE_WIDTH_MAX_M"),
    "LANE_WIDTH_MIN_M": ("scenarios.generator", "LANE_WIDTH_MIN_M"),
    "RANDOM_HEADING_MAX_RAD": ("scenarios.generator", "RANDOM_HEADING_MAX_RAD"),
    "RANDOM_HEADING_MIN_RAD": ("scenarios.generator", "RANDOM_HEADING_MIN_RAD"),
    "RANDOM_LATERAL_MAX_M": ("scenarios.generator", "RANDOM_LATERAL_MAX_M"),
    "RANDOM_LATERAL_MIN_M": ("scenarios.generator", "RANDOM_LATERAL_MIN_M"),
    "ROAD_TYPES": ("scenarios.generator", "ROAD_TYPES"),
    "derive_road_type": ("scenarios.generator", "derive_road_type"),
    "generate_grid_scenarios": ("scenarios.generator", "generate_grid_scenarios"),
    "generate_random_scenarios": ("scenarios.generator", "generate_random_scenarios"),
    "grid_generation_settings": ("scenarios.generator", "grid_generation_settings"),
    "iter_grid_scenarios": ("scenarios.generator", "iter_grid_scenarios"),
    "preset_generation_settings": ("scenarios.generator", "preset_generation_settings"),
    "random_generation_settings": ("scenarios.generator", "random_generation_settings"),
    "validate_random_params": ("scenarios.generator", "validate_random_params"),
    "validate_scenario": ("scenarios.generator", "validate_scenario"),
    # serialization
    "SCHEMA_VERSION": ("scenarios.serialization", "SCHEMA_VERSION"),
    "ScenarioBundle": ("scenarios.serialization", "ScenarioBundle"),
    "VALID_GENERATION_MODES": ("scenarios.serialization", "VALID_GENERATION_MODES"),
    "default_scenario_path": ("scenarios.serialization", "default_scenario_path"),
    "default_scenarios_dir": ("scenarios.serialization", "default_scenarios_dir"),
    "load_scenario_bundle": ("scenarios.serialization", "load_scenario_bundle"),
    "load_scenarios": ("scenarios.serialization", "load_scenarios"),
    "save_scenarios": ("scenarios.serialization", "save_scenarios"),
    "scenario_bundle_to_dict": ("scenarios.serialization", "scenario_bundle_to_dict"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
