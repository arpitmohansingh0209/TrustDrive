# Phase 5 Progress – Scenario Generator

## Phase 5 objectives

Implement a repeatable, validated, simulator-compatible scenario-generation package in `scenarios/` supporting:

- Exactly two underlying road types: `straight` (`curvature == 0.0`) and constant-curvature `curved` (`curvature != 0.0`).
- Three generation modes: six predefined presets (`S1`–`S6`), a full 540-combination parameter grid, and seeded random scenario generation.
- Strict scenario, parameter, and file validation without altering Phase 1–4 simulator physics, controller gains/equations, or Pygame UI.
- Versioned JSON serialization and loading under `data/scenarios/` plus a simple CLI runner (`python -m scenarios.generator`).

## Current Git branch and starting commit

- **Branch:** `phase-2-simulation`
- **Starting commit:** `423c7f5` (`Phase 4: Implement candidate LKA controller`)
- **Untracked pre-existing backup file (left untouched):** `simulator/rendering.py.backup`

## Approved scenario specification

- **Road types:** `straight` (`curvature == 0.0`) and `curved` (`curvature != 0.0`, `|curvature| >= 1e-9` matching `simulator/road.py`).
- **Speeds (m/s):** `8.33` (Low), `13.89` (Medium), `22.22` (High), `27.78` (Very high).
- **Curvatures (1/m):** `0.0` (Straight), `±0.0025` (Gentle), `±0.005` (Moderate), `±0.010` (Sharp). Positive = left turn, negative = right turn.
- **Lane widths (m):** discrete `3.0`, `3.5`, `3.7`; continuous random range `3.0`–`3.7` inclusive.
- **Initial lateral positions (m):** discrete `-0.4`, `0.0`, `+0.4`; random range `-0.5` to `+0.5` inclusive (positive = left of lane centre).
- **Initial heading errors (rad):** discrete `-0.03`, `0.0`, `+0.03`; random range `-0.05` to `+0.05` inclusive (positive = pointing left of road direction).

## Six presets

Defined in `scenarios/presets.py` via immutable `PresetDefinition` entries; `get_presets()` and `get_preset(scenario_id)` always return fresh, independent `ScenarioConfig` objects:

| ID | Name | Road type | Speed (m/s) | Lane width (m) | Curvature (1/m) | Lateral (m) | Heading (rad) |
|---|---|---|---:|---:|---:|---:|---:|
| S1 | Straight – Low Speed | `straight` | 8.33 | 3.5 | 0.0 | 0.0 | 0.0 |
| S2 | Straight – High Speed | `straight` | 27.78 | 3.5 | 0.0 | 0.0 | 0.0 |
| S3 | Gentle Curve | `curved` | 13.89 | 3.5 | 0.0025 | 0.25 | 0.02 |
| S4 | Sharp Curve – High Speed | `curved` | 22.22 | 3.5 | 0.010 | 0.30 | 0.03 |
| S5 | Narrow Lane | `straight` | 13.89 | 3.0 | 0.0 | 0.40 | 0.03 |
| S6 | Sharp Curve – Right | `curved` | 13.89 | 3.5 | -0.010 | -0.30 | -0.03 |

## Grid-generation design

- Implemented in `scenarios/generator.py` via `iter_grid_scenarios()` (streaming `Iterator[ScenarioConfig]`) and `generate_grid_scenarios()` (materialized `List[ScenarioConfig]`).
- Takes the deterministic Cartesian product (`itertools.product`) of:
  - Speeds (4): `(8.33, 13.89, 22.22, 27.78)`
  - Curvatures (5): `(-0.010, -0.005, 0.0, 0.005, 0.010)`
  - Lane widths (3): `(3.0, 3.5, 3.7)`
  - Initial lateral positions (3): `(-0.4, 0.0, 0.4)`
  - Initial heading errors (3): `(-0.03, 0.0, 0.03)`
- Total combinations: `4 × 5 × 3 × 3 × 3 = 540`.
- Assigns deterministic IDs `grid_0001` through `grid_0540` and derives `road_type` from curvature (`0.0` → `"straight"`, nonzero → `"curved"`).
- All 540 combinations satisfy `curvature * initial_lateral_position <= 0.004 < 1.0`, so none are discarded or filtered.

## Random-generation design and reproducibility mechanism

- Implemented in `scenarios/generator.py` via `generate_random_scenarios(count=20, seed=...)`.
- Validates `count` (`int`, not `bool`, `> 0`) and `seed` (`int`, not `bool`, `>= 0`, must be explicitly provided).
- Uses a dedicated `random.Random(seed)` instance per call—never reads or mutates global `random` state and never uses Python's process-randomized `hash()`.
- Samples:
  - `speed` from `(8.33, 13.89, 22.22, 27.78)` via `rng.choice`
  - `curvature` from `(-0.010, -0.005, -0.0025, 0.0, 0.0025, 0.005, 0.010)` via `rng.choice`
  - `lane_width` continuously from `[3.0, 3.7]` via `rng.uniform` (clamped to exact bounds)
  - `initial_lateral_position` continuously from `[-0.5, 0.5]` via `rng.uniform` (clamped)
  - `initial_heading` continuously from `[-0.05, 0.05]` via `rng.uniform` (clamped)
- Assigns deterministic unique IDs `random_<seed>_<index:04d>` (wider zero-padding if `count >= 10000`).

## Validation rules

`validate_scenario()` and `derive_road_type()` in `scenarios/generator.py` enforce:

- `ScenarioConfig` instance type and non-empty `scenario_id`.
- `road_type` strictly in `("straight", "curved")`.
- Finite, non-boolean numeric values for `speed`, `lane_width`, `curvature`, `initial_lateral_position`, `initial_heading`.
- `speed >= 0.0` and `lane_width > 0.0`.
- Road-type/curvature consistency: `"straight"` requires `curvature == 0.0`; `"curved"` requires `curvature != 0.0` and `|curvature| >= 1e-9` (aligned with `simulator/road.py` `CURVATURE_EPSILON`).
- Simulator geometry constraint: `curvature * initial_lateral_position < 1.0` (aligned with `SimulationEngine.__init__`).
- File-level checks on load: valid UTF-8 and strict JSON (rejecting `NaN`/`Infinity`), allowed top-level keys, matching `schema_version == 1`, valid `generation_mode`, seed consistency with mode, `scenario_count == len(scenarios)` when present, and unique `scenario_id`s.

## JSON schema

Default storage directory: `data/scenarios/` (`presets.json`, `grid_scenarios.json`, `random_scenarios.json`).

```json
{
  "schema_version": 1,
  "generation_mode": "random",
  "seed": 42,
  "scenario_count": 20,
  "generation_settings": {
    "count": 20,
    "speeds_mps": [8.33, 13.89, 22.22, 27.78],
    "curvatures_1pm": [-0.01, -0.005, -0.0025, 0.0, 0.0025, 0.005, 0.01],
    "lane_width_range_m": [3.0, 3.7],
    "initial_lateral_position_range_m": [-0.5, 0.5],
    "initial_heading_range_rad": [-0.05, 0.05]
  },
  "scenarios": [
    {
      "scenario_id": "random_42_0001",
      "road_type": "curved",
      "speed": 13.89,
      "lane_width": 3.5,
      "curvature": 0.005,
      "initial_lateral_position": 0.2,
      "initial_heading": -0.02
    }
  ]
}
```

## Saving, loading, CLI, and API examples

CLI (`python -m scenarios.generator`):

```powershell
python -m scenarios.generator --mode presets
python -m scenarios.generator --mode presets --preset-id S4
python -m scenarios.generator --mode grid
python -m scenarios.generator --mode random --count 20 --seed 42
python -m scenarios.generator --mode presets --save
python -m scenarios.generator --mode grid --save --overwrite
python -m scenarios.generator --mode random --count 20 --seed 42 --output data/scenarios/random_scenarios.json
```

Python API:

```python
from controller import BaselineLKAController, CandidateLKAController
from scenarios import (
    generate_grid_scenarios,
    generate_random_scenarios,
    get_preset,
    get_presets,
    load_scenario_bundle,
    load_scenarios,
    save_scenarios,
)
from simulator import run_simulation

presets = get_presets()
s4 = get_preset("S4")
grid = generate_grid_scenarios()
rnd = generate_random_scenarios(count=20, seed=42)

path = save_scenarios(rnd, "data/scenarios/random_scenarios.json", generation_mode="random", seed=42)
bundle = load_scenario_bundle(path)
loaded = load_scenarios(path)

baseline_res = run_simulation(loaded[0], BaselineLKAController())
candidate_res = run_simulation(loaded[0], CandidateLKAController())
```

## Files created and modified

### Created
- `scenarios/presets.py`
- `scenarios/generator.py`
- `scenarios/serialization.py`
- `tests/test_scenarios.py`
- `PHASE_5_PROGRESS.md`

### Modified
- `scenarios/__init__.py`
- `PROJECT_STATUS.md`
- `README.md`
- `ARCHITECTURE.md`
- `CHANGELOG.md`

## Tests executed and results

- `.\.venv\Scripts\python.exe -m pytest -q` → **272 passed** (236 existing Phase 1–4 tests + 36 Phase 5 tests; exit code 0).
- `.\.venv\Scripts\python.exe -m compileall -q scenarios controller simulator utils` → exit code 0.
- `git diff --check` → exit code 0.

## Known limitations

- Supports only `straight` and constant-curvature `curved` roads (S-curves, multi-lane roads, and traffic vehicles are outside Phase 5 scope).
- `ScenarioConfig.__post_init__` in `utils/data_models.py` remains unchanged (checking `road_type` as non-empty for Phase 1–2 compatibility); strict Phase 5 road-type and curvature-consistency enforcement lives in `scenarios.validate_scenario()` and JSON loading.
- Simulator and controller limitations from Phases 2–4 remain unchanged (constant speed, rear-axle-only off-road termination, no fault injection yet).

## Milestone checklist

1. [x] Repository inspection
2. [x] Scenario generator design
3. [x] Preset implementation
4. [x] Grid generation
5. [x] Seeded random generation
6. [x] Validation and serialization
7. [x] CLI and integration
8. [x] Tests
9. [x] Documentation
10. [x] Final review
