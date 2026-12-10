"""Telemetry recording and CSV saving (no Pygame needed).

Telemetry has one row per simulation time sample. Column names and units:

    time_s              simulation time (s)
    x_m, y_m            rear-axle position in the world frame (m)
    heading_rad         vehicle heading, counter-clockwise from +x (rad)
    speed_mps           vehicle speed (m/s)
    lateral_error_m     signed distance from lane centre, left = + (m)
    heading_error_rad   vehicle heading minus road heading, left = + (rad)
    sensor_valid        True if the lane sensor output is valid
    steering_angle_rad  steering command applied at this sample (rad, left = +)

Row convention: a row holds the state at time t_k, the observation made at t_k,
and the steering command that was applied starting at t_k. The final row of a
finished run is the terminal state; its steering value repeats the last applied
command because no new command is computed. A run of N steps therefore has
N + 1 rows.
"""

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

import pandas as pd

from utils.data_models import Observation, SimulationResult, VehicleState

TELEMETRY_COLUMNS = (
    "time_s",
    "x_m",
    "y_m",
    "heading_rad",
    "speed_mps",
    "lateral_error_m",
    "heading_error_rad",
    "sensor_valid",
    "steering_angle_rad",
)

FAULT_TELEMETRY_COLUMNS = (
    "fault_active",
    "active_faults",
    "fault_activated",
    "fault_deactivated",
    "true_lateral_error_m",
    "true_heading_error_rad",
    "true_curvature_1pm",
)

ALL_TELEMETRY_COLUMNS = TELEMETRY_COLUMNS + FAULT_TELEMETRY_COLUMNS

# TrustDrive/ folder (this file is TrustDrive/simulator/telemetry.py).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TelemetryRecorder:
    """Collects telemetry rows during a run."""

    def __init__(self, include_fault_columns: bool = False) -> None:
        if not isinstance(include_fault_columns, bool):
            raise TypeError("include_fault_columns must be a bool")
        self._include_fault_columns = include_fault_columns
        self._rows: List[Dict[str, object]] = []

    @property
    def include_fault_columns(self) -> bool:
        return self._include_fault_columns

    def __len__(self) -> int:
        return len(self._rows)

    def clear(self) -> None:
        self._rows = []

    def append(
        self,
        time_s: float,
        state: VehicleState,
        observation: Observation,
        steering_angle_rad: float,
        *,
        fault_active: bool = False,
        active_faults: Sequence[str] = (),
        activated_faults: Sequence[str] = (),
        deactivated_faults: Sequence[str] = (),
        true_observation: Optional[Observation] = None,
    ) -> None:
        """Add one telemetry row."""
        row: Dict[str, object] = {
            "time_s": float(time_s),
            "x_m": float(state.x),
            "y_m": float(state.y),
            "heading_rad": float(state.heading),
            "speed_mps": float(state.speed),
            "lateral_error_m": float(observation.lateral_error),
            "heading_error_rad": float(observation.heading_error),
            "sensor_valid": bool(observation.sensor_valid),
            "steering_angle_rad": float(steering_angle_rad),
        }
        if self._include_fault_columns:
            truth = true_observation if true_observation is not None else observation
            row["fault_active"] = bool(fault_active)
            row["active_faults"] = ",".join(active_faults)
            row["fault_activated"] = ",".join(activated_faults)
            row["fault_deactivated"] = ",".join(deactivated_faults)
            row["true_lateral_error_m"] = float(truth.lateral_error)
            row["true_heading_error_rad"] = float(truth.heading_error)
            row["true_curvature_1pm"] = float(truth.curvature)
        self._rows.append(row)

    def to_dataframe(self) -> pd.DataFrame:
        """Return the rows as a DataFrame with the standard columns."""
        columns = ALL_TELEMETRY_COLUMNS if self._include_fault_columns else TELEMETRY_COLUMNS
        return pd.DataFrame(self._rows, columns=list(columns))


def default_results_dir() -> Path:
    """Return TrustDrive/data/results (works on Windows and elsewhere)."""
    return _PROJECT_ROOT / "data" / "results"


def _safe_name(text: str) -> str:
    """Keep letters, digits, '-' and '_' so the file name is valid on Windows."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text)).strip("_")
    return cleaned or "unnamed"


def default_result_path(scenario_id: str, controller_name: str,
                        results_dir: Optional[Union[str, Path]] = None) -> Path:
    """Path of the telemetry CSV for a scenario/controller pair."""
    folder = Path(results_dir) if results_dir is not None else default_results_dir()
    return folder / f"{_safe_name(scenario_id)}__{_safe_name(controller_name)}.csv"


def save_telemetry_csv(telemetry: pd.DataFrame, path: Union[str, Path]) -> Path:
    """Write telemetry to a CSV file (parent folders are created).

    Raises:
        TypeError: if telemetry is not a DataFrame.
        ValueError: if the standard telemetry columns are not all present.
        OSError: if the file cannot be written.
    """
    if not isinstance(telemetry, pd.DataFrame):
        raise TypeError("telemetry must be a pandas DataFrame")
    missing = [c for c in TELEMETRY_COLUMNS if c not in telemetry.columns]
    if missing:
        raise ValueError(f"telemetry is missing column(s): {missing}")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    columns = list(TELEMETRY_COLUMNS) + [
        col for col in FAULT_TELEMETRY_COLUMNS if col in telemetry.columns
    ]
    telemetry[columns].to_csv(target, index=False)
    return target


def save_result_csv(result: SimulationResult,
                    results_dir: Optional[Union[str, Path]] = None) -> Path:
    """Save a SimulationResult's telemetry under data/results/ (or results_dir)."""
    if not isinstance(result, SimulationResult):
        raise TypeError("result must be a SimulationResult")
    path = default_result_path(result.scenario_id, result.controller_name, results_dir)
    return save_telemetry_csv(result.telemetry, path)
