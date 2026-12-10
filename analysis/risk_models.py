"""Data models and exceptions for the Phase 7 Risk Engine."""

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Dict, Mapping, Tuple

from analysis.risk_config import (
    MASTER_FORMULA_STR,
    RISK_SCORE_SCALE,
    WEIGHT_EXPOSURE,
    WEIGHT_LIKELIHOOD,
    WEIGHT_PROPAGATION,
    WEIGHT_SEVERITY,
    require_finite_number,
    require_non_negative_number,
    require_unit_interval,
)
from utils.data_models import SimulationStatus

_MODEL_CONSISTENCY_TOLERANCE: float = 1e-9


class RiskValidationError(ValueError):
    """Raised when Risk Engine inputs are missing, malformed, or inconsistent."""


class InsufficientDataError(RiskValidationError):
    """Raised when telemetry is empty, errored, or lacks valid physical samples."""


class FactorName(str, Enum):
    """Canonical factor identifiers in the TrustDrive risk formula."""

    SEVERITY = "S"
    LIKELIHOOD = "L"
    EXPOSURE = "E"
    PROPAGATION = "P"


@dataclass(frozen=True)
class FactorBreakdown:
    """Normalized score and explainable breakdown for one risk factor (S, L, E, or P).

    Attributes:
        factor: Canonical factor identifier (``S``, ``L``, ``E``, or ``P``).
        name: Human-readable factor name.
        score: Normalized factor score in ``[0.0, 1.0]``.
        weight: Master formula weight for this factor.
        weighted_contribution: Contribution to final ``R`` (``100 * weight * score``).
        components: Normalized sub-component scores in ``[0.0, 1.0]``.
        raw_metrics: Physical/measurable inputs in SI units.
        rationale: Concise human-readable explanation of the score.
    """

    factor: FactorName
    name: str
    score: float
    weight: float
    weighted_contribution: float
    components: Mapping[str, float]
    raw_metrics: Mapping[str, float]
    rationale: str

    def __post_init__(self) -> None:
        if not isinstance(self.factor, FactorName):
            try:
                object.__setattr__(self, "factor", FactorName(self.factor))
            except ValueError as exc:
                raise RiskValidationError(
                    f"factor must be one of {[f.value for f in FactorName]}, got {self.factor!r}"
                ) from exc
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string")
        score = require_unit_interval(f"{self.factor.value}.score", self.score)
        weight = require_unit_interval(f"{self.factor.value}.weight", self.weight)
        contrib = require_non_negative_number(
            f"{self.factor.value}.weighted_contribution", self.weighted_contribution
        )
        expected_contrib = RISK_SCORE_SCALE * weight * score
        if not math.isclose(
            contrib, expected_contrib, rel_tol=1e-9, abs_tol=_MODEL_CONSISTENCY_TOLERANCE
        ):
            raise RiskValidationError(
                f"{self.factor.value}.weighted_contribution ({contrib:.12g}) does not match "
                f"100 * weight * score ({expected_contrib:.12g})"
            )
        if not isinstance(self.components, Mapping):
            raise TypeError("components must be a mapping")
        if not isinstance(self.raw_metrics, Mapping):
            raise TypeError("raw_metrics must be a mapping")
        if not isinstance(self.rationale, str) or not self.rationale.strip():
            raise ValueError("rationale must be a non-empty string")

        clean_components = {
            str(k): require_unit_interval(f"{self.factor.value}.components[{k!r}]", v)
            for k, v in self.components.items()
        }
        clean_metrics = {
            str(k): require_finite_number(f"{self.factor.value}.raw_metrics[{k!r}]", v)
            for k, v in self.raw_metrics.items()
        }

        object.__setattr__(self, "score", score)
        object.__setattr__(self, "weight", weight)
        object.__setattr__(self, "weighted_contribution", contrib)
        object.__setattr__(self, "components", clean_components)
        object.__setattr__(self, "raw_metrics", clean_metrics)
        object.__setattr__(self, "rationale", self.rationale.strip())

    def to_dict(self) -> Dict[str, Any]:
        """Serialize factor breakdown to a JSON-ready dictionary."""
        return {
            "factor": self.factor.value,
            "name": self.name,
            "score": self.score,
            "weight": self.weight,
            "weighted_contribution": self.weighted_contribution,
            "components": dict(self.components),
            "raw_metrics": dict(self.raw_metrics),
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class TelemetrySummary:
    """Validated physical and fault summary extracted from simulation telemetry."""

    sample_count: int
    duration_s: float
    distance_m: float
    mean_speed_mps: float
    lane_width_m: float
    offroad_limit_m: float
    curvature_1pm: float
    max_abs_lateral_error_m: float
    rms_lateral_error_m: float
    max_abs_heading_error_rad: float
    rms_steering_rate_rps: float
    fault_columns_present: bool
    fault_active_fraction: float
    sensor_invalid_fraction: float
    used_scenario_config: bool

    def to_dict(self) -> Dict[str, Any]:
        """Serialize summary metrics to a JSON-ready dictionary."""
        return {
            "sample_count": self.sample_count,
            "duration_s": self.duration_s,
            "distance_m": self.distance_m,
            "mean_speed_mps": self.mean_speed_mps,
            "lane_width_m": self.lane_width_m,
            "offroad_limit_m": self.offroad_limit_m,
            "curvature_1pm": self.curvature_1pm,
            "max_abs_lateral_error_m": self.max_abs_lateral_error_m,
            "rms_lateral_error_m": self.rms_lateral_error_m,
            "max_abs_heading_error_rad": self.max_abs_heading_error_rad,
            "rms_steering_rate_rps": self.rms_steering_rate_rps,
            "fault_columns_present": self.fault_columns_present,
            "fault_active_fraction": self.fault_active_fraction,
            "sensor_invalid_fraction": self.sensor_invalid_fraction,
            "used_scenario_config": self.used_scenario_config,
        }


@dataclass(frozen=True)
class RiskAssessment:
    """Complete deterministic, explainable risk assessment for one simulation run.

    Formula:
        ``R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)`` in ``[0.0, 100.0]``.
    """

    scenario_id: str
    controller_name: str
    simulation_status: SimulationStatus
    risk_score: float
    severity: FactorBreakdown
    likelihood: FactorBreakdown
    exposure: FactorBreakdown
    propagation: FactorBreakdown
    summary: TelemetrySummary
    assumptions: Tuple[str, ...]
    explanation: str
    formula: str = MASTER_FORMULA_STR

    def __post_init__(self) -> None:
        if not isinstance(self.scenario_id, str) or not self.scenario_id.strip():
            raise ValueError("scenario_id must be a non-empty string")
        if not isinstance(self.controller_name, str) or not self.controller_name.strip():
            raise ValueError("controller_name must be a non-empty string")
        if not isinstance(self.simulation_status, SimulationStatus):
            object.__setattr__(
                self, "simulation_status", SimulationStatus(self.simulation_status)
            )
        if not isinstance(self.formula, str) or self.formula != MASTER_FORMULA_STR:
            raise RiskValidationError(
                f"formula must equal {MASTER_FORMULA_STR!r}, got {self.formula!r}"
            )
        score = require_finite_number("risk_score", self.risk_score)
        if not 0.0 <= score <= 100.0:
            raise RiskValidationError(f"risk_score must be in [0.0, 100.0], got {score}")

        expected_factors = (
            ("severity", self.severity, FactorName.SEVERITY, WEIGHT_SEVERITY),
            ("likelihood", self.likelihood, FactorName.LIKELIHOOD, WEIGHT_LIKELIHOOD),
            ("exposure", self.exposure, FactorName.EXPOSURE, WEIGHT_EXPOSURE),
            ("propagation", self.propagation, FactorName.PROPAGATION, WEIGHT_PROPAGATION),
        )
        for field_name, breakdown, expected_factor, expected_weight in expected_factors:
            if not isinstance(breakdown, FactorBreakdown):
                raise TypeError(
                    f"{field_name} must be a FactorBreakdown, got {type(breakdown).__name__}"
                )
            if breakdown.factor != expected_factor:
                raise RiskValidationError(
                    f"{field_name}.factor must be {expected_factor.value!r}, "
                    f"got {breakdown.factor.value!r}"
                )
            if not math.isclose(
                breakdown.weight,
                expected_weight,
                rel_tol=0.0,
                abs_tol=_MODEL_CONSISTENCY_TOLERANCE,
            ):
                raise RiskValidationError(
                    f"{field_name}.weight ({breakdown.weight:.12g}) does not match "
                    f"master weight ({expected_weight:.12g})"
                )

        if not isinstance(self.summary, TelemetrySummary):
            raise TypeError(
                f"summary must be a TelemetrySummary, got {type(self.summary).__name__}"
            )

        expected_risk = RISK_SCORE_SCALE * (
            WEIGHT_SEVERITY * self.severity.score
            + WEIGHT_LIKELIHOOD * self.likelihood.score
            + WEIGHT_EXPOSURE * self.exposure.score
            + WEIGHT_PROPAGATION * self.propagation.score
        )
        if not math.isclose(
            score, expected_risk, rel_tol=1e-9, abs_tol=_MODEL_CONSISTENCY_TOLERANCE
        ):
            raise RiskValidationError(
                f"risk_score ({score:.12g}) does not match "
                f"100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P) ({expected_risk:.12g})"
            )

        object.__setattr__(self, "risk_score", score)

    @property
    def s(self) -> float:
        """Normalized Severity score in [0.0, 1.0]."""
        return self.severity.score

    @property
    def l(self) -> float:
        """Normalized Likelihood score in [0.0, 1.0]."""
        return self.likelihood.score

    @property
    def e(self) -> float:
        """Normalized Exposure score in [0.0, 1.0]."""
        return self.exposure.score

    @property
    def p(self) -> float:
        """Normalized Propagation score in [0.0, 1.0]."""
        return self.propagation.score

    @property
    def factor_scores(self) -> Dict[str, float]:
        """Mapping of ``{'S', 'L', 'E', 'P'}`` to normalized scores."""
        return {
            "S": self.severity.score,
            "L": self.likelihood.score,
            "E": self.exposure.score,
            "P": self.propagation.score,
        }

    @property
    def weighted_contributions(self) -> Dict[str, float]:
        """Mapping of ``{'S', 'L', 'E', 'P'}`` to weighted points summing to R."""
        return {
            "S": self.severity.weighted_contribution,
            "L": self.likelihood.weighted_contribution,
            "E": self.exposure.weighted_contribution,
            "P": self.propagation.weighted_contribution,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the complete risk assessment to a JSON-ready dictionary."""
        return {
            "scenario_id": self.scenario_id,
            "controller_name": self.controller_name,
            "simulation_status": self.simulation_status.value,
            "formula": self.formula,
            "risk_score": self.risk_score,
            "factor_scores": self.factor_scores,
            "weighted_contributions": self.weighted_contributions,
            "factors": {
                "S": self.severity.to_dict(),
                "L": self.likelihood.to_dict(),
                "E": self.exposure.to_dict(),
                "P": self.propagation.to_dict(),
            },
            "summary": self.summary.to_dict(),
            "assumptions": list(self.assumptions),
            "explanation": self.explanation,
        }
