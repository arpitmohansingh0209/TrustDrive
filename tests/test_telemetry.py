"""Tests for simulator.telemetry."""

import pandas as pd
import pytest

from simulator.telemetry import (TELEMETRY_COLUMNS, TelemetryRecorder, default_result_path,
                                 default_results_dir, save_result_csv, save_telemetry_csv)
from utils.data_models import Observation, SimulationResult, VehicleState


def filled_recorder():
    recorder = TelemetryRecorder()
    recorder.append(0.0, VehicleState(0, 0.2, 0.0, 20.0), Observation(0.2, 0.0, True), 0.0)
    recorder.append(0.02, VehicleState(0.4, 0.2, 0.01, 20.0), Observation(0.2, 0.01, True), 0.05)
    return recorder


def test_column_names_are_exactly_the_agreed_ones():
    assert TELEMETRY_COLUMNS == ("time_s", "x_m", "y_m", "heading_rad", "speed_mps",
                                 "lateral_error_m", "heading_error_rad", "sensor_valid",
                                 "steering_angle_rad")


def test_recorder_builds_dataframe():
    recorder = filled_recorder()
    df = recorder.to_dataframe()
    assert len(recorder) == 2 and list(df.columns) == list(TELEMETRY_COLUMNS)
    assert df.loc[1, "steering_angle_rad"] == 0.05 and bool(df.loc[0, "sensor_valid"]) is True
    recorder.clear()
    assert len(recorder) == 0 and list(recorder.to_dataframe().columns) == list(TELEMETRY_COLUMNS)


def test_csv_round_trip(tmp_path):
    df = filled_recorder().to_dataframe()
    path = save_telemetry_csv(df, tmp_path / "nested" / "out.csv")        # folder is created
    assert path.exists()
    loaded = pd.read_csv(path)
    assert list(loaded.columns) == list(TELEMETRY_COLUMNS) and len(loaded) == 2
    assert abs(loaded.loc[1, "x_m"] - 0.4) < 1e-12


def test_save_rejects_bad_input(tmp_path):
    with pytest.raises(TypeError):
        save_telemetry_csv([1, 2, 3], tmp_path / "a.csv")
    with pytest.raises(ValueError):
        save_telemetry_csv(pd.DataFrame({"time_s": [0.0]}), tmp_path / "a.csv")


def test_default_paths_are_windows_safe(tmp_path):
    assert default_results_dir().parts[-2:] == ("data", "results")
    path = default_result_path('weird:id/1*', "base line?", tmp_path)
    assert path.parent == tmp_path
    assert not any(ch in path.name for ch in ':/\\*?"<>|')
    assert path.name.endswith(".csv")


def test_save_result_csv(tmp_path):
    result = SimulationResult("scn_1", "baseline", filled_recorder().to_dataframe())
    path = save_result_csv(result, tmp_path)
    assert path.name == "scn_1__baseline.csv" and path.exists()
    with pytest.raises(TypeError):
        save_result_csv("not a result", tmp_path)
