"""Deterministic, explainable Risk Engine for TrustDrive (Phase 7).

Evaluates a completed or early-terminated :class:`utils.data_models.SimulationResult`
(optionally paired with its :class:`utils.data_models.ScenarioConfig`) using the
fixed TrustDrive master risk formula:

    R = 100 * (0.40 * S + 0.25 * L + 0.15 * E + 0.20 * P)

Each factor S (Severity), L (Likelihood), E (Exposure), and P (Propagation) is
normalized into ``[0.0, 1.0]`` from validated physical and fault telemetry before
weights are applied. Invalid, missing, or errored telemetry raises
:class:`RiskValidationError` / :class:`InsufficientDataError` instead of
silently producing misleading scores.
"""

from dataclasses import dataclass
import math
from typing import Iterable, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from analysis.risk_config import (
    DEFAULT_RISK_CONFIG,
    MASTER_FORMULA_STR,
    REQUIRED_TELEMETRY_COLUMNS,
    RISK_SCORE_SCALE,
    WEIGHT_EXPOSURE,
    WEIGHT_LIKELIHOOD,
    WEIGHT_PROPAGATION,
    WEIGHT_SEVERITY,
    RiskEngineConfig,
    clamp01,
)
from analysis.risk_models import (
    FactorBreakdown,
    FactorName,
    InsufficientDataError,
    RiskAssessment,
    RiskValidationError,
    TelemetrySummary,
)
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus

_FAULT_REQUIRED_COLUMNS: Tuple[str, ...] = (
    "fault_active",
    "true_lateral_error_m",
    "true_heading_error_rad",
    "true_curvature_1pm",
)


@dataclass(frozen=True)
class _ValidatedTelemetry:
    """Validated numpy arrays and scenario geometry extracted from a run."""

    time_s: np.ndarray
    speed_mps: np.ndarray
    steering_rad: np.ndarray
    sensor_valid: np.ndarray
    true_lat_m: np.ndarray
    true_head_rad: np.ndarray
    obs_lat_m: np.ndarray
    obs_head_rad: np.ndarray
    fault_active: np.ndarray
    fault_columns_present: bool
    lane_width_m: float
    offroad_limit_m: float
    curvature_1pm: float
    curvature_available: bool
    curvature_source: str
    used_scenario_config: bool
    extra_assumptions: Tuple[str, ...]


def _time_weighted_interval_mean(
    interval_values: np.ndarray, dt: np.ndarray
) -> float:
    """Compute a duration-weighted mean over interval quantities aligned with ``dt``."""
    try:
        values = np.asarray(interval_values, dtype=np.float64)
        weights = np.asarray(dt, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"interval_values and dt must be numeric 1D arrays: {exc}"
        ) from exc

    if values.ndim != 1:
        raise ValueError(
            f"interval_values must be 1-dimensional, got {values.ndim}D with shape {values.shape}"
        )
    if weights.ndim != 1:
        raise ValueError(
            f"dt must be 1-dimensional, got {weights.ndim}D with shape {weights.shape}"
        )
    if values.size == 0 or weights.size == 0:
        raise ValueError("interval_values and dt must be non-empty")
    if values.shape != weights.shape:
        raise ValueError(
            f"interval_values shape {values.shape} must match dt shape {weights.shape}"
        )
    if not np.all(np.isfinite(values)):
        raise ValueError("interval_values must contain only finite values")
    if not np.all(np.isfinite(weights)):
        raise ValueError("dt must contain only finite values")
    if np.any(weights <= 0.0):
        raise ValueError("dt intervals must be strictly positive (> 0)")

    total_dt = float(np.sum(weights))
    if not math.isfinite(total_dt) or total_dt <= 0.0:
        raise ValueError(f"Total time span must be finite and > 0, got {total_dt}")
    mean = float(np.sum(values * weights) / total_dt)
    if not math.isfinite(mean):
        raise ValueError("Time-weighted interval mean produced a non-finite result")
    return 0.0 if mean == 0.0 else mean


def _time_weighted_mean(samples: np.ndarray, dt: np.ndarray) -> float:
    """Compute a time-weighted mean using a zero-order hold (ZOH) convention.

    Each sample ``k`` (``0 <= k < N - 1``) represents the interval ``[t_k, t_{k+1})``
    of duration ``dt[k] = t_{k+1} - t_k``. The final terminal sample at ``t_{N-1}``
    has zero duration under ZOH (while still contributing to peak metrics).
    """
    try:
        values = np.asarray(samples, dtype=np.float64)
        weights = np.asarray(dt, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"samples and dt must be numeric 1D arrays: {exc}"
        ) from exc

    if values.ndim != 1:
        raise ValueError(
            f"samples must be 1-dimensional, got {values.ndim}D with shape {values.shape}"
        )
    if weights.ndim != 1:
        raise ValueError(
            f"dt must be 1-dimensional, got {weights.ndim}D with shape {weights.shape}"
        )
    if values.size == 0 or weights.size == 0:
        raise ValueError("samples and dt must be non-empty")
    if values.shape[0] != weights.shape[0] + 1:
        raise ValueError(
            f"samples length ({values.shape[0]}) must equal len(dt) + 1 ({weights.shape[0] + 1})"
        )
    if not np.all(np.isfinite(values)):
        raise ValueError("samples must contain only finite values")
    return _time_weighted_interval_mean(values[:-1], weights)


def _extract_numeric_array(
    df: pd.DataFrame, column: str, *, allow_nan: bool = False
) -> np.ndarray:
    """Extract a column as float64 ndarray, rejecting booleans, strings, and non-finite values."""
    series = df[column]
    if pd.api.types.is_bool_dtype(series):
        raise RiskValidationError(f"Telemetry column {column!r} must be numeric, got bool")

    values = series.to_numpy()
    if values.dtype == object:
        for item in values:
            if isinstance(item, bool):
                raise RiskValidationError(
                    f"Telemetry column {column!r} must be numeric, contains bool"
                )
    try:
        numeric = pd.to_numeric(series, errors="raise").to_numpy(dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise RiskValidationError(
            f"Telemetry column {column!r} contains non-numeric values: {exc}"
        ) from exc

    if np.any(np.isinf(numeric)):
        raise RiskValidationError(f"Telemetry column {column!r} contains infinite values")
    if not allow_nan and not np.all(np.isfinite(numeric)):
        raise InsufficientDataError(
            f"Telemetry column {column!r} contains missing/NaN values"
        )
    return numeric


def _coerce_bool_array(df: pd.DataFrame, column: str) -> np.ndarray:
    """Coerce a boolean telemetry column (including CSV round-tripped values) safely."""
    series = df[column]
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
                raise RiskValidationError(
                    f"Telemetry column {column!r} contains invalid boolean value {val!r}"
                )
        else:
            raise RiskValidationError(
                f"Telemetry column {column!r} contains invalid boolean value {val!r}"
            )
    return result


class RiskEngine:
    """Deterministic, explainable Risk Engine for TrustDrive simulation runs.

    Args:
        risk_config: Configurable prototype thresholds, reference scales, and
            sub-factor weights.
        sim_config: Simulation parameters supplying ``offroad_margin_m``,
            ``max_steering_angle_rad``, ``duration_s``, and fallback
            ``lane_width_m`` when no ``ScenarioConfig`` is supplied.
    """

    def __init__(
        self,
        risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
        sim_config: SimulationConfig = DEFAULT_CONFIG,
    ) -> None:
        if not isinstance(risk_config, RiskEngineConfig):
            raise TypeError(
                f"risk_config must be a RiskEngineConfig, got {type(risk_config).__name__}"
            )
        if not isinstance(sim_config, SimulationConfig):
            raise TypeError(
                f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}"
            )
        self._risk_config = risk_config
        self._sim_config = sim_config

    @property
    def risk_config(self) -> RiskEngineConfig:
        """Read-only risk normalization and threshold configuration."""
        return self._risk_config

    @property
    def sim_config(self) -> SimulationConfig:
        """Read-only simulation configuration used for physical limits."""
        return self._sim_config

    def evaluate(
        self,
        result: SimulationResult,
        scenario: Optional[ScenarioConfig] = None,
    ) -> RiskAssessment:
        """Compute normalized S, L, E, P factors and master risk score R.

        Raises:
            TypeError: if ``result`` or ``scenario`` has an invalid type.
            InsufficientDataError: if the run ended in ``ERROR``, has too few
                samples, is missing required columns, or lacks finite physical
                error telemetry.
            RiskValidationError: if telemetry or scenario metadata is invalid
                or inconsistent.
        """
        data = self._extract_and_validate(result, scenario)

        duration_s = float(data.time_s[-1] - data.time_s[0])
        dt = np.diff(data.time_s)
        distance_m = float(np.sum(data.speed_mps[:-1] * dt))
        mean_speed_mps = _time_weighted_mean(data.speed_mps, dt)
        half_lane_m = data.lane_width_m / 2.0

        severity = self._compute_severity(
            data, result.simulation_status, half_lane_m, mean_speed_mps
        )
        likelihood = self._compute_likelihood(
            data, dt, result.simulation_status, half_lane_m, duration_s
        )
        exposure = self._compute_exposure(data, mean_speed_mps)
        propagation = self._compute_propagation(data, dt, half_lane_m)

        risk_score = RISK_SCORE_SCALE * (
            WEIGHT_SEVERITY * severity.score
            + WEIGHT_LIKELIHOOD * likelihood.score
            + WEIGHT_EXPOSURE * exposure.score
            + WEIGHT_PROPAGATION * propagation.score
        )
        risk_score = max(0.0, min(RISK_SCORE_SCALE, float(risk_score)))

        summary = TelemetrySummary(
            sample_count=int(len(data.time_s)),
            duration_s=duration_s,
            distance_m=distance_m,
            mean_speed_mps=mean_speed_mps,
            lane_width_m=data.lane_width_m,
            offroad_limit_m=data.offroad_limit_m,
            curvature_1pm=data.curvature_1pm,
            max_abs_lateral_error_m=float(np.max(np.abs(data.true_lat_m))),
            rms_lateral_error_m=likelihood.raw_metrics["rms_lateral_error_m"],
            max_abs_heading_error_rad=float(np.max(np.abs(data.true_head_rad))),
            rms_steering_rate_rps=propagation.raw_metrics["rms_steering_rate_rps"],
            fault_columns_present=data.fault_columns_present,
            fault_active_fraction=_time_weighted_mean(data.fault_active, dt),
            sensor_invalid_fraction=_time_weighted_mean(~data.sensor_valid, dt),
            used_scenario_config=data.used_scenario_config,
        )

        assumptions = self._risk_config.prototype_assumptions() + data.extra_assumptions
        explanation = self._build_explanation(
            result, data, risk_score, severity, likelihood, exposure, propagation
        )

        return RiskAssessment(
            scenario_id=result.scenario_id,
            controller_name=result.controller_name,
            simulation_status=result.simulation_status,
            risk_score=risk_score,
            severity=severity,
            likelihood=likelihood,
            exposure=exposure,
            propagation=propagation,
            summary=summary,
            assumptions=assumptions,
            explanation=explanation,
            formula=MASTER_FORMULA_STR,
        )

    def evaluate_batch(
        self,
        items: Iterable[
            Union[SimulationResult, Tuple[SimulationResult, Optional[ScenarioConfig]]]
        ],
    ) -> Tuple[RiskAssessment, ...]:
        """Evaluate a sequence of simulation results deterministically in order."""
        if isinstance(items, (str, bytes)):
            raise TypeError("items must be an iterable of SimulationResult or (result, scenario)")
        assessments: List[RiskAssessment] = []
        for item in items:
            if isinstance(item, SimulationResult):
                assessments.append(self.evaluate(item))
            elif isinstance(item, tuple) and len(item) == 2:
                assessments.append(self.evaluate(item[0], item[1]))
            else:
                raise TypeError(
                    "Each batch item must be a SimulationResult or (SimulationResult, ScenarioConfig)"
                )
        return tuple(assessments)

    def _extract_and_validate(
        self,
        result: SimulationResult,
        scenario: Optional[ScenarioConfig],
    ) -> _ValidatedTelemetry:
        if not isinstance(result, SimulationResult):
            raise TypeError(
                f"result must be a SimulationResult, got {type(result).__name__}"
            )
        if scenario is not None and not isinstance(scenario, ScenarioConfig):
            raise TypeError(
                f"scenario must be a ScenarioConfig or None, got {type(scenario).__name__}"
            )
        if not isinstance(result.scenario_id, str) or not result.scenario_id.strip():
            raise RiskValidationError("SimulationResult.scenario_id must be a non-empty string")
        if not isinstance(result.controller_name, str) or not result.controller_name.strip():
            raise RiskValidationError(
                "SimulationResult.controller_name must be a non-empty string"
            )
        if scenario is not None and scenario.scenario_id != result.scenario_id:
            raise RiskValidationError(
                f"ScenarioConfig.scenario_id ({scenario.scenario_id!r}) does not match "
                f"SimulationResult.scenario_id ({result.scenario_id!r})"
            )

        if result.simulation_status == SimulationStatus.ERROR:
            raise InsufficientDataError(
                f"Cannot score simulation {result.scenario_id!r} ({result.controller_name!r}) "
                "with simulation_status=ERROR"
            )

        df = result.telemetry
        if df.empty or len(df) < self._risk_config.min_samples:
            raise InsufficientDataError(
                f"Telemetry requires at least {self._risk_config.min_samples} rows, "
                f"got {len(df)}"
            )

        missing_cols = [col for col in REQUIRED_TELEMETRY_COLUMNS if col not in df.columns]
        if missing_cols:
            raise InsufficientDataError(
                f"Telemetry is missing required column(s): {missing_cols}"
            )

        time_s = _extract_numeric_array(df, "time_s")
        if np.any(time_s < 0.0):
            raise RiskValidationError("Telemetry 'time_s' must be >= 0")
        dt = np.diff(time_s)
        if np.any(dt <= 0.0):
            raise RiskValidationError("Telemetry 'time_s' must be strictly increasing")

        speed_mps = _extract_numeric_array(df, "speed_mps")
        if np.any(speed_mps < 0.0):
            raise RiskValidationError("Telemetry 'speed_mps' must be >= 0")

        steering_rad = _extract_numeric_array(df, "steering_angle_rad")
        sensor_valid = _coerce_bool_array(df, "sensor_valid")

        present_fault_cols = [col for col in _FAULT_REQUIRED_COLUMNS if col in df.columns]
        fault_columns_present = len(present_fault_cols) == len(_FAULT_REQUIRED_COLUMNS)
        if present_fault_cols and not fault_columns_present:
            missing_fault = [
                col for col in _FAULT_REQUIRED_COLUMNS if col not in df.columns
            ]
            raise InsufficientDataError(
                "Partial fault telemetry columns detected; missing required ground-truth "
                f"column(s): {missing_fault}"
            )

        extra_assumptions: List[str] = []
        if fault_columns_present:
            fault_active = _coerce_bool_array(df, "fault_active")
            true_lat_m = _extract_numeric_array(df, "true_lateral_error_m")
            true_head_rad = _extract_numeric_array(df, "true_heading_error_rad")
            true_curv = _extract_numeric_array(df, "true_curvature_1pm")
            obs_lat_m = _extract_numeric_array(df, "lateral_error_m", allow_nan=True)
            obs_head_rad = _extract_numeric_array(df, "heading_error_rad", allow_nan=True)
            if np.any(sensor_valid & ~np.isfinite(obs_lat_m)):
                raise RiskValidationError(
                    "Telemetry 'lateral_error_m' contains NaN while 'sensor_valid' is True"
                )
            if np.any(sensor_valid & ~np.isfinite(obs_head_rad)):
                raise RiskValidationError(
                    "Telemetry 'heading_error_rad' contains NaN while 'sensor_valid' is True"
                )
        else:
            if not np.all(sensor_valid):
                raise InsufficientDataError(
                    "Cannot evaluate physical risk: sensor_valid=False appears in telemetry, "
                    "but ground-truth fault telemetry is unavailable."
                )

            fault_active = np.zeros(len(df), dtype=bool)
            true_lat_m = _extract_numeric_array(df, "lateral_error_m")
            true_head_rad = _extract_numeric_array(df, "heading_error_rad")
            obs_lat_m = true_lat_m.copy()
            obs_head_rad = true_head_rad.copy()
            true_curv = None

        if bool(fault_active[0] or (not sensor_valid[0])):
            extra_assumptions.append(
                "Fault or invalid sensor began at sample 0; no pre-fault sample exists, "
                "so initial physical lateral error at sample 0 serves as the amplification baseline."
            )

        if scenario is not None:
            lane_width_m = float(scenario.lane_width)
            curvature_1pm = float(scenario.curvature)
            curvature_available = True
            curvature_source = "scenario_config"
            used_scenario_config = True
            if true_curv is not None:
                if float(np.max(np.abs(true_curv - curvature_1pm))) > 1e-6:
                    raise RiskValidationError(
                        "Telemetry 'true_curvature_1pm' does not match ScenarioConfig.curvature"
                    )
        else:
            lane_width_m = float(self._sim_config.lane_width_m)
            used_scenario_config = False
            extra_assumptions.append(
                f"ScenarioConfig not supplied; defaulted lane_width_m={lane_width_m:.2f} m "
                "from SimulationConfig."
            )
            if true_curv is not None:
                curvature_1pm = _time_weighted_mean(true_curv, dt)
                curvature_available = True
                curvature_source = "fault_telemetry"
            else:
                curvature_1pm = 0.0
                curvature_available = False
                curvature_source = "unavailable_assumed_zero"
                extra_assumptions.append(
                    "Road curvature unavailable (neither ScenarioConfig nor true_curvature_1pm provided); "
                    "assumed 0.0 1/m as a backward-compatible fallback, so Exposure curvature demand "
                    "is unmeasured and may be underestimated on curved roads."
                )

        offroad_limit_m = lane_width_m / 2.0 + float(self._sim_config.offroad_margin_m)

        return _ValidatedTelemetry(
            time_s=time_s,
            speed_mps=speed_mps,
            steering_rad=steering_rad,
            sensor_valid=sensor_valid,
            true_lat_m=true_lat_m,
            true_head_rad=true_head_rad,
            obs_lat_m=obs_lat_m,
            obs_head_rad=obs_head_rad,
            fault_active=fault_active,
            fault_columns_present=fault_columns_present,
            lane_width_m=lane_width_m,
            offroad_limit_m=offroad_limit_m,
            curvature_1pm=curvature_1pm,
            curvature_available=curvature_available,
            curvature_source=curvature_source,
            used_scenario_config=used_scenario_config,
            extra_assumptions=tuple(extra_assumptions),
        )

    def _compute_severity(
        self,
        data: _ValidatedTelemetry,
        status: SimulationStatus,
        half_lane_m: float,
        mean_speed_mps: float,
    ) -> FactorBreakdown:
        cfg = self._risk_config
        max_abs_lat = float(np.max(np.abs(data.true_lat_m)))
        max_abs_head = float(np.max(np.abs(data.true_head_rad)))

        if max_abs_lat <= half_lane_m:
            s_lat = cfg.severity_lane_boundary_score * (max_abs_lat / half_lane_m)
        elif self._sim_config.offroad_margin_m > 0.0:
            margin_ratio = (max_abs_lat - half_lane_m) / self._sim_config.offroad_margin_m
            s_lat = cfg.severity_lane_boundary_score + (
                1.0 - cfg.severity_lane_boundary_score
            ) * clamp01(margin_ratio)
        else:
            s_lat = 1.0

        terminated_early = status == SimulationStatus.TERMINATED_EARLY
        if terminated_early:
            s_lat = 1.0
        s_lat = clamp01(s_lat)

        s_head = clamp01(max_abs_head / cfg.severity_heading_ref_rad)
        s_excursion = clamp01(
            cfg.severity_lateral_weight * s_lat + cfg.severity_heading_weight * s_head
        )

        norm_speed = clamp01(mean_speed_mps / cfg.severity_speed_ref_mps)
        speed_multiplier = (
            cfg.severity_speed_base_factor
            + (1.0 - cfg.severity_speed_base_factor) * norm_speed
        )
        s_score = clamp01(s_excursion * speed_multiplier)

        if terminated_early:
            offroad_floor = clamp01(
                cfg.severity_offroad_floor + (1.0 - cfg.severity_offroad_floor) * norm_speed
            )
            s_score = max(s_score, offroad_floor)

        weighted = RISK_SCORE_SCALE * WEIGHT_SEVERITY * s_score
        if terminated_early:
            rationale = (
                f"Off-road exit triggered TERMINATED_EARLY (peak |e_lat|={max_abs_lat:.3f} m "
                f"vs limit {data.offroad_limit_m:.3f} m at {mean_speed_mps:.2f} m/s)."
            )
        else:
            rationale = (
                f"Peak |e_lat|={max_abs_lat:.3f} m (half-lane {half_lane_m:.3f} m), "
                f"peak |e_head|={max_abs_head:.4f} rad, speed={mean_speed_mps:.2f} m/s."
            )

        return FactorBreakdown(
            factor=FactorName.SEVERITY,
            name="Severity",
            score=s_score,
            weight=WEIGHT_SEVERITY,
            weighted_contribution=weighted,
            components={
                "lateral_excursion": s_lat,
                "heading_divergence": s_head,
                "speed_scale": norm_speed,
            },
            raw_metrics={
                "max_abs_lateral_error_m": max_abs_lat,
                "max_abs_heading_error_rad": max_abs_head,
                "mean_speed_mps": mean_speed_mps,
                "half_lane_width_m": half_lane_m,
                "offroad_limit_m": data.offroad_limit_m,
                "terminated_early": 1.0 if terminated_early else 0.0,
            },
            rationale=rationale,
        )

    def _compute_likelihood(
        self,
        data: _ValidatedTelemetry,
        dt: np.ndarray,
        status: SimulationStatus,
        half_lane_m: float,
        duration_s: float,
    ) -> FactorBreakdown:
        cfg = self._risk_config
        abs_lat = np.abs(data.true_lat_m)
        abs_head = np.abs(data.true_head_rad)
        abs_steer = np.abs(data.steering_rad)

        warning_thresh_m = cfg.likelihood_warning_lane_ratio * half_lane_m
        warning_fraction = clamp01(_time_weighted_mean(abs_lat > warning_thresh_m, dt))
        departure_fraction = clamp01(_time_weighted_mean(abs_lat > half_lane_m, dt))

        rms_lat_m = float(np.sqrt(_time_weighted_mean(data.true_lat_m ** 2, dt)))
        l_rms = clamp01(rms_lat_m / half_lane_m)

        heading_warn_fraction = clamp01(
            _time_weighted_mean(abs_head > cfg.likelihood_heading_warning_rad, dt)
        )
        steer_sat_thresh = (
            cfg.likelihood_steering_saturation_ratio * self._sim_config.max_steering_angle_rad
        )
        steer_sat_fraction = clamp01(_time_weighted_mean(abs_steer >= steer_sat_thresh, dt))
        l_control_pressure = clamp01(0.5 * heading_warn_fraction + 0.5 * steer_sat_fraction)

        l_score = clamp01(
            cfg.likelihood_warning_weight * warning_fraction
            + cfg.likelihood_departure_weight * departure_fraction
            + cfg.likelihood_rms_weight * l_rms
            + cfg.likelihood_control_pressure_weight * l_control_pressure
        )

        terminated_early = status == SimulationStatus.TERMINATED_EARLY
        if terminated_early:
            survival_ratio = clamp01(duration_s / self._sim_config.duration_s)
            offroad_floor = clamp01(
                cfg.likelihood_offroad_floor
                + (1.0 - cfg.likelihood_offroad_floor) * (1.0 - survival_ratio)
            )
            l_score = max(l_score, offroad_floor)

        weighted = RISK_SCORE_SCALE * WEIGHT_LIKELIHOOD * l_score
        rationale = (
            f"Warning-zone time={warning_fraction * 100:.1f}%, lane-departure time="
            f"{departure_fraction * 100:.1f}%, RMS lateral error={rms_lat_m:.3f} m"
            + (", elevated by TERMINATED_EARLY." if terminated_early else ".")
        )

        return FactorBreakdown(
            factor=FactorName.LIKELIHOOD,
            name="Likelihood",
            score=l_score,
            weight=WEIGHT_LIKELIHOOD,
            weighted_contribution=weighted,
            components={
                "warning_exceedance": warning_fraction,
                "lane_departure": departure_fraction,
                "rms_lateral_ratio": l_rms,
                "control_pressure": l_control_pressure,
            },
            raw_metrics={
                "warning_threshold_m": warning_thresh_m,
                "warning_fraction": warning_fraction,
                "departure_fraction": departure_fraction,
                "rms_lateral_error_m": rms_lat_m,
                "heading_warning_fraction": heading_warn_fraction,
                "steering_saturation_fraction": steer_sat_fraction,
            },
            rationale=rationale,
        )

    def _compute_exposure(
        self,
        data: _ValidatedTelemetry,
        mean_speed_mps: float,
    ) -> FactorBreakdown:
        cfg = self._risk_config
        abs_curvature = abs(data.curvature_1pm)

        e_speed = clamp01(mean_speed_mps / cfg.exposure_speed_ref_mps)
        e_curvature = clamp01(abs_curvature / cfg.exposure_curvature_ref_1pm)
        e_narrowness = clamp01(
            (cfg.exposure_lane_width_max_m - data.lane_width_m)
            / (cfg.exposure_lane_width_max_m - cfg.exposure_lane_width_min_m)
        )

        e_score = clamp01(
            cfg.exposure_speed_weight * e_speed
            + cfg.exposure_curvature_weight * e_curvature
            + cfg.exposure_narrowness_weight * e_narrowness
        )

        weighted = RISK_SCORE_SCALE * WEIGHT_EXPOSURE * e_score
        if data.curvature_available:
            curv_text = f"|curvature|={abs_curvature:.4f} 1/m (source: {data.curvature_source})"
        else:
            curv_text = (
                "curvature=unavailable (assumed 0.0000 1/m fallback; road curvature unmeasured)"
            )
        rationale = (
            f"Speed={mean_speed_mps:.2f} m/s, {curv_text}, "
            f"lane width={data.lane_width_m:.2f} m."
        )

        return FactorBreakdown(
            factor=FactorName.EXPOSURE,
            name="Exposure",
            score=e_score,
            weight=WEIGHT_EXPOSURE,
            weighted_contribution=weighted,
            components={
                "speed_demand": e_speed,
                "curvature_demand": e_curvature,
                "lane_narrowness": e_narrowness,
            },
            raw_metrics={
                "mean_speed_mps": mean_speed_mps,
                "abs_curvature_1pm": abs_curvature,
                "curvature_available": 1.0 if data.curvature_available else 0.0,
                "lane_width_m": data.lane_width_m,
            },
            rationale=rationale,
        )

    def _compute_propagation(
        self,
        data: _ValidatedTelemetry,
        dt: np.ndarray,
        half_lane_m: float,
    ) -> FactorBreakdown:
        cfg = self._risk_config
        fault_or_invalid = data.fault_active | (~data.sensor_valid)
        p_fault_presence = clamp01(_time_weighted_mean(fault_or_invalid, dt))

        if np.any(fault_or_invalid):
            first_idx = int(np.argmax(fault_or_invalid))
            if first_idx > 0:
                baseline_lat_m = float(abs(data.true_lat_m[first_idx - 1]))
            else:
                # Limitation: when a fault or invalid sensor begins at sample 0, no prior
                # pre-fault sample exists, so sample 0 serves as the baseline (any jump
                # occurring at index 0 itself is absorbed into the baseline).
                baseline_lat_m = float(abs(data.true_lat_m[0]))
            peak_after_m = float(np.max(np.abs(data.true_lat_m[first_idx:])))
        else:
            baseline_lat_m = float(abs(data.true_lat_m[0]))
            peak_after_m = float(np.max(np.abs(data.true_lat_m)))

        error_growth_m = max(0.0, peak_after_m - baseline_lat_m)
        p_amplification = clamp01(error_growth_m / half_lane_m)

        # Combine lateral (normalized by half_lane_m) and heading (normalized by
        # propagation_heading_discrepancy_ref_rad) discrepancies via configurable
        # weights summing to 1.0. Invalid sensor samples are conservatively set
        # to 1.0 on both channels. Observed curvature is omitted because standard
        # TrustDrive telemetry does not record observed curvature.
        lat_discrepancy = np.zeros(len(data.time_s), dtype=np.float64)
        head_discrepancy = np.zeros(len(data.time_s), dtype=np.float64)
        invalid_mask = ~data.sensor_valid
        lat_discrepancy[invalid_mask] = 1.0
        head_discrepancy[invalid_mask] = 1.0
        if data.fault_columns_present:
            valid_mask = data.sensor_valid
            lat_discrepancy[valid_mask] = np.clip(
                np.abs(data.obs_lat_m[valid_mask] - data.true_lat_m[valid_mask])
                / half_lane_m,
                0.0,
                1.0,
            )
            head_discrepancy[valid_mask] = np.clip(
                np.abs(data.obs_head_rad[valid_mask] - data.true_head_rad[valid_mask])
                / cfg.propagation_heading_discrepancy_ref_rad,
                0.0,
                1.0,
            )
        step_discrepancy = np.clip(
            cfg.propagation_lateral_discrepancy_weight * lat_discrepancy
            + cfg.propagation_heading_discrepancy_weight * head_discrepancy,
            0.0,
            1.0,
        )
        p_lat_discrepancy = clamp01(_time_weighted_mean(lat_discrepancy, dt))
        p_head_discrepancy = clamp01(_time_weighted_mean(head_discrepancy, dt))
        p_sensor_discrepancy = clamp01(_time_weighted_mean(step_discrepancy, dt))

        steer_rates = np.abs(np.diff(data.steering_rad)) / dt
        rms_steer_rate = float(np.sqrt(_time_weighted_interval_mean(steer_rates ** 2, dt)))
        p_control_instability = clamp01(
            rms_steer_rate / cfg.propagation_steering_rate_ref_rps
        )

        p_score = clamp01(
            cfg.propagation_fault_presence_weight * p_fault_presence
            + cfg.propagation_amplification_weight * p_amplification
            + cfg.propagation_sensor_discrepancy_weight * p_sensor_discrepancy
            + cfg.propagation_control_instability_weight * p_control_instability
        )

        weighted = RISK_SCORE_SCALE * WEIGHT_PROPAGATION * p_score
        rationale = (
            f"Fault/invalid time={p_fault_presence * 100:.1f}%, physical error growth="
            f"{error_growth_m:.3f} m, sensor discrepancy={p_sensor_discrepancy:.3f} "
            f"(lat={p_lat_discrepancy:.3f}, head={p_head_discrepancy:.3f}), "
            f"RMS steering rate={rms_steer_rate:.3f} rad/s."
        )

        return FactorBreakdown(
            factor=FactorName.PROPAGATION,
            name="Propagation",
            score=p_score,
            weight=WEIGHT_PROPAGATION,
            weighted_contribution=weighted,
            components={
                "fault_presence": p_fault_presence,
                "error_amplification": p_amplification,
                "sensor_discrepancy": p_sensor_discrepancy,
                "control_instability": p_control_instability,
            },
            raw_metrics={
                "fault_or_invalid_fraction": p_fault_presence,
                "baseline_abs_lateral_error_m": baseline_lat_m,
                "peak_post_lateral_error_m": peak_after_m,
                "error_growth_m": error_growth_m,
                "mean_lateral_discrepancy": p_lat_discrepancy,
                "mean_heading_discrepancy": p_head_discrepancy,
                "mean_sensor_discrepancy": p_sensor_discrepancy,
                "rms_steering_rate_rps": rms_steer_rate,
            },
            rationale=rationale,
        )

    @staticmethod
    def _build_explanation(
        result: SimulationResult,
        data: _ValidatedTelemetry,
        risk_score: float,
        severity: FactorBreakdown,
        likelihood: FactorBreakdown,
        exposure: FactorBreakdown,
        propagation: FactorBreakdown,
    ) -> str:
        factors = (severity, likelihood, exposure, propagation)
        dominant = max(factors, key=lambda f: f.weighted_contribution)
        base = (
            f"Scenario {result.scenario_id!r} ({result.controller_name}, "
            f"{result.simulation_status.value}): R={risk_score:.2f}/100 "
            f"[S={severity.score:.3f} (+{severity.weighted_contribution:.2f}), "
            f"L={likelihood.score:.3f} (+{likelihood.weighted_contribution:.2f}), "
            f"E={exposure.score:.3f} (+{exposure.weighted_contribution:.2f}), "
            f"P={propagation.score:.3f} (+{propagation.weighted_contribution:.2f})]. "
            f"Primary contributor: {dominant.name} ({dominant.factor.value})."
        )
        if not data.curvature_available:
            base += (
                " Note: road curvature was unavailable (neither ScenarioConfig nor "
                "true_curvature_1pm provided) and defaulted to 0.0 1/m for Exposure."
            )
        return base


def evaluate_risk(
    result: SimulationResult,
    scenario: Optional[ScenarioConfig] = None,
    *,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
) -> RiskAssessment:
    """Convenience function to evaluate risk for one simulation run."""
    return RiskEngine(risk_config=risk_config, sim_config=sim_config).evaluate(
        result, scenario
    )
