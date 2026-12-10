"""Scenario generation, validation, and CLI runner for TrustDrive (Phase 5).

Supports three deterministic / reproducible scenario generation modes using only
``straight`` and ``curved`` (constant-curvature) roads:

1. **Presets** – Six approved baseline scenarios (S1–S6) from ``scenarios.presets``.
2. **Parameter grid** – Complete Cartesian product of approved discrete speeds,
   curvatures, lane widths, initial lateral positions, and initial heading errors
   (4 x 5 x 3 x 3 x 3 = 540 combinations).
3. **Seeded random** – Dedicated ``random.Random(seed)`` sampling over approved
   discrete speeds/curvatures and continuous ranges for lane width, lateral
   position, and heading error (default count: 20).

This module is independent of ``simulator`` and ``controller``.
"""

import argparse
from itertools import product
import math
import random
import sys
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from scenarios.presets import PRESET_IDS, get_preset, get_presets
from utils.data_models import ScenarioConfig

# Aligned with simulator/road.py CURVATURE_EPSILON so validation never disagrees
# with Road.is_straight.
CURVATURE_EPSILON = 1e-9

ROAD_TYPES: Tuple[str, ...] = ("straight", "curved")

# Approved parameter values (SI units: m/s, 1/m, m, rad).
APPROVED_SPEEDS_MPS: Tuple[float, ...] = (8.33, 13.89, 22.22, 27.78)
APPROVED_CURVATURES_1PM: Tuple[float, ...] = (
    -0.010,
    -0.005,
    -0.0025,
    0.0,
    0.0025,
    0.005,
    0.010,
)
GRID_CURVATURES_1PM: Tuple[float, ...] = (-0.010, -0.005, 0.0, 0.005, 0.010)

APPROVED_LANE_WIDTHS_M: Tuple[float, ...] = (3.0, 3.5, 3.7)
LANE_WIDTH_MIN_M = 3.0
LANE_WIDTH_MAX_M = 3.7

DISCRETE_LATERAL_POSITIONS_M: Tuple[float, ...] = (-0.4, 0.0, 0.4)
RANDOM_LATERAL_MIN_M = -0.5
RANDOM_LATERAL_MAX_M = 0.5

DISCRETE_HEADING_ERRORS_RAD: Tuple[float, ...] = (-0.03, 0.0, 0.03)
RANDOM_HEADING_MIN_RAD = -0.05
RANDOM_HEADING_MAX_RAD = 0.05

GRID_SCENARIO_COUNT = (
    len(APPROVED_SPEEDS_MPS)
    * len(GRID_CURVATURES_1PM)
    * len(APPROVED_LANE_WIDTHS_M)
    * len(DISCRETE_LATERAL_POSITIONS_M)
    * len(DISCRETE_HEADING_ERRORS_RAD)
)
DEFAULT_RANDOM_COUNT = 20


def _require_finite_number(name: str, value: Any) -> float:
    """Validate a finite numeric scalar (excluding booleans) and return float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return 0.0 if numeric == 0.0 else numeric


def _clamp(value: float, low: float, high: float) -> float:
    """Clamp float to [low, high] inclusive."""
    clamped = max(low, min(high, value))
    return 0.0 if clamped == 0.0 else clamped


def derive_road_type(curvature: float) -> str:
    """Derive ``'straight'`` or ``'curved'`` from road curvature (1/m).

    Raises:
        TypeError: if ``curvature`` is not a real number.
        ValueError: if ``curvature`` is non-finite or non-zero below
            ``CURVATURE_EPSILON`` (which the simulator road treats as straight).
    """
    numeric = _require_finite_number("curvature", curvature)
    if numeric == 0.0:
        return "straight"
    if abs(numeric) < CURVATURE_EPSILON:
        raise ValueError(
            f"Non-zero curvature magnitude must be >= {CURVATURE_EPSILON:g} 1/m "
            f"to avoid conflicting with straight road geometry, got {numeric!r}"
        )
    return "curved"


def validate_scenario(scenario: ScenarioConfig) -> ScenarioConfig:
    """Validate a ScenarioConfig against Phase 5 and simulator geometry rules.

    Re-validates all fields (catching post-construction dataclass mutation),
    enforces ``road_type`` in ``('straight', 'curved')``, curvature/road-type
    consistency, and ``curvature * initial_lateral_position < 1.0``.

    Returns:
        The validated ``scenario`` instance.
    """
    if not isinstance(scenario, ScenarioConfig):
        raise TypeError(f"scenario must be a ScenarioConfig, got {type(scenario).__name__}")

    if not isinstance(scenario.scenario_id, str) or not scenario.scenario_id.strip():
        raise ValueError("scenario_id must be a non-empty string")
    if not isinstance(scenario.road_type, str) or not scenario.road_type.strip():
        raise ValueError("road_type must be a non-empty string")
    if scenario.road_type not in ROAD_TYPES:
        raise ValueError(
            f"road_type must be one of {ROAD_TYPES}, got {scenario.road_type!r}"
        )

    speed = _require_finite_number("speed", scenario.speed)
    lane_width = _require_finite_number("lane_width", scenario.lane_width)
    curvature = _require_finite_number("curvature", scenario.curvature)
    initial_lateral_position = _require_finite_number(
        "initial_lateral_position", scenario.initial_lateral_position
    )
    _require_finite_number("initial_heading", scenario.initial_heading)

    if speed < 0.0:
        raise ValueError(f"speed must be >= 0, got {speed}")
    if lane_width <= 0.0:
        raise ValueError(f"lane_width must be > 0, got {lane_width}")

    if scenario.road_type == "straight" and curvature != 0.0:
        raise ValueError(
            f"Straight scenario {scenario.scenario_id!r} must have curvature == 0.0, "
            f"got {curvature}"
        )
    if scenario.road_type == "curved":
        if curvature == 0.0 or abs(curvature) < CURVATURE_EPSILON:
            raise ValueError(
                f"Curved scenario {scenario.scenario_id!r} must have non-zero curvature "
                f"(|curvature| >= {CURVATURE_EPSILON:g}), got {curvature}"
            )

    if curvature * initial_lateral_position >= 1.0:
        raise ValueError(
            f"Scenario {scenario.scenario_id!r} places the vehicle at or beyond the "
            f"centre of curvature (curvature * initial_lateral_position = "
            f"{curvature * initial_lateral_position:.6g} >= 1.0)"
        )

    return scenario


def validate_random_params(count: int, seed: Optional[int]) -> Tuple[int, int]:
    """Validate ``count`` (> 0 int) and ``seed`` (>= 0 int, not None/bool)."""
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError(f"count must be an int, got {type(count).__name__}")
    if count <= 0:
        raise ValueError(f"count must be > 0, got {count}")

    if seed is None:
        raise ValueError("seed must be provided explicitly as a non-negative integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"seed must be an int, got {type(seed).__name__}")
    if seed < 0:
        raise ValueError(f"seed must be >= 0, got {seed}")

    return count, seed


def iter_grid_scenarios() -> Iterator[ScenarioConfig]:
    """Yield all 540 parameter-grid scenarios in deterministic order.

    Iterates the Cartesian product::

        speeds x grid_curvatures x lane_widths x lateral_positions x heading_errors

    without holding all 540 instances in memory simultaneously.
    """
    combinations = product(
        APPROVED_SPEEDS_MPS,
        GRID_CURVATURES_1PM,
        APPROVED_LANE_WIDTHS_M,
        DISCRETE_LATERAL_POSITIONS_M,
        DISCRETE_HEADING_ERRORS_RAD,
    )
    for index, (speed, curvature, lane_width, lateral, heading) in enumerate(combinations, start=1):
        clean_curvature = 0.0 if curvature == 0.0 else float(curvature)
        scenario = ScenarioConfig(
            scenario_id=f"grid_{index:04d}",
            road_type=derive_road_type(clean_curvature),
            speed=float(speed),
            lane_width=float(lane_width),
            curvature=clean_curvature,
            initial_lateral_position=0.0 if lateral == 0.0 else float(lateral),
            initial_heading=0.0 if heading == 0.0 else float(heading),
        )
        yield validate_scenario(scenario)


def generate_grid_scenarios() -> List[ScenarioConfig]:
    """Generate and validate all 540 parameter-grid scenarios."""
    return list(iter_grid_scenarios())


def generate_random_scenarios(
    count: int = DEFAULT_RANDOM_COUNT,
    seed: Optional[int] = None,
) -> List[ScenarioConfig]:
    """Generate ``count`` reproducible scenarios using a dedicated ``random.Random(seed)``.

    Does not read or mutate Python's global ``random`` state.
    """
    valid_count, valid_seed = validate_random_params(count, seed)
    rng = random.Random(valid_seed)
    id_width = max(4, len(str(valid_count)))

    scenarios: List[ScenarioConfig] = []
    for index in range(1, valid_count + 1):
        speed = float(rng.choice(APPROVED_SPEEDS_MPS))
        raw_curvature = float(rng.choice(APPROVED_CURVATURES_1PM))
        curvature = 0.0 if raw_curvature == 0.0 else raw_curvature
        lane_width = _clamp(
            rng.uniform(LANE_WIDTH_MIN_M, LANE_WIDTH_MAX_M),
            LANE_WIDTH_MIN_M,
            LANE_WIDTH_MAX_M,
        )
        initial_lateral = _clamp(
            rng.uniform(RANDOM_LATERAL_MIN_M, RANDOM_LATERAL_MAX_M),
            RANDOM_LATERAL_MIN_M,
            RANDOM_LATERAL_MAX_M,
        )
        initial_heading = _clamp(
            rng.uniform(RANDOM_HEADING_MIN_RAD, RANDOM_HEADING_MAX_RAD),
            RANDOM_HEADING_MIN_RAD,
            RANDOM_HEADING_MAX_RAD,
        )
        scenario = ScenarioConfig(
            scenario_id=f"random_{valid_seed}_{index:0{id_width}d}",
            road_type=derive_road_type(curvature),
            speed=speed,
            lane_width=lane_width,
            curvature=curvature,
            initial_lateral_position=initial_lateral,
            initial_heading=initial_heading,
        )
        scenarios.append(validate_scenario(scenario))

    return scenarios


def preset_generation_settings() -> Dict[str, Any]:
    """Return metadata settings describing preset scenario generation."""
    return {"preset_ids": list(PRESET_IDS)}


def grid_generation_settings() -> Dict[str, Any]:
    """Return metadata settings describing parameter-grid scenario generation."""
    return {
        "speeds_mps": list(APPROVED_SPEEDS_MPS),
        "curvatures_1pm": list(GRID_CURVATURES_1PM),
        "lane_widths_m": list(APPROVED_LANE_WIDTHS_M),
        "initial_lateral_positions_m": list(DISCRETE_LATERAL_POSITIONS_M),
        "initial_heading_errors_rad": list(DISCRETE_HEADING_ERRORS_RAD),
    }


def random_generation_settings(count: int) -> Dict[str, Any]:
    """Return metadata settings describing seeded random scenario generation."""
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError(f"count must be a positive int, got {count!r}")
    return {
        "count": count,
        "speeds_mps": list(APPROVED_SPEEDS_MPS),
        "curvatures_1pm": list(APPROVED_CURVATURES_1PM),
        "lane_width_range_m": [LANE_WIDTH_MIN_M, LANE_WIDTH_MAX_M],
        "initial_lateral_position_range_m": [RANDOM_LATERAL_MIN_M, RANDOM_LATERAL_MAX_M],
        "initial_heading_range_rad": [RANDOM_HEADING_MIN_RAD, RANDOM_HEADING_MAX_RAD],
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for Phase 5 scenario generation."""
    parser = argparse.ArgumentParser(
        prog="python -m scenarios.generator",
        description="Generate and optionally save TrustDrive LKA validation scenarios.",
    )
    parser.add_argument(
        "--mode",
        choices=("presets", "grid", "random"),
        default="presets",
        help="Scenario generation mode (default: presets).",
    )
    parser.add_argument(
        "--preset-id",
        type=str,
        default=None,
        help="Optional single preset ID (S1–S6) when --mode presets is used.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help=f"Number of random scenarios to generate (default: {DEFAULT_RANDOM_COUNT}).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Explicit non-negative integer seed (required for --mode random).",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save generated scenarios as JSON under data/scenarios/ (or --output).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Explicit output JSON path (implies saving).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing output JSON file.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point for generating and saving TrustDrive scenarios."""
    from scenarios.serialization import default_scenario_path, save_scenarios

    args = build_parser().parse_args(argv)

    try:
        if args.preset_id is not None and args.mode != "presets":
            raise ValueError("--preset-id can only be used with --mode presets")
        if args.mode != "random" and (args.seed is not None or args.count is not None):
            raise ValueError("--seed and --count can only be used with --mode random")

        if args.mode == "presets":
            if args.preset_id is not None:
                scenarios = [validate_scenario(get_preset(args.preset_id))]
                settings: Dict[str, Any] = {"preset_ids": [args.preset_id]}
            else:
                scenarios = [validate_scenario(s) for s in get_presets()]
                settings = preset_generation_settings()
            seed_value: Optional[int] = None
        elif args.mode == "grid":
            scenarios = generate_grid_scenarios()
            settings = grid_generation_settings()
            seed_value = None
        else:
            count = DEFAULT_RANDOM_COUNT if args.count is None else args.count
            scenarios = generate_random_scenarios(count=count, seed=args.seed)
            settings = random_generation_settings(count)
            seed_value = args.seed

        should_save = args.save or args.output is not None
        saved_path = None
        if should_save:
            target = args.output if args.output is not None else default_scenario_path(args.mode)
            saved_path = save_scenarios(
                scenarios,
                target,
                generation_mode=args.mode,
                seed=seed_value,
                generation_settings=settings,
                overwrite=args.overwrite,
            )
    except (TypeError, ValueError, FileExistsError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    preview_ids = ", ".join(s.scenario_id for s in scenarios[:6])
    suffix = ", ..." if len(scenarios) > 6 else ""
    seed_part = f" seed={seed_value}" if seed_value is not None else ""
    print(f"mode={args.mode}{seed_part} count={len(scenarios)} ids=[{preview_ids}{suffix}]")
    if saved_path is not None:
        print(f"saved_json={saved_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
