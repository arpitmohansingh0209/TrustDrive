"""Telemetry metric extraction and delta calculation for Phase 9 comparison.

All physical tracking and safety-margin metrics use ground-truth columns
(``true_lateral_error_m``, ``true_heading_error_rad``) when fault telemetry
columns are present, and zero-order hold (ZOH) time weighting over actual
``dt = diff(time_s)`` intervals, matching Phase 7 :mod:`analysis.risk_engine`.
"""

import math
from typing import Dict, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from analysis.risk_models import RiskAssessment
from comparison.config import ComparisonConfig, DEFAULT_COMPARISON_CONFIG
from comparison.models import MetricDelta, RunMetrics
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import SimulationResult, SimulationStatus
from validation.oracle_models import SafetyDecision

_FAULT_COLS: Tuple[str, ...] = (
    "fault_active",
    "true_lateral_error_m",
    "true_heading_error_rad",
    "true_curvature_1pm",
)
_REL_DENOM_EPS: float = 1e-9

# Canonical ordered metric definitions:
# (field_name, unit, better_direction, tolerance_attr)
COMPARED_METRIC_SPECS: Tuple[Tuple[str, str, str, str], ...] = (
    ("risk_score", "pts", "lower", "risk_tie_tolerance"),
    ("completion_fraction", "ratio", "higher", "fraction_tie_tolerance"),
    ("max_abs_lateral_error_m", "m", "lower", "lateral_tie_tolerance_m"),
    ("rms_lateral_error_m", "m", "lower", "lateral_tie_tolerance_m"),
    ("final_abs_lateral_error_m", "m", "lower", "lateral_tie_tolerance_m"),
    ("max_abs_heading_error_rad", "rad", "lower", "heading_tie_tolerance_rad"),
    ("rms_heading_error_rad", "rad", "lower", "heading_tie_tolerance_rad"),
    ("final_abs_heading_error_rad", "rad", "lower", "heading_tie_tolerance_rad"),
    ("lane_departure_fraction", "ratio", "lower", "fraction_tie_tolerance"),
    ("warning_zone_fraction", "ratio", "lower", "fraction_tie_tolerance"),
    ("min_lane_margin_m", "m", "higher", "lateral_tie_tolerance_m"),
    ("min_offroad_margin_m", "m", "higher", "lateral_tie_tolerance_m"),
    ("max_abs_steering_rad", "rad", "neutral", "heading_tie_tolerance_rad"),
    ("rms_steering_rad", "rad", "neutral", "heading_tie_tolerance_rad"),
    ("rms_steering_rate_rps", "rad/s", "lower", "steering_rate_tie_tolerance_rps"),
    ("steering_saturation_fraction", "ratio", "lower", "fraction_tie_tolerance"),
    ("post_fault_max_abs_lateral_error_m", "m", "lower", "lateral_tie_tolerance_m"),
    ("fault_active_fraction", "ratio", "neutral", "fraction_tie_tolerance"),
    ("sensor_invalid_fraction", "ratio", "neutral", "fraction_tie_tolerance"),
)


def _zoh_mean(samples: np.ndarray, dt: np.ndarray) -> float:
    samples_arr = np.asarray(samples, dtype=np.float64)
    dt_arr = np.asarray(dt, dtype=np.float64)
    if samples_arr.ndim != 1 or dt_arr.ndim != 1 or dt_arr.size == 0:
        raise ValueError("samples and dt must be non-empty 1D arrays")
    if samples_arr.shape[0] != dt_arr.shape[0] + 1:
        raise ValueError("samples length must equal len(dt) + 1")
    if not np.all(np.isfinite(samples_arr)) or not np.all(np.isfinite(dt_arr)):
        raise ValueError("samples and dt must contain only finite values")
    if np.any(dt_arr <= 0.0):
        raise ValueError("dt intervals must be strictly positive (> 0)")
    total_dt = float(np.sum(dt_arr))
    val = float(np.sum(samples_arr[:-1] * dt_arr) / total_dt)
    return 0.0 if val == 0.0 else val


def _coerce_bool_series(series: pd.Series, column: str) -> np.ndarray:
    if pd.api.types.is_bool_dtype(series):
        return series.to_numpy(dtype=bool)
    result = np.empty(len(series), dtype=bool)
    for idx, val in enumerate(series.tolist()):
        if isinstance(val, (bool, np.bool_)):
            result[idx] = bool(val)
        elif isinstance(val, (int, np.integer)) and val in (0, 1):
            result[idx] = bool(val)
        elif isinstance(val, str):
            lowered = val.strip().lower()
            if lowered == "true":
                result[idx] = True
            elif lowered == "false":
                result[idx] = False
            else:
                raise ValueError(f"Invalid boolean value in {column!r}: {val!r}")
        else:
            raise ValueError(f"Invalid boolean value in {column!r}: {val!r}")
    return result


def _extract_fault_activation(
    df: pd.DataFrame,
    time_s: np.ndarray,
    fault_columns_present: bool,
) -> Tuple[bool, Optional[float], Optional[int]]:
    if not fault_columns_present:
        return False, None, None
    active_mask = _coerce_bool_series(df["fault_active"], "fault_active")
    if "fault_activated" in df.columns:
        activated_col = np.array(
            [not pd.isna(v) and bool(str(v).strip()) for v in df["fault_activated"].tolist()],
            dtype=bool,
        )
        active_mask = active_mask | activated_col
    if not np.any(active_mask):
        return False, None, None
    first_idx = int(np.argmax(active_mask))
    return True, _clean_zero(float(time_s[first_idx])), first_idx


def _clamp01(value: float) -> float:
    clamped = max(0.0, min(1.0, float(value)))
    return 0.0 if clamped == 0.0 else clamped


def _clean_zero(val: float) -> float:
    return 0.0 if val == 0.0 else float(val)


def extract_run_metrics(
    result: SimulationResult,
    decision: SafetyDecision,
    assessment: Optional[RiskAssessment],
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
) -> RunMetrics:
    """Extract SI metrics from a simulation run, its Phase 7 risk assessment,
    and its Phase 8 safety decision.
    """
    if not isinstance(result, SimulationResult):
        raise TypeError(f"result must be a SimulationResult, got {type(result).__name__}")
    if not isinstance(decision, SafetyDecision):
        raise TypeError(f"decision must be a SafetyDecision, got {type(decision).__name__}")
    if assessment is not None and not isinstance(assessment, RiskAssessment):
        raise TypeError(
            f"assessment must be a RiskAssessment or None, got {type(assessment).__name__}"
        )
    if not isinstance(sim_config, SimulationConfig):
        raise TypeError(
            f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}"
        )

    df = result.telemetry
    fault_cols_present = all(col in df.columns for col in _FAULT_COLS)

    if not decision.data_sufficient or assessment is None:
        sample_count = int(len(df))
        duration_s = 0.0
        if "time_s" in df.columns and len(df) >= 2:
            try:
                times = pd.to_numeric(df["time_s"], errors="raise").to_numpy(dtype=np.float64)
                if np.all(np.isfinite(times)) and times[-1] >= times[0] >= 0.0:
                    duration_s = _clean_zero(float(times[-1] - times[0]))
            except (TypeError, ValueError):
                duration_s = 0.0
        completion_fraction = _clamp01(duration_s / sim_config.duration_s)
        return RunMetrics(
            simulation_status=result.simulation_status,
            sample_count=sample_count,
            duration_s=duration_s,
            completion_fraction=completion_fraction,
            distance_m=0.0,
            data_sufficient=False,
            max_abs_lateral_error_m=None,
            rms_lateral_error_m=None,
            final_abs_lateral_error_m=None,
            max_abs_heading_error_rad=None,
            rms_heading_error_rad=None,
            final_abs_heading_error_rad=None,
            lane_departure_fraction=None,
            warning_zone_fraction=None,
            min_lane_margin_m=None,
            min_offroad_margin_m=None,
            max_abs_steering_rad=None,
            rms_steering_rad=None,
            rms_steering_rate_rps=None,
            steering_saturation_fraction=None,
            fault_columns_present=fault_cols_present,
            fault_active_fraction=None,
            sensor_invalid_fraction=None,
            post_fault_max_abs_lateral_error_m=None,
            fault_activated=None,
            first_fault_activation_time_s=None,
            risk_score=None,
            factor_scores=None,
            oracle_outcome=decision.outcome,
            triggered_rule_ids=decision.triggered_rule_ids,
        )

    summary = assessment.summary
    time_s = pd.to_numeric(df["time_s"], errors="raise").to_numpy(dtype=np.float64)
    dt = np.diff(time_s)

    lat_col = "true_lateral_error_m" if summary.fault_columns_present else "lateral_error_m"
    head_col = "true_heading_error_rad" if summary.fault_columns_present else "heading_error_rad"

    lat_arr = pd.to_numeric(df[lat_col], errors="raise").to_numpy(dtype=np.float64)
    head_arr = pd.to_numeric(df[head_col], errors="raise").to_numpy(dtype=np.float64)
    steer_arr = pd.to_numeric(df["steering_angle_rad"], errors="raise").to_numpy(
        dtype=np.float64
    )

    final_abs_lat = _clean_zero(float(abs(lat_arr[-1])))
    rms_head = _clean_zero(float(math.sqrt(_zoh_mean(head_arr ** 2, dt))))
    final_abs_head = _clean_zero(float(abs(head_arr[-1])))
    max_abs_steer = _clean_zero(float(np.max(np.abs(steer_arr))))
    rms_steer = _clean_zero(float(math.sqrt(_zoh_mean(steer_arr ** 2, dt))))

    half_lane_m = summary.lane_width_m / 2.0
    min_lane_margin = _clean_zero(half_lane_m - summary.max_abs_lateral_error_m)
    min_offroad_margin = _clean_zero(
        summary.offroad_limit_m - summary.max_abs_lateral_error_m
    )

    expected_duration_s = sim_config.num_steps * sim_config.time_step_s
    completion_fraction = (
        1.0
        if result.simulation_status == SimulationStatus.COMPLETED
        and (
            math.isclose(summary.duration_s, sim_config.duration_s, rel_tol=1e-9, abs_tol=1e-9)
            or math.isclose(summary.duration_s, expected_duration_s, rel_tol=1e-9, abs_tol=1e-9)
        )
        else _clamp01(
            summary.duration_s / expected_duration_s
            if expected_duration_s > 0.0
            else summary.duration_s / sim_config.duration_s
        )
    )

    fault_activated, first_fault_time_s, first_fault_idx = _extract_fault_activation(
        df, time_s, summary.fault_columns_present
    )

    prop_raw = assessment.propagation.raw_metrics
    fault_or_invalid_frac = prop_raw.get("fault_or_invalid_fraction", 0.0)
    post_fault_lat: Optional[float] = None
    if fault_or_invalid_frac > 0.0:
        post_fault_lat = _clean_zero(
            float(prop_raw.get("peak_post_lateral_error_m", summary.max_abs_lateral_error_m))
        )
    elif fault_activated and first_fault_idx is not None:
        post_fault_lat = _clean_zero(float(np.max(np.abs(lat_arr[first_fault_idx:]))))

    lik_raw = assessment.likelihood.raw_metrics
    return RunMetrics(
        simulation_status=result.simulation_status,
        sample_count=summary.sample_count,
        duration_s=_clean_zero(summary.duration_s),
        completion_fraction=completion_fraction,
        distance_m=_clean_zero(summary.distance_m),
        data_sufficient=True,
        max_abs_lateral_error_m=_clean_zero(summary.max_abs_lateral_error_m),
        rms_lateral_error_m=_clean_zero(summary.rms_lateral_error_m),
        final_abs_lateral_error_m=final_abs_lat,
        max_abs_heading_error_rad=_clean_zero(summary.max_abs_heading_error_rad),
        rms_heading_error_rad=rms_head,
        final_abs_heading_error_rad=final_abs_head,
        lane_departure_fraction=_clean_zero(float(lik_raw["departure_fraction"])),
        warning_zone_fraction=_clean_zero(float(lik_raw["warning_fraction"])),
        min_lane_margin_m=min_lane_margin,
        min_offroad_margin_m=min_offroad_margin,
        max_abs_steering_rad=max_abs_steer,
        rms_steering_rad=rms_steer,
        rms_steering_rate_rps=_clean_zero(summary.rms_steering_rate_rps),
        steering_saturation_fraction=_clean_zero(
            float(lik_raw["steering_saturation_fraction"])
        ),
        fault_columns_present=summary.fault_columns_present,
        fault_active_fraction=_clean_zero(summary.fault_active_fraction),
        sensor_invalid_fraction=_clean_zero(summary.sensor_invalid_fraction),
        post_fault_max_abs_lateral_error_m=post_fault_lat,
        fault_activated=fault_activated,
        first_fault_activation_time_s=first_fault_time_s,
        risk_score=_clean_zero(assessment.risk_score),
        factor_scores=dict(assessment.factor_scores),
        oracle_outcome=decision.outcome,
        triggered_rule_ids=decision.triggered_rule_ids,
    )


def compute_metric_deltas(
    baseline_metrics: RunMetrics,
    candidate_metrics: RunMetrics,
    config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
) -> Dict[str, MetricDelta]:
    """Compute ``candidate - baseline`` deltas and assessments for all metrics."""
    if not isinstance(baseline_metrics, RunMetrics):
        raise TypeError("baseline_metrics must be a RunMetrics")
    if not isinstance(candidate_metrics, RunMetrics):
        raise TypeError("candidate_metrics must be a RunMetrics")
    if not isinstance(config, ComparisonConfig):
        raise TypeError("config must be a ComparisonConfig")

    deltas: Dict[str, MetricDelta] = {}
    for metric_name, unit, better_dir, tol_attr in COMPARED_METRIC_SPECS:
        base_val: Optional[float] = getattr(baseline_metrics, metric_name)
        cand_val: Optional[float] = getattr(candidate_metrics, metric_name)
        tol = float(getattr(config, tol_attr))

        if base_val is None or cand_val is None:
            deltas[metric_name] = MetricDelta(
                metric_name=metric_name,
                unit=unit,
                better_direction=better_dir,
                baseline_value=base_val,
                candidate_value=cand_val,
                delta=None,
                relative_change_pct=None,
                assessment="unavailable",
            )
            continue

        diff = _clean_zero(cand_val - base_val)
        if abs(base_val) > _REL_DENOM_EPS:
            rel_pct: Optional[float] = _clean_zero(100.0 * diff / abs(base_val))
        else:
            rel_pct = None

        if abs(diff) <= tol:
            assessment = "tie"
        elif better_dir == "lower":
            assessment = "improved" if diff < 0.0 else "regressed"
        elif better_dir == "higher":
            assessment = "improved" if diff > 0.0 else "regressed"
        else:
            assessment = "contextual"

        deltas[metric_name] = MetricDelta(
            metric_name=metric_name,
            unit=unit,
            better_direction=better_dir,
            baseline_value=base_val,
            candidate_value=cand_val,
            delta=diff,
            relative_change_pct=rel_pct,
            assessment=assessment,
        )

    # Also include normalized S, L, E, P factor deltas as explicit entries.
    b_factors: Mapping[str, float] = baseline_metrics.factor_scores or {}
    c_factors: Mapping[str, float] = candidate_metrics.factor_scores or {}
    for factor_key in ("S", "L", "E", "P"):
        metric_name = f"factor_{factor_key}"
        better_dir = "neutral" if factor_key == "E" else "lower"
        b_val = b_factors.get(factor_key)
        c_val = c_factors.get(factor_key)
        if b_val is None or c_val is None:
            deltas[metric_name] = MetricDelta(
                metric_name=metric_name,
                unit="score",
                better_direction=better_dir,
                baseline_value=b_val,
                candidate_value=c_val,
                delta=None,
                relative_change_pct=None,
                assessment="unavailable",
            )
            continue
        diff = _clean_zero(c_val - b_val)
        rel_pct = (
            _clean_zero(100.0 * diff / abs(b_val))
            if abs(b_val) > _REL_DENOM_EPS
            else None
        )
        if abs(diff) <= config.fraction_tie_tolerance:
            assessment = "tie"
        elif better_dir == "lower":
            assessment = "improved" if diff < 0.0 else "regressed"
        else:
            assessment = "contextual"
        deltas[metric_name] = MetricDelta(
            metric_name=metric_name,
            unit="score",
            better_direction=better_dir,
            baseline_value=b_val,
            candidate_value=c_val,
            delta=diff,
            relative_change_pct=rel_pct,
            assessment=assessment,
        )

    return deltas
