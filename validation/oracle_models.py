"""Data models and exceptions for the Phase 8 Safety Oracle."""

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Dict, Mapping, Optional, Tuple

from analysis.risk_config import require_finite_number, require_unit_interval
from analysis.risk_models import RiskAssessment
from utils.data_models import SimulationStatus

_MODEL_TOLERANCE: float = 1e-9
_CANONICAL_FACTOR_KEYS = ("S", "L", "E", "P")


class OracleValidationError(ValueError):
    """Raised when Safety Oracle inputs or decision invariants are invalid."""


class InsufficientAssessmentError(OracleValidationError):
    """Raised when a RiskAssessment is missing, errored, or lacks required data."""


class SafetyOutcome(str, Enum):
    """Canonical single-run Safety Oracle decision outcomes."""

    PASS = "PASS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCK_RELEASE = "BLOCK_RELEASE"

    @property
    def precedence(self) -> int:
        """Numeric severity precedence (``BLOCK_RELEASE > REVIEW_REQUIRED > PASS``)."""
        return _OUTCOME_PRECEDENCE[self]


_OUTCOME_PRECEDENCE: Dict[SafetyOutcome, int] = {
    SafetyOutcome.PASS: 0,
    SafetyOutcome.REVIEW_REQUIRED: 1,
    SafetyOutcome.BLOCK_RELEASE: 2,
}


def _require_non_empty_str(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OracleValidationError(f"{name} must be a non-empty string")
    return value.strip()


def _require_optional_finite(name: str, value: Optional[Any]) -> Optional[float]:
    if value is None:
        return None
    return require_finite_number(name, value)


@dataclass(frozen=True)
class RuleEvaluation:
    """Result of evaluating one deterministic Safety Oracle rule.

    Attributes:
        rule_id: Stable canonical identifier for the rule.
        description: Short human-readable summary of what the rule checks.
        target_outcome: Outcome enforced when the rule triggers (``REVIEW_REQUIRED``
            or ``BLOCK_RELEASE``).
        triggered: Whether the rule condition fired.
        actual_value: Observed numeric value for the rule, if applicable.
        threshold: Configured threshold compared against ``actual_value``, if applicable.
        rationale: Human-readable explanation with observed numbers and units.
    """

    rule_id: str
    description: str
    target_outcome: SafetyOutcome
    triggered: bool
    actual_value: Optional[float]
    threshold: Optional[float]
    rationale: str

    def __post_init__(self) -> None:
        rule_id = _require_non_empty_str("rule_id", self.rule_id)
        description = _require_non_empty_str("description", self.description)
        if not isinstance(self.target_outcome, SafetyOutcome):
            try:
                target_outcome = SafetyOutcome(self.target_outcome)
            except ValueError as exc:
                raise OracleValidationError(
                    f"target_outcome must be a SafetyOutcome, got {self.target_outcome!r}"
                ) from exc
        else:
            target_outcome = self.target_outcome

        if target_outcome == SafetyOutcome.PASS:
            raise OracleValidationError(
                "RuleEvaluation.target_outcome must be REVIEW_REQUIRED or BLOCK_RELEASE"
            )
        if not isinstance(self.triggered, bool):
            raise TypeError(
                f"triggered must be a bool, got {type(self.triggered).__name__}"
            )
        actual = _require_optional_finite("actual_value", self.actual_value)
        thresh = _require_optional_finite("threshold", self.threshold)
        rationale = _require_non_empty_str("rationale", self.rationale)

        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "target_outcome", target_outcome)
        object.__setattr__(self, "actual_value", actual)
        object.__setattr__(self, "threshold", thresh)
        object.__setattr__(self, "rationale", rationale)

    @property
    def effective_outcome(self) -> SafetyOutcome:
        """Outcome contributed by this rule evaluation (``PASS`` when not triggered)."""
        return self.target_outcome if self.triggered else SafetyOutcome.PASS

    def to_dict(self) -> Dict[str, Any]:
        """Serialize rule evaluation to a JSON-ready dictionary."""
        return {
            "rule_id": self.rule_id,
            "description": self.description,
            "target_outcome": self.target_outcome.value,
            "effective_outcome": self.effective_outcome.value,
            "triggered": self.triggered,
            "actual_value": self.actual_value,
            "threshold": self.threshold,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class SafetyDecision:
    """Deterministic, explainable Safety Oracle verdict for one simulation run."""

    scenario_id: str
    controller_name: str
    simulation_status: SimulationStatus
    outcome: SafetyOutcome
    data_sufficient: bool
    risk_score: Optional[float]
    factor_scores: Optional[Mapping[str, float]]
    triggered_rules: Tuple[RuleEvaluation, ...]
    rule_evaluations: Tuple[RuleEvaluation, ...]
    primary_reason: str
    explanation: str
    assumptions: Tuple[str, ...]
    assessment: Optional[RiskAssessment] = None

    def __post_init__(self) -> None:
        scenario_id = _require_non_empty_str("scenario_id", self.scenario_id)
        controller_name = _require_non_empty_str("controller_name", self.controller_name)
        primary_reason = _require_non_empty_str("primary_reason", self.primary_reason)
        explanation = _require_non_empty_str("explanation", self.explanation)

        if not isinstance(self.simulation_status, SimulationStatus):
            try:
                sim_status = SimulationStatus(self.simulation_status)
            except ValueError as exc:
                raise OracleValidationError(
                    f"Invalid simulation_status: {self.simulation_status!r}"
                ) from exc
        else:
            sim_status = self.simulation_status

        if not isinstance(self.outcome, SafetyOutcome):
            try:
                outcome = SafetyOutcome(self.outcome)
            except ValueError as exc:
                raise OracleValidationError(
                    f"Invalid SafetyOutcome: {self.outcome!r}"
                ) from exc
        else:
            outcome = self.outcome

        if not isinstance(self.data_sufficient, bool):
            raise TypeError(
                f"data_sufficient must be a bool, got {type(self.data_sufficient).__name__}"
            )

        rule_evals = tuple(self.rule_evaluations)
        trig_rules = tuple(self.triggered_rules)
        for item in rule_evals:
            if not isinstance(item, RuleEvaluation):
                raise TypeError(
                    f"rule_evaluations entries must be RuleEvaluation, got {type(item).__name__}"
                )
        for item in trig_rules:
            if not isinstance(item, RuleEvaluation):
                raise TypeError(
                    f"triggered_rules entries must be RuleEvaluation, got {type(item).__name__}"
                )

        expected_triggered = tuple(r for r in rule_evals if r.triggered)
        if trig_rules != expected_triggered:
            raise OracleValidationError(
                "triggered_rules must equal the triggered subset of rule_evaluations in order"
            )

        if isinstance(self.assumptions, (str, bytes)):
            raise TypeError(
                f"assumptions must be a sequence of strings, got {type(self.assumptions).__name__}"
            )
        clean_assumptions = tuple(
            _require_non_empty_str(f"assumptions[{idx}]", note)
            for idx, note in enumerate(self.assumptions)
        )

        if self.data_sufficient:
            if not isinstance(self.assessment, RiskAssessment):
                raise OracleValidationError(
                    "assessment must be a RiskAssessment when data_sufficient=True"
                )
            if sim_status == SimulationStatus.ERROR:
                raise InsufficientAssessmentError(
                    "simulation_status=ERROR cannot have data_sufficient=True"
                )
            if self.assessment.scenario_id != scenario_id:
                raise OracleValidationError(
                    f"scenario_id ({scenario_id!r}) does not match assessment.scenario_id "
                    f"({self.assessment.scenario_id!r})"
                )
            if self.assessment.controller_name != controller_name:
                raise OracleValidationError(
                    f"controller_name ({controller_name!r}) does not match "
                    f"assessment.controller_name ({self.assessment.controller_name!r})"
                )
            if self.assessment.simulation_status != sim_status:
                raise OracleValidationError(
                    f"simulation_status ({sim_status.value!r}) does not match "
                    f"assessment.simulation_status ({self.assessment.simulation_status.value!r})"
                )

            if self.risk_score is None:
                raise OracleValidationError(
                    "risk_score cannot be None when data_sufficient=True"
                )
            risk_score = require_finite_number("risk_score", self.risk_score)
            if not 0.0 <= risk_score <= 100.0:
                raise OracleValidationError(
                    f"risk_score must be in [0.0, 100.0], got {risk_score}"
                )
            if not math.isclose(
                risk_score,
                self.assessment.risk_score,
                rel_tol=1e-9,
                abs_tol=_MODEL_TOLERANCE,
            ):
                raise OracleValidationError(
                    f"risk_score ({risk_score:.12g}) does not match "
                    f"assessment.risk_score ({self.assessment.risk_score:.12g})"
                )

            if not isinstance(self.factor_scores, Mapping):
                raise OracleValidationError(
                    "factor_scores must be a mapping when data_sufficient=True"
                )
            if tuple(self.factor_scores.keys()) != _CANONICAL_FACTOR_KEYS and set(
                self.factor_scores.keys()
            ) != set(_CANONICAL_FACTOR_KEYS):
                raise OracleValidationError(
                    f"factor_scores must have keys {_CANONICAL_FACTOR_KEYS}, "
                    f"got {tuple(self.factor_scores.keys())}"
                )
            clean_factors: Optional[Dict[str, float]] = {}
            expected_factors = self.assessment.factor_scores
            for key in _CANONICAL_FACTOR_KEYS:
                val = require_unit_interval(f"factor_scores[{key!r}]", self.factor_scores[key])
                if not math.isclose(
                    val, expected_factors[key], rel_tol=1e-9, abs_tol=_MODEL_TOLERANCE
                ):
                    raise OracleValidationError(
                        f"factor_scores[{key!r}] ({val:.12g}) does not match "
                        f"assessment.factor_scores[{key!r}] ({expected_factors[key]:.12g})"
                    )
                clean_factors[key] = val

            if not trig_rules:
                expected_outcome = SafetyOutcome.PASS
            else:
                expected_outcome = max(
                    (r.target_outcome for r in trig_rules),
                    key=lambda item: item.precedence,
                )
            if outcome != expected_outcome:
                raise OracleValidationError(
                    f"outcome ({outcome.value}) does not match expected outcome "
                    f"({expected_outcome.value}) from triggered_rules"
                )
        else:
            if outcome != SafetyOutcome.BLOCK_RELEASE:
                raise OracleValidationError(
                    "data_sufficient=False must produce SafetyOutcome.BLOCK_RELEASE"
                )
            if self.risk_score is not None:
                raise OracleValidationError(
                    "risk_score must be None when data_sufficient=False"
                )
            if self.factor_scores is not None:
                raise OracleValidationError(
                    "factor_scores must be None when data_sufficient=False"
                )
            if self.assessment is not None:
                raise OracleValidationError(
                    "assessment must be None when data_sufficient=False"
                )
            if not any(
                r.target_outcome == SafetyOutcome.BLOCK_RELEASE for r in trig_rules
            ):
                raise OracleValidationError(
                    "data_sufficient=False requires at least one BLOCK_RELEASE triggered rule"
                )
            risk_score = None
            clean_factors = None

        object.__setattr__(self, "scenario_id", scenario_id)
        object.__setattr__(self, "controller_name", controller_name)
        object.__setattr__(self, "simulation_status", sim_status)
        object.__setattr__(self, "outcome", outcome)
        object.__setattr__(self, "risk_score", risk_score)
        object.__setattr__(self, "factor_scores", clean_factors)
        object.__setattr__(self, "triggered_rules", trig_rules)
        object.__setattr__(self, "rule_evaluations", rule_evals)
        object.__setattr__(self, "primary_reason", primary_reason)
        object.__setattr__(self, "explanation", explanation)
        object.__setattr__(self, "assumptions", clean_assumptions)

    @property
    def passed(self) -> bool:
        """Whether the safety decision is ``PASS``."""
        return self.outcome == SafetyOutcome.PASS

    @property
    def needs_review(self) -> bool:
        """Whether the safety decision is ``REVIEW_REQUIRED``."""
        return self.outcome == SafetyOutcome.REVIEW_REQUIRED

    @property
    def blocked(self) -> bool:
        """Whether the safety decision is ``BLOCK_RELEASE``."""
        return self.outcome == SafetyOutcome.BLOCK_RELEASE

    @property
    def triggered_rule_ids(self) -> Tuple[str, ...]:
        """Tuple of canonical IDs for all rules that fired."""
        return tuple(rule.rule_id for rule in self.triggered_rules)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the safety decision to a JSON-ready dictionary."""
        return {
            "scenario_id": self.scenario_id,
            "controller_name": self.controller_name,
            "simulation_status": self.simulation_status.value,
            "outcome": self.outcome.value,
            "data_sufficient": self.data_sufficient,
            "risk_score": self.risk_score,
            "factor_scores": (
                dict(self.factor_scores) if self.factor_scores is not None else None
            ),
            "triggered_rule_ids": list(self.triggered_rule_ids),
            "triggered_rules": [rule.to_dict() for rule in self.triggered_rules],
            "rule_evaluations": [rule.to_dict() for rule in self.rule_evaluations],
            "primary_reason": self.primary_reason,
            "explanation": self.explanation,
            "assumptions": list(self.assumptions),
            "assessment": (
                self.assessment.to_dict() if self.assessment is not None else None
            ),
        }
