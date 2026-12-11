"""Immutable, JSON-serializable data models for Phase 10 batch release gates.

Depends only on :mod:`release.config`, :mod:`comparison.models`,
:mod:`validation.oracle_models`, and the Python standard library. Never imports
``simulator``, ``controller``, ``faults``, ``scenarios``, Pygame, or Streamlit.
"""

from dataclasses import dataclass
from enum import Enum
import math
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional, Tuple

from comparison.models import ComparisonWinner
from release.config import (
    RELEASE_SCHEMA_VERSION,
    require_bool,
    require_finite_number,
    require_non_empty_str,
    require_non_negative_int,
    require_unit_interval,
)
from validation.oracle_models import SafetyOutcome

_VALID_CATEGORIES = ("absolute_safety", "regression", "coverage")
_VALID_REGRESSION_STATUSES = ("improvement", "regression", "tie", "inconclusive")


class ReleaseValidationError(ValueError):
    """Raised when Phase 10 release gate inputs or model invariants are invalid."""


class ReleaseOutcome(str, Enum):
    """Canonical batch-level and scenario-level release gate verdicts."""

    PASS = "PASS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCK_RELEASE = "BLOCK_RELEASE"

    @property
    def precedence(self) -> int:
        """Numeric severity precedence (``PASS < REVIEW_REQUIRED < BLOCK_RELEASE``)."""
        return _OUTCOME_PRECEDENCE[self]


_OUTCOME_PRECEDENCE: Dict[ReleaseOutcome, int] = {
    ReleaseOutcome.PASS: 0,
    ReleaseOutcome.REVIEW_REQUIRED: 1,
    ReleaseOutcome.BLOCK_RELEASE: 2,
}


def _coerce_release_outcome(name: str, value: Any) -> ReleaseOutcome:
    if isinstance(value, ReleaseOutcome):
        return value
    if isinstance(value, SafetyOutcome):
        return ReleaseOutcome(value.value)
    try:
        return ReleaseOutcome(value)
    except ValueError as exc:
        raise ReleaseValidationError(
            f"{name} must be PASS, REVIEW_REQUIRED, or BLOCK_RELEASE, got {value!r}"
        ) from exc


def _require_optional_finite(name: str, value: Any) -> Optional[float]:
    if value is None:
        return None
    return require_finite_number(name, value)


@dataclass(frozen=True)
class GateRuleResult:
    """Explainable outcome of evaluating one release gate rule."""

    rule_id: str
    category: str
    description: str
    target_outcome: ReleaseOutcome
    triggered: bool
    actual_value: Optional[float]
    threshold: Optional[float]
    rationale: str
    scenario_id: Optional[str] = None

    def __post_init__(self) -> None:
        rule_id = require_non_empty_str("rule_id", self.rule_id)
        category = require_non_empty_str("category", self.category)
        if category not in _VALID_CATEGORIES:
            raise ReleaseValidationError(
                f"category must be one of {_VALID_CATEGORIES}, got {category!r}"
            )
        description = require_non_empty_str("description", self.description)
        target = _coerce_release_outcome("target_outcome", self.target_outcome)
        if target == ReleaseOutcome.PASS:
            raise ReleaseValidationError(
                "GateRuleResult.target_outcome must be REVIEW_REQUIRED or BLOCK_RELEASE"
            )
        triggered = require_bool("triggered", self.triggered)
        actual = _require_optional_finite("actual_value", self.actual_value)
        thresh = _require_optional_finite("threshold", self.threshold)
        rationale = require_non_empty_str("rationale", self.rationale)
        sc_id: Optional[str] = None
        if self.scenario_id is not None:
            sc_id = require_non_empty_str("scenario_id", self.scenario_id)

        object.__setattr__(self, "rule_id", rule_id)
        object.__setattr__(self, "category", category)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "target_outcome", target)
        object.__setattr__(self, "triggered", triggered)
        object.__setattr__(self, "actual_value", actual)
        object.__setattr__(self, "threshold", thresh)
        object.__setattr__(self, "rationale", rationale)
        object.__setattr__(self, "scenario_id", sc_id)

    @property
    def effective_outcome(self) -> ReleaseOutcome:
        """Outcome contributed by this gate (``PASS`` when not triggered)."""
        return self.target_outcome if self.triggered else ReleaseOutcome.PASS

    def to_dict(self) -> Dict[str, Any]:
        """Serialize gate rule result to a JSON-ready dictionary."""
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "scenario_id": self.scenario_id,
            "description": self.description,
            "target_outcome": self.target_outcome.value,
            "effective_outcome": self.effective_outcome.value,
            "triggered": self.triggered,
            "actual_value": self.actual_value,
            "threshold": self.threshold,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class RegressionFinding:
    """Structured per-metric Candidate-vs-Baseline classification in one scenario."""

    scenario_id: str
    domain: str
    metric_name: str
    unit: str
    status: str
    baseline_value: Optional[float]
    candidate_value: Optional[float]
    delta: Optional[float]
    gate_outcome: ReleaseOutcome
    summary: str

    def __post_init__(self) -> None:
        sc_id = require_non_empty_str("scenario_id", self.scenario_id)
        domain = require_non_empty_str("domain", self.domain)
        metric = require_non_empty_str("metric_name", self.metric_name)
        if not isinstance(self.unit, str):
            raise TypeError(f"unit must be a str, got {type(self.unit).__name__}")
        status = require_non_empty_str("status", self.status)
        if status not in _VALID_REGRESSION_STATUSES:
            raise ReleaseValidationError(
                f"status must be one of {_VALID_REGRESSION_STATUSES}, got {status!r}"
            )
        b_val = _require_optional_finite("baseline_value", self.baseline_value)
        c_val = _require_optional_finite("candidate_value", self.candidate_value)
        delta = _require_optional_finite("delta", self.delta)
        outcome = _coerce_release_outcome("gate_outcome", self.gate_outcome)
        if status != "regression" and status != "inconclusive" and outcome != ReleaseOutcome.PASS:
            raise ReleaseValidationError(
                f"Non-regression status {status!r} cannot carry gate_outcome={outcome.value}"
            )
        summary = require_non_empty_str("summary", self.summary)

        object.__setattr__(self, "scenario_id", sc_id)
        object.__setattr__(self, "domain", domain)
        object.__setattr__(self, "metric_name", metric)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "baseline_value", b_val)
        object.__setattr__(self, "candidate_value", c_val)
        object.__setattr__(self, "delta", delta)
        object.__setattr__(self, "gate_outcome", outcome)
        object.__setattr__(self, "summary", summary)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize regression finding to a JSON-ready dictionary."""
        return {
            "scenario_id": self.scenario_id,
            "domain": self.domain,
            "metric_name": self.metric_name,
            "unit": self.unit,
            "status": self.status,
            "baseline_value": self.baseline_value,
            "candidate_value": self.candidate_value,
            "delta": self.delta,
            "gate_outcome": self.gate_outcome.value,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class CoverageSummary:
    """Scenario coverage and evidence-sufficiency accounting for a release batch."""

    expected_scenario_count: int
    total_submitted_comparisons: int
    unique_scenario_count: int
    valid_comparison_count: int
    valid_candidate_count: int
    invalid_comparison_count: int
    coverage_ratio: float
    candidate_coverage_ratio: float
    missing_mandatory_scenario_ids: Tuple[str, ...]
    missing_optional_scenario_ids: Tuple[str, ...]
    duplicate_scenario_ids: Tuple[str, ...]
    invalid_scenario_ids: Tuple[str, ...]

    def __post_init__(self) -> None:
        exp = require_non_negative_int("expected_scenario_count", self.expected_scenario_count)
        sub = require_non_negative_int(
            "total_submitted_comparisons", self.total_submitted_comparisons
        )
        uniq = require_non_negative_int("unique_scenario_count", self.unique_scenario_count)
        valid_comp = require_non_negative_int(
            "valid_comparison_count", self.valid_comparison_count
        )
        valid_cand = require_non_negative_int(
            "valid_candidate_count", self.valid_candidate_count
        )
        inval = require_non_negative_int(
            "invalid_comparison_count", self.invalid_comparison_count
        )
        if valid_comp > valid_cand:
            raise ReleaseValidationError(
                f"valid_comparison_count ({valid_comp}) cannot exceed valid_candidate_count ({valid_cand})"
            )
        if valid_comp + inval > sub:
            raise ReleaseValidationError(
                f"valid_comparison_count ({valid_comp}) + invalid_comparison_count ({inval}) "
                f"cannot exceed total_submitted_comparisons ({sub})"
            )
        cov = require_unit_interval("coverage_ratio", self.coverage_ratio)
        cand_cov = require_unit_interval(
            "candidate_coverage_ratio", self.candidate_coverage_ratio
        )

        cleaned_tuples = {}
        for field_name in (
            "missing_mandatory_scenario_ids",
            "missing_optional_scenario_ids",
            "duplicate_scenario_ids",
            "invalid_scenario_ids",
        ):
            raw = getattr(self, field_name)
            if isinstance(raw, (str, bytes)):
                raise TypeError(f"{field_name} must be a sequence of strings")
            cleaned_tuples[field_name] = tuple(
                require_non_empty_str(f"{field_name}[{idx}]", item)
                for idx, item in enumerate(raw)
            )

        object.__setattr__(self, "expected_scenario_count", exp)
        object.__setattr__(self, "total_submitted_comparisons", sub)
        object.__setattr__(self, "unique_scenario_count", uniq)
        object.__setattr__(self, "valid_comparison_count", valid_comp)
        object.__setattr__(self, "valid_candidate_count", valid_cand)
        object.__setattr__(self, "invalid_comparison_count", inval)
        object.__setattr__(self, "coverage_ratio", cov)
        object.__setattr__(self, "candidate_coverage_ratio", cand_cov)
        for field_name, val in cleaned_tuples.items():
            object.__setattr__(self, field_name, val)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize coverage summary to a JSON-ready dictionary."""
        return {
            "expected_scenario_count": self.expected_scenario_count,
            "total_submitted_comparisons": self.total_submitted_comparisons,
            "unique_scenario_count": self.unique_scenario_count,
            "valid_comparison_count": self.valid_comparison_count,
            "valid_candidate_count": self.valid_candidate_count,
            "invalid_comparison_count": self.invalid_comparison_count,
            "coverage_ratio": self.coverage_ratio,
            "candidate_coverage_ratio": self.candidate_coverage_ratio,
            "missing_mandatory_scenario_ids": list(self.missing_mandatory_scenario_ids),
            "missing_optional_scenario_ids": list(self.missing_optional_scenario_ids),
            "duplicate_scenario_ids": list(self.duplicate_scenario_ids),
            "invalid_scenario_ids": list(self.invalid_scenario_ids),
        }


@dataclass(frozen=True)
class ScenarioGateReport:
    """Preserved per-scenario absolute safety, regression, and gate verdict."""

    scenario_id: str
    mandatory: bool
    condition_fingerprint: str
    comparison_winner: ComparisonWinner
    baseline_oracle_outcome: SafetyOutcome
    candidate_oracle_outcome: SafetyOutcome
    both_blocked: bool
    candidate_data_sufficient: bool
    baseline_data_sufficient: bool
    candidate_risk_score: Optional[float]
    baseline_risk_score: Optional[float]
    risk_score_delta: Optional[float]
    scenario_outcome: ReleaseOutcome
    rule_results: Tuple[GateRuleResult, ...]
    regression_findings: Tuple[RegressionFinding, ...]
    explanation: str

    def __post_init__(self) -> None:
        sc_id = require_non_empty_str("scenario_id", self.scenario_id)
        mandatory = require_bool("mandatory", self.mandatory)
        fp = require_non_empty_str("condition_fingerprint", self.condition_fingerprint)
        winner = (
            self.comparison_winner
            if isinstance(self.comparison_winner, ComparisonWinner)
            else ComparisonWinner(self.comparison_winner)
        )
        b_out = (
            self.baseline_oracle_outcome
            if isinstance(self.baseline_oracle_outcome, SafetyOutcome)
            else SafetyOutcome(self.baseline_oracle_outcome)
        )
        c_out = (
            self.candidate_oracle_outcome
            if isinstance(self.candidate_oracle_outcome, SafetyOutcome)
            else SafetyOutcome(self.candidate_oracle_outcome)
        )
        both_blk = require_bool("both_blocked", self.both_blocked)
        if both_blk != (b_out == SafetyOutcome.BLOCK_RELEASE and c_out == SafetyOutcome.BLOCK_RELEASE):
            raise ReleaseValidationError("both_blocked does not match baseline/candidate oracle outcomes")
        c_suff = require_bool("candidate_data_sufficient", self.candidate_data_sufficient)
        b_suff = require_bool("baseline_data_sufficient", self.baseline_data_sufficient)
        c_risk = _require_optional_finite("candidate_risk_score", self.candidate_risk_score)
        b_risk = _require_optional_finite("baseline_risk_score", self.baseline_risk_score)
        r_delta = _require_optional_finite("risk_score_delta", self.risk_score_delta)
        if c_risk is not None and not 0.0 <= c_risk <= 100.0:
            raise ReleaseValidationError(f"candidate_risk_score must be in [0, 100], got {c_risk}")
        if b_risk is not None and not 0.0 <= b_risk <= 100.0:
            raise ReleaseValidationError(f"baseline_risk_score must be in [0, 100], got {b_risk}")
        if b_risk is not None and c_risk is not None:
            expected_delta = 0.0 if (c_risk - b_risk) == 0.0 else (c_risk - b_risk)
            if r_delta is None or not math.isclose(r_delta, expected_delta, rel_tol=1e-9, abs_tol=1e-9):
                raise ReleaseValidationError("risk_score_delta does not match candidate - baseline")
        elif r_delta is not None:
            raise ReleaseValidationError("risk_score_delta must be None when either risk is None")

        outcome = _coerce_release_outcome("scenario_outcome", self.scenario_outcome)
        if isinstance(self.rule_results, (str, bytes)):
            raise TypeError("rule_results must be a sequence of GateRuleResult")
        rules = tuple(self.rule_results)
        for idx, r in enumerate(rules):
            if not isinstance(r, GateRuleResult):
                raise TypeError(f"rule_results[{idx}] must be a GateRuleResult")

        expected_outcome = max(
            (r.effective_outcome for r in rules),
            key=lambda item: item.precedence,
            default=ReleaseOutcome.PASS,
        )
        if outcome != expected_outcome:
            raise ReleaseValidationError(
                f"scenario_outcome ({outcome.value}) != max rule outcome ({expected_outcome.value})"
            )

        if isinstance(self.regression_findings, (str, bytes)):
            raise TypeError("regression_findings must be a sequence of RegressionFinding")
        findings = tuple(self.regression_findings)
        for idx, item in enumerate(findings):
            if not isinstance(item, RegressionFinding):
                raise TypeError(f"regression_findings[{idx}] must be a RegressionFinding")

        explanation = require_non_empty_str("explanation", self.explanation)

        object.__setattr__(self, "scenario_id", sc_id)
        object.__setattr__(self, "mandatory", mandatory)
        object.__setattr__(self, "condition_fingerprint", fp)
        object.__setattr__(self, "comparison_winner", winner)
        object.__setattr__(self, "baseline_oracle_outcome", b_out)
        object.__setattr__(self, "candidate_oracle_outcome", c_out)
        object.__setattr__(self, "both_blocked", both_blk)
        object.__setattr__(self, "candidate_data_sufficient", c_suff)
        object.__setattr__(self, "baseline_data_sufficient", b_suff)
        object.__setattr__(self, "candidate_risk_score", c_risk)
        object.__setattr__(self, "baseline_risk_score", b_risk)
        object.__setattr__(self, "risk_score_delta", r_delta)
        object.__setattr__(self, "scenario_outcome", outcome)
        object.__setattr__(self, "rule_results", rules)
        object.__setattr__(self, "regression_findings", findings)
        object.__setattr__(self, "explanation", explanation)

    @property
    def triggered_rule_ids(self) -> Tuple[str, ...]:
        """IDs of triggered rules for this scenario."""
        return tuple(r.rule_id for r in self.rule_results if r.triggered)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize scenario gate report to a JSON-ready dictionary."""
        return {
            "scenario_id": self.scenario_id,
            "mandatory": self.mandatory,
            "condition_fingerprint": self.condition_fingerprint,
            "comparison_winner": self.comparison_winner.value,
            "baseline_oracle_outcome": self.baseline_oracle_outcome.value,
            "candidate_oracle_outcome": self.candidate_oracle_outcome.value,
            "both_blocked": self.both_blocked,
            "candidate_data_sufficient": self.candidate_data_sufficient,
            "baseline_data_sufficient": self.baseline_data_sufficient,
            "candidate_risk_score": self.candidate_risk_score,
            "baseline_risk_score": self.baseline_risk_score,
            "risk_score_delta": self.risk_score_delta,
            "scenario_outcome": self.scenario_outcome.value,
            "triggered_rule_ids": list(self.triggered_rule_ids),
            "rule_results": [r.to_dict() for r in self.rule_results],
            "regression_findings": [f.to_dict() for f in self.regression_findings],
            "explanation": self.explanation,
        }


@dataclass(frozen=True)
class ReleaseDecision:
    """Deterministic, explainable Phase 10 batch release gate decision."""

    outcome: ReleaseOutcome
    coverage: CoverageSummary
    scenario_reports: Tuple[ScenarioGateReport, ...]
    batch_rule_results: Tuple[GateRuleResult, ...]
    triggered_rules: Tuple[GateRuleResult, ...]
    outcome_counts: Mapping[str, int]
    blocking_scenario_ids: Tuple[str, ...]
    review_scenario_ids: Tuple[str, ...]
    primary_reason: str
    explanation: str
    assumptions: Tuple[str, ...]
    schema_version: int = RELEASE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if isinstance(self.schema_version, bool) or self.schema_version != RELEASE_SCHEMA_VERSION:
            raise ReleaseValidationError(
                f"schema_version must be {RELEASE_SCHEMA_VERSION}, got {self.schema_version!r}"
            )
        outcome = _coerce_release_outcome("outcome", self.outcome)
        if not isinstance(self.coverage, CoverageSummary):
            raise TypeError(f"coverage must be a CoverageSummary, got {type(self.coverage).__name__}")

        if isinstance(self.scenario_reports, (str, bytes)):
            raise TypeError("scenario_reports must be a sequence of ScenarioGateReport")
        reports = tuple(self.scenario_reports)
        for idx, rep in enumerate(reports):
            if not isinstance(rep, ScenarioGateReport):
                raise TypeError(f"scenario_reports[{idx}] must be a ScenarioGateReport")

        if isinstance(self.batch_rule_results, (str, bytes)):
            raise TypeError("batch_rule_results must be a sequence of GateRuleResult")
        batch_rules = tuple(self.batch_rule_results)
        for idx, r in enumerate(batch_rules):
            if not isinstance(r, GateRuleResult):
                raise TypeError(f"batch_rule_results[{idx}] must be a GateRuleResult")

        if isinstance(self.triggered_rules, (str, bytes)):
            raise TypeError("triggered_rules must be a sequence of GateRuleResult")
        trig = tuple(self.triggered_rules)
        for idx, r in enumerate(trig):
            if not isinstance(r, GateRuleResult):
                raise TypeError(f"triggered_rules[{idx}] must be a GateRuleResult")

        all_triggered = tuple(
            r for r in batch_rules if r.triggered
        ) + tuple(
            r for rep in reports for r in rep.rule_results if r.triggered
        )
        if trig != all_triggered:
            raise ReleaseValidationError(
                "triggered_rules must equal all triggered batch and scenario rules in order"
            )

        expected_outcomes = {o.value for o in ReleaseOutcome}
        if not isinstance(self.outcome_counts, Mapping) or set(self.outcome_counts.keys()) != expected_outcomes:
            raise ReleaseValidationError(
                f"outcome_counts must have keys {sorted(expected_outcomes)}"
            )
        clean_counts = {
            str(k): require_non_negative_int(f"outcome_counts[{k!r}]", v)
            for k, v in self.outcome_counts.items()
        }
        if sum(clean_counts.values()) != len(reports):
            raise ReleaseValidationError(
                f"sum(outcome_counts) ({sum(clean_counts.values())}) != len(scenario_reports) ({len(reports)})"
            )

        # Verify strict precedence across batch rules and mandatory scenario outcomes.
        # Optional scenario BLOCK_RELEASE cannot become PASS (escalates at least to REVIEW_REQUIRED).
        expected_overall = max(
            (r.effective_outcome for r in batch_rules),
            key=lambda item: item.precedence,
            default=ReleaseOutcome.PASS,
        )
        for rep in reports:
            contributed = rep.scenario_outcome
            if not rep.mandatory and contributed == ReleaseOutcome.BLOCK_RELEASE:
                contributed = ReleaseOutcome.REVIEW_REQUIRED
            if contributed.precedence > expected_overall.precedence:
                expected_overall = contributed

        if outcome != expected_overall:
            raise ReleaseValidationError(
                f"outcome ({outcome.value}) does not match expected precedence outcome ({expected_overall.value})"
            )

        if isinstance(self.blocking_scenario_ids, (str, bytes)):
            raise TypeError("blocking_scenario_ids must be a sequence of strings")
        blk_ids = tuple(
            require_non_empty_str(f"blocking_scenario_ids[{i}]", s)
            for i, s in enumerate(self.blocking_scenario_ids)
        )
        if isinstance(self.review_scenario_ids, (str, bytes)):
            raise TypeError("review_scenario_ids must be a sequence of strings")
        rev_ids = tuple(
            require_non_empty_str(f"review_scenario_ids[{i}]", s)
            for i, s in enumerate(self.review_scenario_ids)
        )

        primary_reason = require_non_empty_str("primary_reason", self.primary_reason)
        explanation = require_non_empty_str("explanation", self.explanation)
        if isinstance(self.assumptions, (str, bytes)):
            raise TypeError("assumptions must be a sequence of strings")
        assumptions = tuple(
            require_non_empty_str(f"assumptions[{i}]", s)
            for i, s in enumerate(self.assumptions)
        )

        object.__setattr__(self, "outcome", outcome)
        object.__setattr__(self, "scenario_reports", reports)
        object.__setattr__(self, "batch_rule_results", batch_rules)
        object.__setattr__(self, "triggered_rules", trig)
        object.__setattr__(self, "outcome_counts", MappingProxyType(clean_counts))
        object.__setattr__(self, "blocking_scenario_ids", blk_ids)
        object.__setattr__(self, "review_scenario_ids", rev_ids)
        object.__setattr__(self, "primary_reason", primary_reason)
        object.__setattr__(self, "explanation", explanation)
        object.__setattr__(self, "assumptions", assumptions)

    @property
    def passed(self) -> bool:
        """True only if ``outcome == ReleaseOutcome.PASS``."""
        return self.outcome == ReleaseOutcome.PASS

    @property
    def needs_review(self) -> bool:
        """True if ``outcome == ReleaseOutcome.REVIEW_REQUIRED``."""
        return self.outcome == ReleaseOutcome.REVIEW_REQUIRED

    @property
    def blocked(self) -> bool:
        """True if ``outcome == ReleaseOutcome.BLOCK_RELEASE``."""
        return self.outcome == ReleaseOutcome.BLOCK_RELEASE

    @property
    def triggered_rule_ids(self) -> Tuple[str, ...]:
        """Ordered canonical rule IDs for all triggered batch and scenario rules."""
        return tuple(r.rule_id for r in self.triggered_rules)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize complete release decision and scenario evidence to JSON dict."""
        return {
            "schema_version": self.schema_version,
            "outcome": self.outcome.value,
            "primary_reason": self.primary_reason,
            "explanation": self.explanation,
            "outcome_counts": dict(self.outcome_counts),
            "blocking_scenario_ids": list(self.blocking_scenario_ids),
            "review_scenario_ids": list(self.review_scenario_ids),
            "triggered_rule_ids": list(self.triggered_rule_ids),
            "coverage": self.coverage.to_dict(),
            "batch_rule_results": [r.to_dict() for r in self.batch_rule_results],
            "triggered_rules": [r.to_dict() for r in self.triggered_rules],
            "scenario_reports": [rep.to_dict() for rep in self.scenario_reports],
            "assumptions": list(self.assumptions),
        }
