"""Phase 1 integration test: config + data models + logger working together."""

import json

import pandas as pd

from utils.config import DEFAULT_CONFIG
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus
from utils.logger import configure_logging, get_logger


def test_scenario_json_file_round_trip_with_default_config(tmp_path):
    scenario = ScenarioConfig(
        scenario_id="straight_001",
        road_type="straight",
        speed=DEFAULT_CONFIG.default_speed_mps,
        lane_width=DEFAULT_CONFIG.lane_width_m,
    )
    path = tmp_path / "scenarios" / "straight_001.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(scenario.to_dict()), encoding="utf-8")

    loaded = ScenarioConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))
    assert loaded == scenario


def test_result_telemetry_csv_round_trip_with_logging(tmp_path):
    log_file = tmp_path / "run.log"
    configure_logging(log_file=log_file)
    log = get_logger("tests.integration")

    telemetry = pd.DataFrame({"time_s": [0.0, DEFAULT_CONFIG.time_step_s],
                              "lateral_error_m": [0.2, 0.19]})
    result = SimulationResult("straight_001", "baseline", telemetry,
                              SimulationStatus.COMPLETED)
    csv_path = tmp_path / "results" / "straight_001_baseline.csv"
    csv_path.parent.mkdir()
    result.telemetry.to_csv(csv_path, index=False)
    log.info("saved %s", csv_path.name)

    reloaded = pd.read_csv(csv_path)
    assert list(reloaded.columns) == ["time_s", "lateral_error_m"]
    assert len(reloaded) == 2
    configure_logging()          # release the log file (needed on Windows)
    assert "saved straight_001_baseline.csv" in log_file.read_text(encoding="utf-8")
