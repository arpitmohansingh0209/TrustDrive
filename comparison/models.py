"""Immutable, serializable data models and exceptions for Phase 9 comparison.

This module depends only on :mod:`comparison.config`, :mod:`analysis`,
:mod:`validation`, :mod:`utils`, and the Python standard library. It never
imports ``simulator``, ``controller``, ``faults``, ``scenarios``, Pygame, or
Streamlit.
"""

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Dict, Mapping, Optional, Tuple

from analysis.risk_models import RiskAssessment
from comparison.config import (
    COMPARISON_SCHEMA_VERSION,
    require_bool,
    require_finite_number,
    require_non_empty_str,
    require_non_negative_number,
    require_optional_finite,
    require_optional_non_negative,
    require_optional_unit_interval,
    require_unit_interval,
)
from utils.data_models import SimulationStatus
from validation.oracle_models import SafetyDecision, SafetyOutcome

_TOLERANCE: float = 1e-9
_VALID_ROLES = ("baseline", "candidate")
_VALID_DIRECTIONS = ("lower", "higher", "neutral")
_VALID_ASSESSMENTS = ("improved", "regressed", "tie", "contextual", "unavailable")
_VALID_TRADEOFF_DIRS = ("candidate_advantage", "baseline_advantage", "trade_off")
_VALID_OUTCOME_SHIFTS = ("improved", "unchanged", "regressed")


class ComparisonValidationError(ValueError):
    """Raised when comparison inputs, metrics, or invariants are invalid."""


class UnfairComparisonError(ComparisonValidationError):
    """Raised when Baseline and Candidate runs did not share identical conditions."""


class ComparisonWinner(str, Enum):
    """Relative technical performance verdict between Baseline and Candidate."""

    CANDIDATE = "candidate"
    BASELINE = "baseline"
    TIE = "tie"
    INCONCLUSIVE = "inconclusive"


def _require_non_negative_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value}")
    return value


def _require_positive_int(name: str, value: Any) -> int:
    val = _require_non_negative_int(name, value)
    if val <= 0:
        raise ValueError(f"{name} must be > 0, got {val}")
    return val


def _clean_json_value(path: str, value: Any) -> Any:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ComparisonValidationError(f"{path} must be finite, got {value!r}")
        return 0.0 if value == 0.0 else value
    if isinstance(value, Mapping):
        return {
            str(k): _clean_json_value(f"{path}[{k!r}]", v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [
            _clean_json_value(f"{path}[{idx}]", item)
            for idx, item in enumerate(value)
        ]
    if isinstance(value, tuple):
        return tuple(
            _clean_json_value(f"{path}[{idx}]", item)
            for idx, item in enumerate(value)
        )
    return value


def _clean_json_mapping(name: str, value: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping or None, got {type(value).__name__}")
    return _clean_json_value(name, value)


@dataclass(frozen=True)
class ExecutionConditions:
    """Immutable record and fingerprint of shared scenario/simulation/fault settings."""

    scenario_id: str
    road_type: str
    speed_mps: float
    lane_width_m: float
    curvature_1pm: float
    initial_lateral_position_m: float
    initial_heading_rad: float
    time_step_s: float
    duration_s: float
    num_steps: int
    wheelbase_m: float
    max_steering_angle_rad: float
    offroad_margin_m: float
    random_seed: int
    faults_configured: bool
    faults_enabled_for_scenario: bool
    fault_profile_name: Optional[str]
    fault_specs: Tuple[Dict[str, Any], ...]
    condition_fingerprint: str

    def __post_init__(self) -> None:
        scenario_id = require_non_empty_str("scenario_id", self.scenario_id)
        road_type = require_non_empty_str("road_type", self.road_type)
        speed = require_non_negative_number("speed_mps", self.speed_mps)
        lane_width = require_finite_number("lane_width_m", self.lane_width_m)
        if lane_width <= 0.0:
            raise ComparisonValidationError(f"lane_width_m must be > 0, got {lane_width}")
        curvature = require_finite_number("curvature_1pm", self.curvature_1pm)
        init_lat = require_finite_number(
            "initial_lateral_position_m", self.initial_lateral_position_m
        )
        init_head = require_finite_number("initial_heading_rad", self.initial_heading_rad)

        dt = require_finite_number("time_step_s", self.time_step_s)
        if dt <= 0.0:
            raise ComparisonValidationError(f"time_step_s must be > 0, got {dt}")
        dur = require_finite_number("duration_s", self.duration_s)
        if dur <= 0.0:
            raise ComparisonValidationError(f"duration_s must be > 0, got {dur}")
        num_steps = _require_positive_int("num_steps", self.num_steps)
        wheelbase = require_finite_number("wheelbase_m", self.wheelbase_m)
        if wheelbase <= 0.0:
            raise ComparisonValidationError(f"wheelbase_m must be > 0, got {wheelbase}")
        max_steer = require_finite_number(
            "max_steering_angle_rad", self.max_steering_angle_rad
        )
        if not 0.0 < max_steer < math.pi / 2.0:
            raise ComparisonValidationError(
                f"max_steering_angle_rad must be in (0, pi/2), got {max_steer}"
            )
        offroad = require_non_negative_number("offroad_margin_m", self.offroad_margin_m)
        seed = _require_non_negative_int("random_seed", self.random_seed)

        faults_cfg = require_bool("faults_configured", self.faults_configured)
        faults_en = require_bool(
            "faults_enabled_for_scenario", self.faults_enabled_for_scenario
        )
        profile_name: Optional[str] = None
        if self.fault_profile_name is not None:
            profile_name = require_non_empty_str("fault_profile_name", self.fault_profile_name)

        if isinstance(self.fault_specs, (str, bytes, Mapping)):
            raise TypeError("fault_specs must be a sequence of dictionaries")
        raw_specs = tuple(self.fault_specs)
        for idx, item in enumerate(raw_specs):
            if not isinstance(item, Mapping):
                raise TypeError(f"fault_specs[{idx}] must be a mapping")
        clean_specs = tuple(_clean_json_mapping(f"fault_specs[{idx}]", item) or {} for idx, item in enumerate(raw_specs))

        fingerprint = require_non_empty_str(
            "condition_fingerprint", self.condition_fingerprint
        )

        object.__setattr__(self, "scenario_id", scenario_id)
        object.__setattr__(self, "road_type", road_type)
        object.__setattr__(self, "speed_mps", speed)
        object.__setattr__(self, "lane_width_m", lane_width)
        object.__setattr__(self, "curvature_1pm", curvature)
        object.__setattr__(self, "initial_lateral_position_m", init_lat)
        object.__setattr__(self, "initial_heading_rad", init_head)
        object.__setattr__(self, "time_step_s", dt)
        object.__setattr__(self, "duration_s", dur)
        object.__setattr__(self, "num_steps", num_steps)
        object.__setattr__(self, "wheelbase_m", wheelbase)
        object.__setattr__(self, "max_steering_angle_rad", max_steer)
        object.__setattr__(self, "offroad_margin_m", offroad)
        object.__setattr__(self, "random_seed", seed)
        object.__setattr__(self, "faults_configured", faults_cfg)
        object.__setattr__(self, "faults_enabled_for_scenario", faults_en)
        object.__setattr__(self, "fault_profile_name", profile_name)
        object.__setattr__(self, "fault_specs", clean_specs)
        object.__setattr__(self, "condition_fingerprint", fingerprint)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize shared execution conditions to a JSON-ready dictionary."""
        return {
            "scenario_id": self.scenario_id,
            "road_type": self.road_type,
            "speed_mps": self.speed_mps,
            "lane_width_m": self.lane_width_m,
            "curvature_1pm": self.curvature_1pm,
            "initial_lateral_position_m": self.initial_lateral_position_m,
            "initial_heading_rad": self.initial_heading_rad,
            "time_step_s": self.time_step_s,
            "duration_s": self.duration_s,
            "num_steps": self.num_steps,
            "wheelbase_m": self.wheelbase_m,
            "max_steering_angle_rad": self.max_steering_angle_rad,
            "offroad_margin_m": self.offroad_margin_m,
            "random_seed": self.random_seed,
            "faults_configured": self.faults_configured,
            "faults_enabled_for_scenario": self.faults_enabled_for_scenario,
            "fault_profile_name": self.fault_profile_name,
            "fault_specs": [dict(spec) for spec in self.fault_specs],
            "condition_fingerprint": self.condition_fingerprint,
        }


@dataclass(frozen=True)
class RunMetrics:
    """SI performance, safety-margin, control, and risk/oracle metrics for one run."""

    simulation_status: SimulationStatus
    sample_count: int
    duration_s: float
    completion_fraction: float
    distance_m: float
    data_sufficient: bool
    max_abs_lateral_error_m: Optional[float]
    rms_lateral_error_m: Optional[float]
    final_abs_lateral_error_m: Optional[float]
    max_abs_heading_error_rad: Optional[float]
    rms_heading_error_rad: Optional[float]
    final_abs_heading_error_rad: Optional[float]
    lane_departure_fraction: Optional[float]
    warning_zone_fraction: Optional[float]
    min_lane_margin_m: Optional[float]
    min_offroad_margin_m: Optional[float]
    max_abs_steering_rad: Optional[float]
    rms_steering_rad: Optional[float]
    rms_steering_rate_rps: Optional[float]
    steering_saturation_fraction: Optional[float]
    fault_columns_present: bool
    fault_active_fraction: Optional[float]
    sensor_invalid_fraction: Optional[float]
    post_fault_max_abs_lateral_error_m: Optional[float]
    risk_score: Optional[float]
    factor_scores: Optional[Mapping[str, float]]
    oracle_outcome: SafetyOutcome
    triggered_rule_ids: Tuple[str, ...]
    fault_activated: Optional[bool] = None
    first_fault_activation_time_s: Optional[float] = None

    def __post_init__(self) -> None:
        sim_status = (
            self.simulation_status
            if isinstance(self.simulation_status, SimulationStatus)
            else SimulationStatus(self.simulation_status)
        )
        outcome = (
            self.oracle_outcome
            if isinstance(self.oracle_outcome, SafetyOutcome)
            else SafetyOutcome(self.oracle_outcome)
        )
        samples = _require_non_negative_int("sample_count", self.sample_count)
        duration = require_non_negative_number("duration_s", self.duration_s)
        comp_frac = require_unit_interval("completion_fraction", self.completion_fraction)
        distance = require_non_negative_number("distance_m", self.distance_m)
        sufficient = require_bool("data_sufficient", self.data_sufficient)
        fault_cols = require_bool("fault_columns_present", self.fault_columns_present)

        max_lat = require_optional_non_negative(
            "max_abs_lateral_error_m", self.max_abs_lateral_error_m
        )
        rms_lat = require_optional_non_negative(
            "rms_lateral_error_m", self.rms_lateral_error_m
        )
        fin_lat = require_optional_non_negative(
            "final_abs_lateral_error_m", self.final_abs_lateral_error_m
        )
        max_head = require_optional_non_negative(
            "max_abs_heading_error_rad", self.max_abs_heading_error_rad
        )
        rms_head = require_optional_non_negative(
            "rms_heading_error_rad", self.rms_heading_error_rad
        )
        fin_head = require_optional_non_negative(
            "final_abs_heading_error_rad", self.final_abs_heading_error_rad
        )
        dep_frac = require_optional_unit_interval(
            "lane_departure_fraction", self.lane_departure_fraction
        )
        warn_frac = require_optional_unit_interval(
            "warning_zone_fraction", self.warning_zone_fraction
        )
        min_lane = require_optional_finite("min_lane_margin_m", self.min_lane_margin_m)
        min_off = require_optional_finite(
            "min_offroad_margin_m", self.min_offroad_margin_m
        )
        max_steer = require_optional_non_negative(
            "max_abs_steering_rad", self.max_abs_steering_rad
        )
        rms_steer = require_optional_non_negative(
            "rms_steering_rad", self.rms_steering_rad
        )
        rms_rate = require_optional_non_negative(
            "rms_steering_rate_rps", self.rms_steering_rate_rps
        )
        sat_frac = require_optional_unit_interval(
            "steering_saturation_fraction", self.steering_saturation_fraction
        )
        fault_frac = require_optional_unit_interval(
            "fault_active_fraction", self.fault_active_fraction
        )
        invalid_frac = require_optional_unit_interval(
            "sensor_invalid_fraction", self.sensor_invalid_fraction
        )
        post_fault_lat = require_optional_non_negative(
            "post_fault_max_abs_lateral_error_m", self.post_fault_max_abs_lateral_error_m
        )
        fault_activated: Optional[bool] = None
        if self.fault_activated is not None:
            fault_activated = require_bool("fault_activated", self.fault_activated)
        first_fault_time = require_optional_non_negative(
            "first_fault_activation_time_s", self.first_fault_activation_time_s
        )
        if fault_activated is False and first_fault_time is not None:
            raise ComparisonValidationError(
                "first_fault_activation_time_s must be None when fault_activated=False"
            )
        risk = require_optional_finite("risk_score", self.risk_score)
        if risk is not None and not 0.0 <= risk <= 100.0:
            raise ComparisonValidationError(f"risk_score must be in [0, 100], got {risk}")

        clean_factors: Optional[Dict[str, float]] = None
        if self.factor_scores is not None:
            if not isinstance(self.factor_scores, Mapping):
                raise TypeError("factor_scores must be a mapping or None")
            clean_factors = {
                str(k): require_unit_interval(f"factor_scores[{k!r}]", v)
                for k, v in self.factor_scores.items()
            }

        if sufficient:
            if risk is None or clean_factors is None:
                raise ComparisonValidationError(
                    "risk_score and factor_scores are required when data_sufficient=True"
                )
            if set(clean_factors.keys()) != {"S", "L", "E", "P"}:
                raise ComparisonValidationError(
                    "factor_scores must have keys ('S', 'L', 'E', 'P') when data_sufficient=True"
                )
        else:
            if risk is not None or clean_factors is not None:
                raise ComparisonValidationError(
                    "risk_score and factor_scores must be None when data_sufficient=False"
                )
            if outcome != SafetyOutcome.BLOCK_RELEASE:
                raise ComparisonValidationError(
                    "data_sufficient=False must have oracle_outcome=BLOCK_RELEASE"
                )

        if isinstance(self.triggered_rule_ids, (str, bytes)):
            raise TypeError("triggered_rule_ids must be a sequence of strings")
        rule_ids = tuple(
            require_non_empty_str(f"triggered_rule_ids[{i}]", r)
            for i, r in enumerate(self.triggered_rule_ids)
        )

        object.__setattr__(self, "simulation_status", sim_status)
        object.__setattr__(self, "sample_count", samples)
        object.__setattr__(self, "duration_s", duration)
        object.__setattr__(self, "completion_fraction", comp_frac)
        object.__setattr__(self, "distance_m", distance)
        object.__setattr__(self, "data_sufficient", sufficient)
        object.__setattr__(self, "max_abs_lateral_error_m", max_lat)
        object.__setattr__(self, "rms_lateral_error_m", rms_lat)
        object.__setattr__(self, "final_abs_lateral_error_m", fin_lat)
        object.__setattr__(self, "max_abs_heading_error_rad", max_head)
        object.__setattr__(self, "rms_heading_error_rad", rms_head)
        object.__setattr__(self, "final_abs_heading_error_rad", fin_head)
        object.__setattr__(self, "lane_departure_fraction", dep_frac)
        object.__setattr__(self, "warning_zone_fraction", warn_frac)
        object.__setattr__(self, "min_lane_margin_m", min_lane)
        object.__setattr__(self, "min_offroad_margin_m", min_off)
        object.__setattr__(self, "max_abs_steering_rad", max_steer)
        object.__setattr__(self, "rms_steering_rad", rms_steer)
        object.__setattr__(self, "rms_steering_rate_rps", rms_rate)
        object.__setattr__(self, "steering_saturation_fraction", sat_frac)
        object.__setattr__(self, "fault_columns_present", fault_cols)
        object.__setattr__(self, "fault_active_fraction", fault_frac)
        object.__setattr__(self, "sensor_invalid_fraction", invalid_frac)
        object.__setattr__(self, "post_fault_max_abs_lateral_error_m", post_fault_lat)
        object.__setattr__(self, "fault_activated", fault_activated)
        object.__setattr__(self, "first_fault_activation_time_s", first_fault_time)
        object.__setattr__(self, "risk_score", risk)
        object.__setattr__(self, "factor_scores", clean_factors)
        object.__setattr__(self, "oracle_outcome", outcome)
        object.__setattr__(self, "triggered_rule_ids", rule_ids)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize run metrics to a JSON-ready dictionary."""
        return {
            "simulation_status": self.simulation_status.value,
            "sample_count": self.sample_count,
            "duration_s": self.duration_s,
            "completion_fraction": self.completion_fraction,
            "distance_m": self.distance_m,
            "data_sufficient": self.data_sufficient,
            "max_abs_lateral_error_m": self.max_abs_lateral_error_m,
            "rms_lateral_error_m": self.rms_lateral_error_m,
            "final_abs_lateral_error_m": self.final_abs_lateral_error_m,
            "max_abs_heading_error_rad": self.max_abs_heading_error_rad,
            "rms_heading_error_rad": self.rms_heading_error_rad,
            "final_abs_heading_error_rad": self.final_abs_heading_error_rad,
            "lane_departure_fraction": self.lane_departure_fraction,
            "warning_zone_fraction": self.warning_zone_fraction,
            "min_lane_margin_m": self.min_lane_margin_m,
            "min_offroad_margin_m": self.min_offroad_margin_m,
            "max_abs_steering_rad": self.max_abs_steering_rad,
            "rms_steering_rad": self.rms_steering_rad,
            "rms_steering_rate_rps": self.rms_steering_rate_rps,
            "steering_saturation_fraction": self.steering_saturation_fraction,
            "fault_columns_present": self.fault_columns_present,
            "fault_active_fraction": self.fault_active_fraction,
            "sensor_invalid_fraction": self.sensor_invalid_fraction,
            "post_fault_max_abs_lateral_error_m": self.post_fault_max_abs_lateral_error_m,
            "fault_activated": self.fault_activated,
            "first_fault_activation_time_s": self.first_fault_activation_time_s,
            "risk_score": self.risk_score,
            "factor_scores": dict(self.factor_scores) if self.factor_scores is not None else None,
            "oracle_outcome": self.oracle_outcome.value,
            "triggered_rule_ids": list(self.triggered_rule_ids),
        }


@dataclass(frozen=True)
class ControllerRunEvaluation:
    """Complete Phase 7 + Phase 8 + telemetry evaluation for one controller run."""

    role: str
    controller_name: str
    controller_config: Optional[Mapping[str, Any]]
    metrics: RunMetrics
    risk_assessment: Optional[RiskAssessment]
    safety_decision: SafetyDecision
    failure_reason: Optional[str] = None

    def __post_init__(self) -> None:
        role = require_non_empty_str("role", self.role).lower()
        if role not in _VALID_ROLES:
            raise ComparisonValidationError(
                f"role must be one of {_VALID_ROLES}, got {role!r}"
            )
        ctrl_name = require_non_empty_str("controller_name", self.controller_name)
        ctrl_cfg = _clean_json_mapping("controller_config", self.controller_config)

        if not isinstance(self.metrics, RunMetrics):
            raise TypeError(f"metrics must be a RunMetrics, got {type(self.metrics).__name__}")
        if not isinstance(self.safety_decision, SafetyDecision):
            raise TypeError(
                f"safety_decision must be a SafetyDecision, got {type(self.safety_decision).__name__}"
            )
        if self.risk_assessment is not None and not isinstance(
            self.risk_assessment, RiskAssessment
        ):
            raise TypeError(
                f"risk_assessment must be a RiskAssessment or None, got {type(self.risk_assessment).__name__}"
            )

        if self.metrics.data_sufficient != self.safety_decision.data_sufficient:
            raise ComparisonValidationError(
                "metrics.data_sufficient does not match safety_decision.data_sufficient"
            )
        if self.metrics.oracle_outcome != self.safety_decision.outcome:
            raise ComparisonValidationError(
                "metrics.oracle_outcome does not match safety_decision.outcome"
            )
        if self.metrics.data_sufficient and self.risk_assessment is None:
            raise ComparisonValidationError(
                "risk_assessment is required when data_sufficient=True"
            )
        if not self.metrics.data_sufficient and self.risk_assessment is not None:
            raise ComparisonValidationError(
                "risk_assessment must be None when data_sufficient=False"
            )
        if self.risk_assessment is not None and self.metrics.risk_score is not None:
            if not math.isclose(
                self.risk_assessment.risk_score,
                self.metrics.risk_score,
                rel_tol=1e-9,
                abs_tol=_TOLERANCE,
            ):
                raise ComparisonValidationError(
                    "metrics.risk_score does not match risk_assessment.risk_score"
                )

        reason: Optional[str] = None
        if self.failure_reason is not None:
            reason = require_non_empty_str("failure_reason", self.failure_reason)

        object.__setattr__(self, "role", role)
        object.__setattr__(self, "controller_name", ctrl_name)
        object.__setattr__(self, "controller_config", ctrl_cfg)
        object.__setattr__(self, "failure_reason", reason)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize controller run evaluation to a JSON-ready dictionary."""
        return {
            "role": self.role,
            "controller_name": self.controller_name,
            "controller_config": (
                dict(self.controller_config) if self.controller_config is not None else None
            ),
            "metrics": self.metrics.to_dict(),
            "risk_assessment": (
                self.risk_assessment.to_dict() if self.risk_assessment is not None else None
            ),
            "safety_decision": self.safety_decision.to_dict(),
            "failure_reason": self.failure_reason,
        }


@dataclass(frozen=True)
class MetricDelta:
    """Comparison of a single scalar metric between Baseline and Candidate."""

    metric_name: str
    unit: str
    better_direction: str
    baseline_value: Optional[float]
    candidate_value: Optional[float]
    delta: Optional[float]
    relative_change_pct: Optional[float]
    assessment: str

    def __post_init__(self) -> None:
        name = require_non_empty_str("metric_name", self.metric_name)
        if not isinstance(self.unit, str):
            raise TypeError(f"unit must be a str, got {type(self.unit).__name__}")
        direction = require_non_empty_str("better_direction", self.better_direction)
        if direction not in _VALID_DIRECTIONS:
            raise ComparisonValidationError(
                f"better_direction must be one of {_VALID_DIRECTIONS}, got {direction!r}"
            )
        assessment = require_non_empty_str("assessment", self.assessment)
        if assessment not in _VALID_ASSESSMENTS:
            raise ComparisonValidationError(
                f"assessment must be one of {_VALID_ASSESSMENTS}, got {assessment!r}"
            )

        base = require_optional_finite("baseline_value", self.baseline_value)
        cand = require_optional_finite("candidate_value", self.candidate_value)
        delta = require_optional_finite("delta", self.delta)
        rel = require_optional_finite("relative_change_pct", self.relative_change_pct)

        if base is not None and cand is not None:
            expected_delta = 0.0 if (cand - base) == 0.0 else (cand - base)
            if delta is None or not math.isclose(
                delta, expected_delta, rel_tol=1e-9, abs_tol=_TOLERANCE
            ):
                raise ComparisonValidationError(
                    f"MetricDelta({name}): delta ({delta}) != candidate - baseline ({expected_delta})"
                )
        else:
            if delta is not None:
                raise ComparisonValidationError(
                    f"MetricDelta({name}): delta must be None when either value is None"
                )
            if assessment != "unavailable":
                raise ComparisonValidationError(
                    f"MetricDelta({name}): assessment must be 'unavailable' when values are missing"
                )

        object.__setattr__(self, "metric_name", name)
        object.__setattr__(self, "better_direction", direction)
        object.__setattr__(self, "baseline_value", base)
        object.__setattr__(self, "candidate_value", cand)
        object.__setattr__(self, "delta", delta)
        object.__setattr__(self, "relative_change_pct", rel)
        object.__setattr__(self, "assessment", assessment)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize metric delta to a JSON-ready dictionary."""
        return {
            "metric_name": self.metric_name,
            "unit": self.unit,
            "better_direction": self.better_direction,
            "baseline_value": self.baseline_value,
            "candidate_value": self.candidate_value,
            "delta": self.delta,
            "relative_change_pct": self.relative_change_pct,
            "assessment": self.assessment,
        }


@dataclass(frozen=True)
class TradeOffItem:
    """Explicitly surfaced advantage, disadvantage, or cross-metric trade-off."""

    category: str
    metric_name: str
    direction: str
    summary: str

    def __post_init__(self) -> None:
        cat = require_non_empty_str("category", self.category)
        metric = require_non_empty_str("metric_name", self.metric_name)
        direction = require_non_empty_str("direction", self.direction)
        if direction not in _VALID_TRADEOFF_DIRS:
            raise ComparisonValidationError(
                f"direction must be one of {_VALID_TRADEOFF_DIRS}, got {direction!r}"
            )
        summary = require_non_empty_str("summary", self.summary)

        object.__setattr__(self, "category", cat)
        object.__setattr__(self, "metric_name", metric)
        object.__setattr__(self, "direction", direction)
        object.__setattr__(self, "summary", summary)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "metric_name": self.metric_name,
            "direction": self.direction,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class RiskAndOracleComparison:
    """Comparison of Phase 7 risk scores/factors and Phase 8 Safety Oracle verdicts."""

    baseline_risk_score: Optional[float]
    candidate_risk_score: Optional[float]
    risk_score_delta: Optional[float]
    factor_deltas: Mapping[str, Optional[float]]
    exposure_comparable: bool
    exposure_invariant: Optional[bool]
    baseline_outcome: SafetyOutcome
    candidate_outcome: SafetyOutcome
    outcome_shift: str
    baseline_only_triggered_rules: Tuple[str, ...]
    candidate_only_triggered_rules: Tuple[str, ...]
    shared_triggered_rules: Tuple[str, ...]

    def __post_init__(self) -> None:
        b_risk = require_optional_finite("baseline_risk_score", self.baseline_risk_score)
        c_risk = require_optional_finite("candidate_risk_score", self.candidate_risk_score)
        r_delta = require_optional_finite("risk_score_delta", self.risk_score_delta)

        if b_risk is not None and c_risk is not None:
            expected_delta = 0.0 if (c_risk - b_risk) == 0.0 else (c_risk - b_risk)
            if r_delta is None or not math.isclose(
                r_delta, expected_delta, rel_tol=1e-9, abs_tol=_TOLERANCE
            ):
                raise ComparisonValidationError(
                    f"risk_score_delta ({r_delta}) does not match candidate - baseline ({expected_delta})"
                )
        elif r_delta is not None:
            raise ComparisonValidationError(
                "risk_score_delta must be None when either risk score is None"
            )

        if not isinstance(self.factor_deltas, Mapping):
            raise TypeError("factor_deltas must be a mapping")
        expected_keys = ("S", "L", "E", "P")
        if set(self.factor_deltas.keys()) != set(expected_keys):
            raise ComparisonValidationError(
                f"factor_deltas must have keys {expected_keys}, got {tuple(self.factor_deltas.keys())}"
            )
        clean_deltas = {
            k: require_optional_finite(f"factor_deltas[{k!r}]", self.factor_deltas[k])
            for k in expected_keys
        }

        exp_comp = require_bool("exposure_comparable", self.exposure_comparable)
        if exp_comp:
            if self.exposure_invariant is None:
                raise ComparisonValidationError(
                    "exposure_invariant must be a bool when exposure_comparable=True"
                )
            exp_inv: Optional[bool] = require_bool(
                "exposure_invariant", self.exposure_invariant
            )
        else:
            if self.exposure_invariant is not None:
                raise ComparisonValidationError(
                    "exposure_invariant must be None when exposure_comparable=False"
                )
            exp_inv = None

        b_out = (
            self.baseline_outcome
            if isinstance(self.baseline_outcome, SafetyOutcome)
            else SafetyOutcome(self.baseline_outcome)
        )
        c_out = (
            self.candidate_outcome
            if isinstance(self.candidate_outcome, SafetyOutcome)
            else SafetyOutcome(self.candidate_outcome)
        )
        shift = require_non_empty_str("outcome_shift", self.outcome_shift)
        if shift not in _VALID_OUTCOME_SHIFTS:
            raise ComparisonValidationError(
                f"outcome_shift must be one of {_VALID_OUTCOME_SHIFTS}, got {shift!r}"
            )

        b_only = tuple(
            require_non_empty_str(f"baseline_only_triggered_rules[{i}]", r)
            for i, r in enumerate(self.baseline_only_triggered_rules)
        )
        c_only = tuple(
            require_non_empty_str(f"candidate_only_triggered_rules[{i}]", r)
            for i, r in enumerate(self.candidate_only_triggered_rules)
        )
        shared = tuple(
            require_non_empty_str(f"shared_triggered_rules[{i}]", r)
            for i, r in enumerate(self.shared_triggered_rules)
        )

        object.__setattr__(self, "baseline_risk_score", b_risk)
        object.__setattr__(self, "candidate_risk_score", c_risk)
        object.__setattr__(self, "risk_score_delta", r_delta)
        object.__setattr__(self, "factor_deltas", clean_deltas)
        object.__setattr__(self, "exposure_comparable", exp_comp)
        object.__setattr__(self, "exposure_invariant", exp_inv)
        object.__setattr__(self, "baseline_outcome", b_out)
        object.__setattr__(self, "candidate_outcome", c_out)
        object.__setattr__(self, "outcome_shift", shift)
        object.__setattr__(self, "baseline_only_triggered_rules", b_only)
        object.__setattr__(self, "candidate_only_triggered_rules", c_only)
        object.__setattr__(self, "shared_triggered_rules", shared)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "baseline_risk_score": self.baseline_risk_score,
            "candidate_risk_score": self.candidate_risk_score,
            "risk_score_delta": self.risk_score_delta,
            "factor_deltas": dict(self.factor_deltas),
            "exposure_comparable": self.exposure_comparable,
            "exposure_invariant": self.exposure_invariant,
            "baseline_outcome": self.baseline_outcome.value,
            "candidate_outcome": self.candidate_outcome.value,
            "outcome_shift": self.outcome_shift,
            "baseline_only_triggered_rules": list(self.baseline_only_triggered_rules),
            "candidate_only_triggered_rules": list(self.candidate_only_triggered_rules),
            "shared_triggered_rules": list(self.shared_triggered_rules),
        }


@dataclass(frozen=True)
class ScenarioComparison:
    """Structured, serializable Baseline vs Candidate comparison for one scenario."""

    scenario_id: str
    conditions: ExecutionConditions
    baseline: ControllerRunEvaluation
    candidate: ControllerRunEvaluation
    metric_deltas: Mapping[str, MetricDelta]
    risk_and_oracle: RiskAndOracleComparison
    winner: ComparisonWinner
    winner_basis: str
    both_blocked: bool
    improvements: Tuple[str, ...]
    regressions: Tuple[str, ...]
    trade_offs: Tuple[TradeOffItem, ...]
    explanation: str
    assumptions: Tuple[str, ...]
    schema_version: int = COMPARISON_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if isinstance(self.schema_version, bool) or self.schema_version != COMPARISON_SCHEMA_VERSION:
            raise ComparisonValidationError(
                f"schema_version must be {COMPARISON_SCHEMA_VERSION}, got {self.schema_version!r}"
            )
        scenario_id = require_non_empty_str("scenario_id", self.scenario_id)
        if not isinstance(self.conditions, ExecutionConditions):
            raise TypeError("conditions must be an ExecutionConditions instance")
        if self.conditions.scenario_id != scenario_id:
            raise ComparisonValidationError(
                f"scenario_id ({scenario_id!r}) != conditions.scenario_id ({self.conditions.scenario_id!r})"
            )
        if not isinstance(self.baseline, ControllerRunEvaluation) or self.baseline.role != "baseline":
            raise ComparisonValidationError("baseline must be a ControllerRunEvaluation with role='baseline'")
        if not isinstance(self.candidate, ControllerRunEvaluation) or self.candidate.role != "candidate":
            raise ComparisonValidationError("candidate must be a ControllerRunEvaluation with role='candidate'")
        if not isinstance(self.metric_deltas, Mapping):
            raise TypeError("metric_deltas must be a mapping")
        clean_deltas: Dict[str, MetricDelta] = {}
        for k, v in self.metric_deltas.items():
            if not isinstance(v, MetricDelta):
                raise TypeError(f"metric_deltas[{k!r}] must be a MetricDelta")
            clean_deltas[str(k)] = v

        if not isinstance(self.risk_and_oracle, RiskAndOracleComparison):
            raise TypeError("risk_and_oracle must be a RiskAndOracleComparison")

        winner = (
            self.winner
            if isinstance(self.winner, ComparisonWinner)
            else ComparisonWinner(self.winner)
        )
        winner_basis = require_non_empty_str("winner_basis", self.winner_basis)
        both_blocked = require_bool("both_blocked", self.both_blocked)
        expected_both_blocked = (
            self.baseline.safety_decision.blocked and self.candidate.safety_decision.blocked
        )
        if both_blocked != expected_both_blocked:
            raise ComparisonValidationError(
                f"both_blocked ({both_blocked}) does not match controller SafetyDecisions ({expected_both_blocked})"
            )

        improvements = tuple(
            require_non_empty_str(f"improvements[{i}]", s)
            for i, s in enumerate(self.improvements)
        )
        regressions = tuple(
            require_non_empty_str(f"regressions[{i}]", s)
            for i, s in enumerate(self.regressions)
        )
        if isinstance(self.trade_offs, (str, bytes)):
            raise TypeError("trade_offs must be a sequence of TradeOffItem")
        trade_offs = tuple(self.trade_offs)
        for idx, item in enumerate(trade_offs):
            if not isinstance(item, TradeOffItem):
                raise TypeError(f"trade_offs[{idx}] must be a TradeOffItem")

        explanation = require_non_empty_str("explanation", self.explanation)
        if both_blocked and "BLOCK_RELEASE" not in explanation:
            raise ComparisonValidationError(
                "explanation must explicitly report BLOCK_RELEASE when both controllers are blocked"
            )
        assumptions = tuple(
            require_non_empty_str(f"assumptions[{i}]", s)
            for i, s in enumerate(self.assumptions)
        )

        object.__setattr__(self, "scenario_id", scenario_id)
        object.__setattr__(self, "metric_deltas", clean_deltas)
        object.__setattr__(self, "winner", winner)
        object.__setattr__(self, "winner_basis", winner_basis)
        object.__setattr__(self, "both_blocked", both_blocked)
        object.__setattr__(self, "improvements", improvements)
        object.__setattr__(self, "regressions", regressions)
        object.__setattr__(self, "trade_offs", trade_offs)
        object.__setattr__(self, "explanation", explanation)
        object.__setattr__(self, "assumptions", assumptions)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the complete scenario comparison to a JSON-ready dictionary."""
        return {
            "schema_version": self.schema_version,
            "scenario_id": self.scenario_id,
            "conditions": self.conditions.to_dict(),
            "baseline": self.baseline.to_dict(),
            "candidate": self.candidate.to_dict(),
            "metric_deltas": {k: v.to_dict() for k, v in self.metric_deltas.items()},
            "risk_and_oracle": self.risk_and_oracle.to_dict(),
            "winner": self.winner.value,
            "winner_basis": self.winner_basis,
            "both_blocked": self.both_blocked,
            "improvements": list(self.improvements),
            "regressions": list(self.regressions),
            "trade_offs": [item.to_dict() for item in self.trade_offs],
            "explanation": self.explanation,
            "assumptions": list(self.assumptions),
        }


@dataclass(frozen=True)
class BatchComparisonSummary:
    """Factual multi-scenario aggregation of Baseline vs Candidate comparisons.

    Note: This summary provides informational comparison statistics only.
    Suite-level release gates and release recommendations belong to Phase 10.
    """

    comparisons: Tuple[ScenarioComparison, ...]
    total_scenarios: int
    candidate_wins: int
    baseline_wins: int
    ties: int
    inconclusive_count: int
    baseline_outcome_counts: Mapping[str, int]
    candidate_outcome_counts: Mapping[str, int]
    oracle_improvements: int
    oracle_regressions: int
    mean_risk_delta: Optional[float]
    best_risk_improvement: Optional[Tuple[str, float]]
    worst_risk_regression: Optional[Tuple[str, float]]
    overall_summary: str
    schema_version: int = COMPARISON_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if isinstance(self.schema_version, bool) or self.schema_version != COMPARISON_SCHEMA_VERSION:
            raise ComparisonValidationError(
                f"schema_version must be {COMPARISON_SCHEMA_VERSION}, got {self.schema_version!r}"
            )
        if isinstance(self.comparisons, (str, bytes)):
            raise TypeError("comparisons must be a sequence of ScenarioComparison")
        comps = tuple(self.comparisons)
        for idx, item in enumerate(comps):
            if not isinstance(item, ScenarioComparison):
                raise TypeError(f"comparisons[{idx}] must be a ScenarioComparison")

        total = _require_non_negative_int("total_scenarios", self.total_scenarios)
        if total != len(comps):
            raise ComparisonValidationError(
                f"total_scenarios ({total}) != len(comparisons) ({len(comps)})"
            )
        c_wins = _require_non_negative_int("candidate_wins", self.candidate_wins)
        b_wins = _require_non_negative_int("baseline_wins", self.baseline_wins)
        ties = _require_non_negative_int("ties", self.ties)
        inconc = _require_non_negative_int("inconclusive_count", self.inconclusive_count)
        if c_wins + b_wins + ties + inconc != total:
            raise ComparisonValidationError(
                "candidate_wins + baseline_wins + ties + inconclusive_count must equal total_scenarios"
            )

        expected_outcomes = {o.value for o in SafetyOutcome}
        for field_name in ("baseline_outcome_counts", "candidate_outcome_counts"):
            mapping = getattr(self, field_name)
            if not isinstance(mapping, Mapping):
                raise TypeError(f"{field_name} must be a mapping")
            if set(mapping.keys()) != expected_outcomes:
                raise ComparisonValidationError(
                    f"{field_name} keys must match SafetyOutcome values"
                )
            clean_map = {
                str(k): _require_non_negative_int(f"{field_name}[{k!r}]", v)
                for k, v in mapping.items()
            }
            if sum(clean_map.values()) != total:
                raise ComparisonValidationError(
                    f"sum({field_name}) must equal total_scenarios ({total})"
                )
            object.__setattr__(self, field_name, clean_map)

        o_imp = _require_non_negative_int("oracle_improvements", self.oracle_improvements)
        o_reg = _require_non_negative_int("oracle_regressions", self.oracle_regressions)
        if o_imp + o_reg > total:
            raise ComparisonValidationError(
                f"oracle_improvements ({o_imp}) + oracle_regressions ({o_reg}) cannot exceed total_scenarios ({total})"
            )
        mean_r = require_optional_finite("mean_risk_delta", self.mean_risk_delta)

        def _validate_pair(label: str, pair: Optional[Tuple[str, float]]) -> Optional[Tuple[str, float]]:
            if pair is None:
                return None
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise ComparisonValidationError(f"{label} must be a (scenario_id, delta) pair")
            return (
                require_non_empty_str(f"{label}[0]", pair[0]),
                require_finite_number(f"{label}[1]", pair[1]),
            )

        best_imp = _validate_pair("best_risk_improvement", self.best_risk_improvement)
        worst_reg = _validate_pair("worst_risk_regression", self.worst_risk_regression)
        summary = require_non_empty_str("overall_summary", self.overall_summary)

        object.__setattr__(self, "comparisons", comps)
        object.__setattr__(self, "total_scenarios", total)
        object.__setattr__(self, "candidate_wins", c_wins)
        object.__setattr__(self, "baseline_wins", b_wins)
        object.__setattr__(self, "ties", ties)
        object.__setattr__(self, "inconclusive_count", inconc)
        object.__setattr__(self, "oracle_improvements", o_imp)
        object.__setattr__(self, "oracle_regressions", o_reg)
        object.__setattr__(self, "mean_risk_delta", mean_r)
        object.__setattr__(self, "best_risk_improvement", best_imp)
        object.__setattr__(self, "worst_risk_regression", worst_reg)
        object.__setattr__(self, "overall_summary", summary)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize batch comparison summary to a JSON-ready dictionary."""
        return {
            "schema_version": self.schema_version,
            "total_scenarios": self.total_scenarios,
            "candidate_wins": self.candidate_wins,
            "baseline_wins": self.baseline_wins,
            "ties": self.ties,
            "inconclusive_count": self.inconclusive_count,
            "baseline_outcome_counts": dict(self.baseline_outcome_counts),
            "candidate_outcome_counts": dict(self.candidate_outcome_counts),
            "oracle_improvements": self.oracle_improvements,
            "oracle_regressions": self.oracle_regressions,
            "mean_risk_delta": self.mean_risk_delta,
            "best_risk_improvement": (
                list(self.best_risk_improvement)
                if self.best_risk_improvement is not None
                else None
            ),
            "worst_risk_regression": (
                list(self.worst_risk_regression)
                if self.worst_risk_regression is not None
                else None
            ),
            "overall_summary": self.overall_summary,
            "comparisons": [c.to_dict() for c in self.comparisons],
        }
