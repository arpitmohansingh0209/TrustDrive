"""Comprehensive unit, serialization, CLI, and integration tests for Phase 5 scenarios."""

import json
import math
import random
import subprocess
import sys
from pathlib import Path

import pytest

from controller import BaselineLKAController, CandidateLKAController
from scenarios import (
    APPROVED_CURVATURES_1PM,
    APPROVED_LANE_WIDTHS_M,
    APPROVED_SPEEDS_MPS,
    CURVATURE_EPSILON,
    DEFAULT_RANDOM_COUNT,
    DISCRETE_HEADING_ERRORS_RAD,
    DISCRETE_LATERAL_POSITIONS_M,
    GRID_CURVATURES_1PM,
    GRID_SCENARIO_COUNT,
    LANE_WIDTH_MAX_M,
    LANE_WIDTH_MIN_M,
    PRESET_DEFINITIONS,
    PRESET_IDS,
    PRESET_NAMES,
    RANDOM_HEADING_MAX_RAD,
    RANDOM_HEADING_MIN_RAD,
    RANDOM_LATERAL_MAX_M,
    RANDOM_LATERAL_MIN_M,
    SCHEMA_VERSION,
    ScenarioBundle,
    default_scenario_path,
    default_scenarios_dir,
    derive_road_type,
    generate_grid_scenarios,
    generate_random_scenarios,
    get_preset,
    get_preset_name,
    get_presets,
    iter_grid_scenarios,
    load_scenario_bundle,
    load_scenarios,
    save_scenarios,
    validate_scenario,
)
from scenarios.generator import main as generator_main
from simulator import SimulationEngine, run_simulation
from utils.config import SimulationConfig
from utils.data_models import ScenarioConfig, SimulationStatus

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---- 1. Presets --------------------------------------------------------------


def test_presets_count_ids_and_exact_values():
    presets = get_presets()
    assert len(presets) == 6
    assert len(PRESET_DEFINITIONS) == 6
    assert tuple(s.scenario_id for s in presets) == PRESET_IDS == (
        "S1",
        "S2",
        "S3",
        "S4",
        "S5",
        "S6",
    )

    expected = {
        "S1": ("Straight – Low Speed", "straight", 8.33, 3.5, 0.0, 0.0, 0.0),
        "S2": ("Straight – High Speed", "straight", 27.78, 3.5, 0.0, 0.0, 0.0),
        "S3": ("Gentle Curve", "curved", 13.89, 3.5, 0.0025, 0.25, 0.02),
        "S4": ("Sharp Curve – High Speed", "curved", 22.22, 3.5, 0.010, 0.30, 0.03),
        "S5": ("Narrow Lane", "straight", 13.89, 3.0, 0.0, 0.40, 0.03),
        "S6": ("Sharp Curve – Right", "curved", 13.89, 3.5, -0.010, -0.30, -0.03),
    }

    for scenario in presets:
        name, road_type, speed, lane_width, curvature, lateral, heading = expected[
            scenario.scenario_id
        ]
        assert get_preset_name(scenario.scenario_id) == name
        assert PRESET_NAMES[scenario.scenario_id] == name
        assert scenario.road_type == road_type
        assert scenario.speed == speed
        assert scenario.lane_width == lane_width
        assert scenario.curvature == curvature
        assert scenario.initial_lateral_position == lateral
        assert scenario.initial_heading == heading
        validate_scenario(scenario)
        # Compatible with existing simulator geometry constraints.
        SimulationEngine(scenario)


def test_preset_retrieval_by_id_and_independence():
    s4 = get_preset("S4")
    assert s4.scenario_id == "S4"
    assert s4.curvature == 0.010

    # Mutating returned objects must never affect shared preset definitions.
    s4.speed = 999.0
    s4.curvature = -0.5
    presets_first = get_presets()
    presets_first[0].lane_width = 99.0

    assert get_preset("S4").speed == 22.22
    assert get_preset("S4").curvature == 0.010
    assert get_preset("S1").lane_width == 3.5
    assert get_presets()[0].lane_width == 3.5


@pytest.mark.parametrize("bad_id", ["", "   ", "S0", "S7", "s1"])
def test_get_preset_rejects_unknown_or_empty_id(bad_id):
    with pytest.raises(ValueError):
        get_preset(bad_id)
    with pytest.raises(ValueError):
        get_preset_name(bad_id)


@pytest.mark.parametrize("bad_type", [None, 1, 1.5, ["S1"]])
def test_get_preset_rejects_non_string_id(bad_type):
    with pytest.raises(TypeError):
        get_preset(bad_type)
    with pytest.raises(TypeError):
        get_preset_name(bad_type)


# ---- 2. Parameter-grid generation -------------------------------------------


def test_grid_generation_count_ordering_ids_and_validity():
    assert GRID_SCENARIO_COUNT == 540
    grid_a = generate_grid_scenarios()
    grid_b = generate_grid_scenarios()

    assert len(grid_a) == 540
    assert grid_a == grid_b

    ids = [s.scenario_id for s in grid_a]
    assert len(set(ids)) == 540
    assert ids[0] == "grid_0001"
    assert ids[-1] == "grid_0540"

    seen_tuples = set()
    for scenario in grid_a:
        validate_scenario(scenario)
        assert scenario.speed in APPROVED_SPEEDS_MPS
        assert scenario.curvature in GRID_CURVATURES_1PM
        assert scenario.lane_width in APPROVED_LANE_WIDTHS_M
        assert scenario.initial_lateral_position in DISCRETE_LATERAL_POSITIONS_M
        assert scenario.initial_heading in DISCRETE_HEADING_ERRORS_RAD
        expected_road_type = "straight" if scenario.curvature == 0.0 else "curved"
        assert scenario.road_type == expected_road_type
        assert scenario.curvature * scenario.initial_lateral_position < 1.0
        SimulationEngine(scenario)
        seen_tuples.add(
            (
                scenario.speed,
                scenario.curvature,
                scenario.lane_width,
                scenario.initial_lateral_position,
                scenario.initial_heading,
            )
        )

    assert len(seen_tuples) == 540


def test_iter_grid_scenarios_streams_identically_to_generate_grid():
    stream = iter_grid_scenarios()
    assert iter(stream) is stream
    first = next(stream)
    rest = list(stream)
    all_grid = generate_grid_scenarios()
    assert [first] + rest == all_grid


# ---- 3. Seeded random generation --------------------------------------------


def test_random_generation_defaults_and_explicit_count():
    default_scenarios = generate_random_scenarios(seed=42)
    assert len(default_scenarios) == DEFAULT_RANDOM_COUNT == 20
    assert default_scenarios[0].scenario_id == "random_42_0001"
    assert default_scenarios[-1].scenario_id == "random_42_0020"

    five = generate_random_scenarios(count=5, seed=7)
    assert len(five) == 5
    assert [s.scenario_id for s in five] == [
        "random_7_0001",
        "random_7_0002",
        "random_7_0003",
        "random_7_0004",
        "random_7_0005",
    ]

    single_zero = generate_random_scenarios(count=1, seed=0)
    assert len(single_zero) == 1
    assert single_zero[0].scenario_id == "random_0_0001"
    validate_scenario(single_zero[0])


def test_random_generation_reproducibility_and_seed_variation():
    run1 = generate_random_scenarios(count=20, seed=42)
    run2 = generate_random_scenarios(count=20, seed=42)
    other_seed = generate_random_scenarios(count=20, seed=99)

    assert run1 == run2
    assert [s.to_dict() for s in run1] == [s.to_dict() for s in run2]
    assert [
        (s.speed, s.curvature, s.lane_width, s.initial_lateral_position, s.initial_heading)
        for s in run1
    ] != [
        (s.speed, s.curvature, s.lane_width, s.initial_lateral_position, s.initial_heading)
        for s in other_seed
    ]


def test_random_generation_ranges_and_global_state_isolation():
    random.seed(12345)
    expected_next_global = random.Random(12345).random()
    state_before = random.getstate()

    sample = generate_random_scenarios(count=200, seed=101)

    assert random.getstate() == state_before
    assert random.random() == expected_next_global

    ids = {s.scenario_id for s in sample}
    assert len(ids) == 200

    curvatures_seen = set()
    speeds_seen = set()
    for scenario in sample:
        validate_scenario(scenario)
        assert scenario.speed in APPROVED_SPEEDS_MPS
        assert scenario.curvature in APPROVED_CURVATURES_1PM
        assert LANE_WIDTH_MIN_M <= scenario.lane_width <= LANE_WIDTH_MAX_M
        assert RANDOM_LATERAL_MIN_M <= scenario.initial_lateral_position <= RANDOM_LATERAL_MAX_M
        assert RANDOM_HEADING_MIN_RAD <= scenario.initial_heading <= RANDOM_HEADING_MAX_RAD
        assert scenario.road_type == derive_road_type(scenario.curvature)
        curvatures_seen.add(scenario.curvature)
        speeds_seen.add(scenario.speed)

    assert any(k > 0.0 for k in curvatures_seen)
    assert any(k < 0.0 for k in curvatures_seen)
    assert 0.0 in curvatures_seen
    assert speeds_seen == set(APPROVED_SPEEDS_MPS)


@pytest.mark.parametrize("bad_count,bad_seed,exc_type", [
    (0, 42, ValueError),
    (-5, 42, ValueError),
    (True, 42, TypeError),
    (2.5, 42, TypeError),
    ("20", 42, TypeError),
    (20, None, ValueError),
    (20, -1, ValueError),
    (20, True, TypeError),
    (20, 3.14, TypeError),
    (20, "42", TypeError),
])
def test_random_generation_rejects_invalid_count_and_seed(bad_count, bad_seed, exc_type):
    with pytest.raises(exc_type):
        generate_random_scenarios(count=bad_count, seed=bad_seed)


# ---- 4. Validation -----------------------------------------------------------


def test_derive_road_type_and_validation_rules():
    assert derive_road_type(0.0) == "straight"
    assert derive_road_type(-0.0) == "straight"
    assert derive_road_type(0.0025) == "curved"
    assert derive_road_type(-0.010) == "curved"

    with pytest.raises(ValueError):
        derive_road_type(CURVATURE_EPSILON * 0.1)
    with pytest.raises(ValueError):
        derive_road_type(float("nan"))
    with pytest.raises(TypeError):
        derive_road_type(True)

    # Unsupported road types rejected.
    with pytest.raises(ValueError):
        validate_scenario(ScenarioConfig("bad_rt", "s_curve", 13.89, 3.5))

    # Curvature/road_type consistency.
    with pytest.raises(ValueError):
        validate_scenario(ScenarioConfig("bad_s", "straight", 13.89, 3.5, curvature=0.005))
    with pytest.raises(ValueError):
        validate_scenario(ScenarioConfig("bad_c0", "curved", 13.89, 3.5, curvature=0.0))
    with pytest.raises(ValueError):
        validate_scenario(
            ScenarioConfig("bad_ceps", "curved", 13.89, 3.5, curvature=1e-12)
        )

    # Simulator geometry constraint curvature * initial_lateral_position < 1.0.
    with pytest.raises(ValueError):
        validate_scenario(
            ScenarioConfig(
                "bad_geom",
                "curved",
                13.89,
                3.5,
                curvature=0.01,
                initial_lateral_position=100.0,
            )
        )

    # Post-construction mutation caught by validate_scenario.
    mutated = get_preset("S1")
    mutated.speed = -1.0
    with pytest.raises(ValueError):
        validate_scenario(mutated)

    with pytest.raises(TypeError):
        validate_scenario({"scenario_id": "S1"})


# ---- 5. Serialization & storage ---------------------------------------------


def test_save_and_load_round_trip_all_modes(tmp_path):
    # Presets
    presets = get_presets()
    presets_path = tmp_path / "nested" / "presets.json"
    saved = save_scenarios(presets, presets_path, generation_mode="presets")
    assert saved == presets_path
    bundle = load_scenario_bundle(presets_path)
    assert isinstance(bundle, ScenarioBundle)
    assert bundle.schema_version == SCHEMA_VERSION
    assert bundle.generation_mode == "presets"
    assert bundle.seed is None
    assert bundle.scenario_count == 6
    assert list(bundle.scenarios) == presets

    # Random with seed and metadata
    rnd = generate_random_scenarios(count=12, seed=42)
    rnd_path = tmp_path / "random_scenarios.json"
    save_scenarios(rnd, rnd_path, generation_mode="random", seed=42)
    rnd_bundle = load_scenario_bundle(rnd_path)
    assert rnd_bundle.generation_mode == "random"
    assert rnd_bundle.seed == 42
    assert rnd_bundle.scenario_count == 12
    assert rnd_bundle.generation_settings is not None
    assert rnd_bundle.generation_settings["count"] == 12
    assert load_scenarios(rnd_path) == rnd

    # Grid
    grid = generate_grid_scenarios()
    grid_path = tmp_path / "grid_scenarios.json"
    save_scenarios(grid, grid_path, generation_mode="grid")
    grid_bundle = load_scenario_bundle(grid_path)
    assert grid_bundle.generation_mode == "grid"
    assert grid_bundle.seed is None
    assert grid_bundle.scenario_count == 540
    assert list(grid_bundle.scenarios) == grid


def test_save_overwrite_protection_and_deterministic_json(tmp_path):
    scenarios = get_presets()
    target = tmp_path / "presets.json"
    save_scenarios(scenarios, target, generation_mode="presets")
    first_text = target.read_text(encoding="utf-8")

    with pytest.raises(FileExistsError):
        save_scenarios(scenarios, target, generation_mode="presets")

    save_scenarios(scenarios, target, generation_mode="presets", overwrite=True)
    second_text = target.read_text(encoding="utf-8")
    assert first_text == second_text


def test_load_errors_for_missing_malformed_and_invalid_files(tmp_path):
    missing = tmp_path / "does_not_exist.json"
    with pytest.raises(FileNotFoundError):
        load_scenarios(missing)

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed"):
        load_scenarios(malformed)

    nan_json = tmp_path / "nan.json"
    nan_json.write_text(
        '{"schema_version": 1, "generation_mode": "presets", "scenarios": []}'
        .replace("1", "NaN"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_scenarios(nan_json)

    bad_version = tmp_path / "bad_version.json"
    bad_version.write_text(
        json.dumps(
            {
                "schema_version": 99,
                "generation_mode": "presets",
                "scenarios": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unsupported schema_version"):
        load_scenarios(bad_version)

    bad_scenario = tmp_path / "bad_scenario.json"
    bad_scenario.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "generation_mode": "presets",
                "seed": None,
                "scenario_count": 1,
                "scenarios": [
                    {
                        "scenario_id": "X1",
                        "road_type": "straight",
                        "speed": 10.0,
                        "lane_width": 3.5,
                        "curvature": 0.01,  # invalid for straight
                        "initial_lateral_position": 0.0,
                        "initial_heading": 0.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid scenario"):
        load_scenarios(bad_scenario)

    mismatched_count = tmp_path / "mismatched_count.json"
    mismatched_count.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "generation_mode": "presets",
                "scenario_count": 5,
                "scenarios": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="scenario_count"):
        load_scenarios(mismatched_count)

    duplicate_ids = tmp_path / "dup.json"
    s1 = get_preset("S1").to_dict()
    duplicate_ids.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "generation_mode": "custom",
                "scenarios": [s1, s1],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate scenario_id"):
        load_scenarios(duplicate_ids)

    bad_payloads = [
        [],
        {"generation_mode": "presets", "scenarios": []},
        {"schema_version": True, "generation_mode": "presets", "scenarios": []},
        {"schema_version": 1, "scenarios": []},
        {"schema_version": 1, "generation_mode": "presets"},
        {"schema_version": 1, "generation_mode": "presets", "scenarios": {}},
        {"schema_version": 1, "generation_mode": "bogus", "scenarios": []},
        {"schema_version": 1, "generation_mode": "random", "seed": None, "scenarios": []},
        {"schema_version": 1, "generation_mode": "presets", "seed": 42, "scenarios": []},
        {"schema_version": 1, "generation_mode": "grid", "seed": 42, "scenarios": []},
        {"schema_version": 1, "generation_mode": "presets", "scenarios": [], "extra": 1},
        {
            "schema_version": 1,
            "generation_mode": "presets",
            "generation_settings": [],
            "scenarios": [],
        },
    ]
    for index, payload in enumerate(bad_payloads):
        bad_file = tmp_path / f"bad_{index}.json"
        bad_file.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            load_scenarios(bad_file)


@pytest.mark.parametrize("mode", ["random", "custom"])
@pytest.mark.parametrize("bad_seed", ["42", True, 3.5, -1])
def test_load_rejects_invalid_json_seed_with_value_error(tmp_path, mode, bad_seed):
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generation_mode": mode,
        "seed": bad_seed,
        "scenario_count": 0,
        "scenarios": [],
    }
    bad_file = tmp_path / f"bad_seed_{mode}.json"
    bad_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError):
        load_scenario_bundle(bad_file)


@pytest.mark.parametrize("mode", ["random", "custom"])
@pytest.mark.parametrize("valid_seed", [0, 42])
def test_load_accepts_valid_integer_seed_in_json(tmp_path, mode, valid_seed):
    scenario = get_preset("S1").to_dict()
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generation_mode": mode,
        "seed": valid_seed,
        "scenario_count": 1,
        "scenarios": [scenario],
    }
    valid_file = tmp_path / f"valid_seed_{mode}_{valid_seed}.json"
    valid_file.write_text(json.dumps(payload), encoding="utf-8")

    bundle = load_scenario_bundle(valid_file)
    assert bundle.generation_mode == mode
    assert bundle.seed == valid_seed
    assert bundle.scenario_count == 1


def test_save_rejects_invalid_overwrite_and_path_types(tmp_path):
    with pytest.raises(TypeError):
        save_scenarios(get_presets(), tmp_path / "p.json", overwrite="yes")
    with pytest.raises(TypeError):
        save_scenarios(get_presets(), 123)
    with pytest.raises(TypeError):
        save_scenarios(get_presets(), tmp_path / "r.json", generation_mode="random", seed="42")
    with pytest.raises(TypeError):
        save_scenarios(get_presets(), tmp_path / "c.json", generation_mode="custom", seed=True)


def test_default_paths_helpers():
    assert default_scenarios_dir() == PROJECT_ROOT / "data" / "scenarios"
    assert default_scenario_path("presets").name == "presets.json"
    assert default_scenario_path("grid").name == "grid_scenarios.json"
    assert default_scenario_path("random").name == "random_scenarios.json"
    with pytest.raises(ValueError):
        default_scenario_path("invalid_mode")


# ---- 6. CLI and Phase 1-4 integration ---------------------------------------


def test_cli_modes_save_and_error_handling(tmp_path, capsys):
    assert generator_main(["--mode", "presets"]) == 0
    out = capsys.readouterr().out
    assert "mode=presets count=6" in out

    assert generator_main(["--mode", "presets", "--preset-id", "S3"]) == 0
    out = capsys.readouterr().out
    assert "ids=[S3]" in out

    grid_out = tmp_path / "grid.json"
    assert generator_main(["--mode", "grid", "--output", str(grid_out)]) == 0
    capsys.readouterr()
    assert len(load_scenarios(grid_out)) == 540

    rnd_out = tmp_path / "random.json"
    assert (
        generator_main(
            ["--mode", "random", "--count", "8", "--seed", "42", "--output", str(rnd_out)]
        )
        == 0
    )
    capsys.readouterr()
    rnd_bundle = load_scenario_bundle(rnd_out)
    assert rnd_bundle.seed == 42
    assert rnd_bundle.scenario_count == 8

    # Overwrite refused without --overwrite, allowed with --overwrite.
    assert (
        generator_main(
            ["--mode", "random", "--count", "8", "--seed", "42", "--output", str(rnd_out)]
        )
        == 2
    )
    capsys.readouterr()
    assert (
        generator_main(
            [
                "--mode",
                "random",
                "--count",
                "8",
                "--seed",
                "42",
                "--output",
                str(rnd_out),
                "--overwrite",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # Invalid flag combinations.
    assert generator_main(["--mode", "random"]) == 2
    assert generator_main(["--mode", "grid", "--seed", "42"]) == 2
    assert generator_main(["--mode", "grid", "--preset-id", "S1"]) == 2


def test_cli_subprocess_execution():
    completed = subprocess.run(
        [sys.executable, "-m", "scenarios.generator", "--mode", "random", "--count", "5", "--seed", "42"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0
    assert "mode=random seed=42 count=5" in completed.stdout
    assert completed.stderr == ""


def test_scenarios_package_is_independent_of_simulator_and_controllers():
    code = (
        "import sys; "
        "from scenarios import (get_presets, generate_grid_scenarios, "
        "generate_random_scenarios, save_scenarios, load_scenarios); "
        "bad = [m for m in ('simulator', 'controller', 'pygame', 'streamlit') "
        "if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "sys.exit(1 if bad else 0)"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT))
    assert completed.returncode == 0


def test_saved_preset_and_random_scenarios_run_on_both_controllers(tmp_path):
    # Save presets + random scenarios once, reload without regenerating, and run
    # both BaselineLKAController and CandidateLKAController on the exact same scenarios.
    presets_file = tmp_path / "presets.json"
    save_scenarios(get_presets(), presets_file, generation_mode="presets")
    loaded_presets = load_scenarios(presets_file)

    sim_cfg = SimulationConfig(duration_s=5.0)
    for preset in loaded_presets:
        base_res = run_simulation(preset, BaselineLKAController(), sim_cfg)
        cand_res = run_simulation(preset, CandidateLKAController(), sim_cfg)
        assert base_res.scenario_id == preset.scenario_id
        assert cand_res.scenario_id == preset.scenario_id
        assert base_res.simulation_status is SimulationStatus.COMPLETED
        assert cand_res.simulation_status is SimulationStatus.COMPLETED
        assert not base_res.telemetry.empty
        assert not cand_res.telemetry.empty

    rnd_file = tmp_path / "random.json"
    save_scenarios(
        generate_random_scenarios(count=3, seed=42),
        rnd_file,
        generation_mode="random",
        seed=42,
    )
    loaded_random = load_scenarios(rnd_file)
    for scenario in loaded_random:
        base_res = run_simulation(scenario, BaselineLKAController(), sim_cfg)
        cand_res = run_simulation(scenario, CandidateLKAController(), sim_cfg)
        assert base_res.simulation_status in (
            SimulationStatus.COMPLETED,
            SimulationStatus.TERMINATED_EARLY,
        )
        assert cand_res.simulation_status in (
            SimulationStatus.COMPLETED,
            SimulationStatus.TERMINATED_EARLY,
        )
