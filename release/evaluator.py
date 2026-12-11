"""Deterministic, explainable Phase 10 batch release gate evaluator.

Consumes Phase 9 :class:`~comparison.models.ScenarioComparison` /
:class:`~comparison.models.BatchComparisonSummary` results, verifies absolute
candidate safety independently via Phase 8 :class:`~validation.safety_oracle.SafetyOracle`,
evaluates Baseline-relative regressions across all safety/tracking/control/fault
domains, checks batch scenario coverage and evidence sufficiency, and produces
an immutable :class:`~release.models.ReleaseDecision`.
"""

from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from comparison.models import (
    BatchComparisonSummary,
    ComparisonWinner,
    ControllerRunEvaluation,
    MetricDelta,
    ScenarioComparison,
)
from release.config import (
    DEFAULT_RELEASE_CONFIG,
    ReleaseGateConfig,
    require_non_empty_str,
)
from release.models import (
    CoverageSummary,
    GateRuleResult,
    RegressionFinding,
    ReleaseDecision,
    ReleaseOutcome,
    ReleaseValidationError,
    ScenarioGateReport,
)
from utils.data_models import SimulationStatus
from validation.oracle_config import DEFAULT_ORACLE_CONFIG, SafetyOracleConfig
from validation.oracle_models import SafetyOutcome
from validation.safety_oracle import SafetyOracle


def _normalize_comparisons(
    comparisons: Union[BatchComparisonSummary, Iterable[ScenarioComparison]],
) -> Tuple[ScenarioComparison, ...]:
    if isinstance(comparisons, BatchComparisonSummary):
        items = comparisons.comparisons
    elif isinstance(comparisons, (str, bytes, dict)):
        raise TypeError(
            "comparisons must be a BatchComparisonSummary or iterable of ScenarioComparison"
        )
    else:
        try:
            items = tuple(comparisons)
        except TypeError as exc:
            raise TypeError(
                "comparisons must be a BatchComparisonSummary or iterable of ScenarioComparison"
            ) from exc

    for idx, item in enumerate(items):
        if not isinstance(item, ScenarioComparison):
            raise TypeError(
                f"comparisons[{idx}] must be a ScenarioComparison, got {type(item).__name__}"
            )
    return items


def _normalize_id_sequence(
    name: str, values: Optional[Iterable[str]], *, allow_none: bool, allow_empty: bool
) -> Optional[Tuple[str, ...]]:
    if values is None:
        if allow_none:
            return None
        raise TypeError(f"{name} must be an iterable of strings, got None")
    if isinstance(values, (str, bytes, dict)):
        raise TypeError(f"{name} must be an iterable of strings, got {type(values).__name__}")
    cleaned = tuple(require_non_empty_str(f"{name}[{i}]", v) for i, v in enumerate(values))
    if not allow_empty and len(cleaned) == 0:
        raise ReleaseValidationError(f"{name} cannot be empty; pass None instead")
    seen = set()
    for item in cleaned:
        if item in seen:
            raise ReleaseValidationError(f"Duplicate scenario_id in {name}: {item!r}")
        seen.add(item)
    return cleaned


def _directional_regression_amount(
    metric_key: str,
    delta_val: float,
    direction_mode: str,
) -> float:
    """Return signed regression magnitude (> 0 means Candidate performed worse)."""
    if direction_mode == "higher_worse":
        return 0.0 if delta_val == 0.0 else float(delta_val)
    if direction_mode == "lower_worse":
        val = -delta_val
        return 0.0 if val == 0.0 else float(val)
    raise ValueError(f"Unsupported direction_mode: {direction_mode!r}")


def _worst_outcome(outcomes: Iterable[ReleaseOutcome]) -> ReleaseOutcome:
    return max(outcomes, key=lambda o: o.precedence, default=ReleaseOutcome.PASS)


class ReleaseGateEvaluator:
    """Deterministic batch-level release gate evaluator (Phase 10)."""

    def __init__(
        self,
        config: ReleaseGateConfig = DEFAULT_RELEASE_CONFIG,
        *,
        oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    ) -> None:
        if not isinstance(config, ReleaseGateConfig):
            raise TypeError(f"config must be a ReleaseGateConfig, got {type(config).__name__}")
        if not isinstance(oracle_config, SafetyOracleConfig):
            raise TypeError(
                f"oracle_config must be a SafetyOracleConfig, got {type(oracle_config).__name__}"
            )
        self._config = config
        self._oracle_config = oracle_config
        self._oracle = SafetyOracle(config=oracle_config)

    @property
    def config(self) -> ReleaseGateConfig:
        return self._config

    @property
    def oracle_config(self) -> SafetyOracleConfig:
        return self._oracle_config

    def evaluate(
        self,
        comparisons: Union[BatchComparisonSummary, Iterable[ScenarioComparison]],
        *,
        expected_scenario_ids: Optional[Iterable[str]] = None,
        optional_scenario_ids: Iterable[str] = (),
    ) -> ReleaseDecision:
        """Evaluate batch-level absolute safety, regressions, and scenario coverage."""
        items = _normalize_comparisons(comparisons)
        expected_tuple = _normalize_id_sequence(
            "expected_scenario_ids",
            expected_scenario_ids,
            allow_none=True,
            allow_empty=False,
        )
        optional_tuple = _normalize_id_sequence(
            "optional_scenario_ids",
            optional_scenario_ids,
            allow_none=False,
            allow_empty=True,
        )
        assert optional_tuple is not None
        optional_set = frozenset(optional_tuple)

        # Evaluate each submitted scenario comparison in input order (preserving duplicates/failures).
        reports = tuple(
            self._evaluate_scenario(comp, mandatory=(comp.scenario_id not in optional_set))
            for comp in items
        )

        # Coverage accounting using unique scenario IDs so duplicate scenarios never inflate coverage.
        id_counts = Counter(comp.scenario_id for comp in items)
        duplicate_ids = tuple(
            sc_id for sc_id in dict.fromkeys(comp.scenario_id for comp in items)
            if id_counts[sc_id] > 1
        )
        seen_unique_ids = tuple(dict.fromkeys(comp.scenario_id for comp in items))
        seen_set = set(seen_unique_ids)

        if expected_tuple is not None:
            expected_count = len(expected_tuple)
            missing_mandatory = tuple(
                sc_id for sc_id in expected_tuple
                if sc_id not in seen_set and sc_id not in optional_set
            )
            missing_optional = tuple(
                sc_id for sc_id in expected_tuple
                if sc_id not in seen_set and sc_id in optional_set
            )
        else:
            expected_count = len(seen_unique_ids)
            missing_mandatory = ()
            missing_optional = ()

        # A scenario ID counts as valid only if all submitted comparisons for it are sufficient.
        by_id: Dict[str, List[ScenarioComparison]] = {}
        for comp in items:
            by_id.setdefault(comp.scenario_id, []).append(comp)

        valid_comp_count = 0
        valid_cand_count = 0
        invalid_comp_ids: List[str] = []
        for sc_id, group in by_id.items():
            all_cand_ok = all(c.candidate.metrics.data_sufficient for c in group)
            all_both_ok = all(
                c.candidate.metrics.data_sufficient and c.baseline.metrics.data_sufficient
                for c in group
            )
            if all_cand_ok:
                valid_cand_count += 1
            if all_both_ok:
                valid_comp_count += 1
            else:
                invalid_comp_ids.append(sc_id)

        invalid_submitted_count = sum(
            1
            for c in items
            if not (c.candidate.metrics.data_sufficient and c.baseline.metrics.data_sufficient)
        )
        denom = max(expected_count, len(seen_unique_ids))
        coverage_ratio = (valid_comp_count / denom) if denom > 0 else 0.0
        candidate_coverage_ratio = (valid_cand_count / denom) if denom > 0 else 0.0

        coverage = CoverageSummary(
            expected_scenario_count=expected_count,
            total_submitted_comparisons=len(items),
            unique_scenario_count=len(seen_unique_ids),
            valid_comparison_count=valid_comp_count,
            valid_candidate_count=valid_cand_count,
            invalid_comparison_count=invalid_submitted_count,
            coverage_ratio=coverage_ratio,
            candidate_coverage_ratio=candidate_coverage_ratio,
            missing_mandatory_scenario_ids=missing_mandatory,
            missing_optional_scenario_ids=missing_optional,
            duplicate_scenario_ids=duplicate_ids,
            invalid_scenario_ids=tuple(invalid_comp_ids),
        )

        batch_rules = self._evaluate_coverage_gates(coverage, items)
        all_triggered = tuple(r for r in batch_rules if r.triggered) + tuple(
            r for rep in reports for r in rep.rule_results if r.triggered
        )

        outcome_counts = {o.value: 0 for o in ReleaseOutcome}
        blocking_ids: List[str] = []
        review_ids: List[str] = []
        for rep in reports:
            outcome_counts[rep.scenario_outcome.value] += 1
            if rep.scenario_outcome == ReleaseOutcome.BLOCK_RELEASE:
                blocking_ids.append(rep.scenario_id)
            elif rep.scenario_outcome == ReleaseOutcome.REVIEW_REQUIRED:
                review_ids.append(rep.scenario_id)

        overall_outcome = _worst_outcome(r.effective_outcome for r in batch_rules)
        for rep in reports:
            contributed = rep.scenario_outcome
            if not rep.mandatory and contributed == ReleaseOutcome.BLOCK_RELEASE:
                contributed = ReleaseOutcome.REVIEW_REQUIRED
            if contributed.precedence > overall_outcome.precedence:
                overall_outcome = contributed

        primary_reason, explanation = self._build_batch_explanation(
            outcome=overall_outcome,
            coverage=coverage,
            reports=reports,
            all_triggered=all_triggered,
            blocking_ids=tuple(blocking_ids),
            review_ids=tuple(review_ids),
        )
        assumptions = self._config.prototype_assumptions() + self._oracle_config.prototype_assumptions()

        return ReleaseDecision(
            outcome=overall_outcome,
            coverage=coverage,
            scenario_reports=reports,
            batch_rule_results=batch_rules,
            triggered_rules=all_triggered,
            outcome_counts=outcome_counts,
            blocking_scenario_ids=tuple(blocking_ids),
            review_scenario_ids=tuple(review_ids),
            primary_reason=primary_reason,
            explanation=explanation,
            assumptions=assumptions,
        )

    def _evaluate_coverage_gates(
        self,
        coverage: CoverageSummary,
        items: Tuple[ScenarioComparison, ...],
    ) -> Tuple[GateRuleResult, ...]:
        cfg = self._config
        rules: List[GateRuleResult] = []

        # 1. Empty batch
        empty = len(items) == 0
        rules.append(
            GateRuleResult(
                rule_id="COV_EMPTY_BATCH",
                category="coverage",
                description="Batch must contain at least one scenario comparison",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=empty,
                actual_value=float(len(items)),
                threshold=1.0,
                rationale=(
                    "No ScenarioComparison results were supplied; insufficient evidence blocks release."
                    if empty
                    else f"Batch contains {len(items)} scenario comparison(s)."
                ),
            )
        )

        # 2. Duplicate scenario IDs
        has_dup = len(coverage.duplicate_scenario_ids) > 0
        rules.append(
            GateRuleResult(
                rule_id="COV_DUPLICATE_SCENARIO",
                category="coverage",
                description="Scenario IDs in a release batch must be unique",
                target_outcome=(
                    ReleaseOutcome.BLOCK_RELEASE
                    if cfg.block_on_duplicate_scenarios
                    else ReleaseOutcome.REVIEW_REQUIRED
                ),
                triggered=has_dup,
                actual_value=float(len(coverage.duplicate_scenario_ids)),
                threshold=0.0,
                rationale=(
                    f"Duplicate scenario_id(s) detected: {list(coverage.duplicate_scenario_ids)}."
                    if has_dup
                    else "All scenario_id entries in batch are unique."
                ),
            )
        )

        # 3. Missing mandatory / optional expected scenarios
        miss_mand = len(coverage.missing_mandatory_scenario_ids) > 0
        rules.append(
            GateRuleResult(
                rule_id="COV_MISSING_MANDATORY_SCENARIO",
                category="coverage",
                description="All expected mandatory scenarios must have comparison results",
                target_outcome=(
                    ReleaseOutcome.BLOCK_RELEASE
                    if cfg.block_on_missing_mandatory_scenarios
                    else ReleaseOutcome.REVIEW_REQUIRED
                ),
                triggered=miss_mand,
                actual_value=float(len(coverage.missing_mandatory_scenario_ids)),
                threshold=0.0,
                rationale=(
                    f"Missing mandatory scenario result(s): {list(coverage.missing_mandatory_scenario_ids)}."
                    if miss_mand
                    else "No missing mandatory scenarios."
                ),
            )
        )

        miss_opt = len(coverage.missing_optional_scenario_ids) > 0
        rules.append(
            GateRuleResult(
                rule_id="COV_MISSING_OPTIONAL_SCENARIO",
                category="coverage",
                description="Missing optional scenario results require review",
                target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                triggered=miss_opt,
                actual_value=float(len(coverage.missing_optional_scenario_ids)),
                threshold=0.0,
                rationale=(
                    f"Missing optional scenario result(s): {list(coverage.missing_optional_scenario_ids)}."
                    if miss_opt
                    else "No missing optional scenarios."
                ),
            )
        )

        # 4. Minimum valid scenario count
        below_min_count = coverage.valid_candidate_count < cfg.min_valid_scenarios
        rules.append(
            GateRuleResult(
                rule_id="COV_MIN_VALID_SCENARIOS",
                category="coverage",
                description="Batch must meet minimum valid candidate scenario count",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=below_min_count,
                actual_value=float(coverage.valid_candidate_count),
                threshold=float(cfg.min_valid_scenarios),
                rationale=(
                    f"Valid candidate scenario count={coverage.valid_candidate_count} is below "
                    f"minimum required {cfg.min_valid_scenarios}."
                    if below_min_count
                    else f"Valid candidate scenario count={coverage.valid_candidate_count} >= {cfg.min_valid_scenarios}."
                ),
            )
        )

        # 5. Coverage ratio block vs review bands (using candidate_coverage_ratio for missing/invalid candidate evidence,
        # and coverage_ratio for incomplete baseline regression evidence)
        cand_cov_block = (not empty) and coverage.candidate_coverage_ratio < cfg.block_below_coverage_ratio
        rules.append(
            GateRuleResult(
                rule_id="COV_CANDIDATE_COVERAGE_BLOCK",
                category="coverage",
                description="Valid candidate scenario coverage below block threshold blocks release",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=cand_cov_block,
                actual_value=coverage.candidate_coverage_ratio,
                threshold=cfg.block_below_coverage_ratio,
                rationale=(
                    f"Valid candidate coverage ratio={coverage.candidate_coverage_ratio:.3f} < "
                    f"block threshold {cfg.block_below_coverage_ratio:.3f}."
                    if cand_cov_block
                    else f"Valid candidate coverage ratio={coverage.candidate_coverage_ratio:.3f} meets block minimum."
                ),
            )
        )

        cov_review = (
            (not empty)
            and (not cand_cov_block)
            and coverage.coverage_ratio < cfg.min_coverage_ratio
        )
        rules.append(
            GateRuleResult(
                rule_id="COV_EVIDENCE_INCOMPLETE_REVIEW",
                category="coverage",
                description="Valid paired comparison coverage below minimum threshold requires review",
                target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                triggered=cov_review,
                actual_value=coverage.coverage_ratio,
                threshold=cfg.min_coverage_ratio,
                rationale=(
                    f"Valid paired coverage ratio={coverage.coverage_ratio:.3f} < "
                    f"required {cfg.min_coverage_ratio:.3f} (invalid scenarios: {list(coverage.invalid_scenario_ids)})."
                    if cov_review
                    else f"Valid paired coverage ratio={coverage.coverage_ratio:.3f} satisfies threshold."
                ),
            )
        )

        return tuple(rules)

    def _evaluate_scenario(
        self, comp: ScenarioComparison, *, mandatory: bool
    ) -> ScenarioGateReport:
        sc_id = comp.scenario_id
        cand = comp.candidate
        base = comp.baseline
        rules: List[GateRuleResult] = []
        findings: List[RegressionFinding] = []

        # ---- A. Absolute Candidate Safety Gates (Baseline-independent) --------
        cand_valid = (
            cand.metrics.data_sufficient
            and cand.risk_assessment is not None
            and cand.metrics.risk_score is not None
            and cand.safety_decision.data_sufficient
        )
        rules.append(
            GateRuleResult(
                rule_id="ABS_CAND_DATA_SUFFICIENT",
                category="absolute_safety",
                scenario_id=sc_id,
                description="Candidate telemetry and risk assessment must be valid and sufficient",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=not cand_valid,
                actual_value=1.0 if cand_valid else 0.0,
                threshold=1.0,
                rationale=(
                    f"Scenario {sc_id!r}: candidate telemetry/risk assessment is invalid or insufficient "
                    f"({cand.failure_reason or 'data_sufficient=False'})."
                    if not cand_valid
                    else f"Scenario {sc_id!r}: candidate telemetry and assessment are sufficient."
                ),
            )
        )

        cand_err = cand.metrics.simulation_status == SimulationStatus.ERROR
        rules.append(
            GateRuleResult(
                rule_id="ABS_CAND_SIM_ERROR",
                category="absolute_safety",
                scenario_id=sc_id,
                description="Candidate simulation ERROR status blocks release",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=cand_err,
                actual_value=1.0 if cand_err else 0.0,
                threshold=0.0,
                rationale=(
                    f"Scenario {sc_id!r}: candidate ended with simulation_status=ERROR."
                    if cand_err
                    else f"Scenario {sc_id!r}: candidate did not hit simulation ERROR."
                ),
            )
        )

        cand_early = cand.metrics.simulation_status == SimulationStatus.TERMINATED_EARLY
        rules.append(
            GateRuleResult(
                rule_id="ABS_CAND_EARLY_TERMINATION",
                category="absolute_safety",
                scenario_id=sc_id,
                description="Candidate off-road early termination blocks release",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=cand_early,
                actual_value=1.0 if cand_early else 0.0,
                threshold=0.0,
                rationale=(
                    f"Scenario {sc_id!r}: candidate terminated early at {cand.metrics.duration_s:.2f} s."
                    if cand_early
                    else f"Scenario {sc_id!r}: candidate completed without off-road termination."
                ),
            )
        )

        # Re-verify Candidate assessment with configured Phase 8 SafetyOracle so upstream relaxed
        # decisions cannot bypass SafetyOracle gates.
        effective_cand_oracle = cand.safety_decision.outcome
        effective_oracle_rules = cand.safety_decision.triggered_rule_ids
        if cand.risk_assessment is not None:
            verified = self._oracle.evaluate(cand.risk_assessment)
            if verified.outcome.precedence > effective_cand_oracle.precedence:
                effective_cand_oracle = verified.outcome
                effective_oracle_rules = verified.triggered_rule_ids

        oracle_blocked = effective_cand_oracle == SafetyOutcome.BLOCK_RELEASE
        rules.append(
            GateRuleResult(
                rule_id="ABS_CAND_ORACLE_BLOCK",
                category="absolute_safety",
                scenario_id=sc_id,
                description="Candidate Phase 8 Safety Oracle BLOCK_RELEASE blocks release",
                target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                triggered=oracle_blocked,
                actual_value=float(effective_cand_oracle.precedence),
                threshold=2.0,
                rationale=(
                    f"Scenario {sc_id!r}: candidate Safety Oracle outcome is BLOCK_RELEASE "
                    f"(rules: {list(effective_oracle_rules)})."
                    if oracle_blocked
                    else f"Scenario {sc_id!r}: candidate did not trigger Safety Oracle BLOCK_RELEASE."
                ),
            )
        )

        oracle_review = effective_cand_oracle == SafetyOutcome.REVIEW_REQUIRED
        rules.append(
            GateRuleResult(
                rule_id="ABS_CAND_ORACLE_REVIEW",
                category="absolute_safety",
                scenario_id=sc_id,
                description="Candidate Phase 8 Safety Oracle REVIEW_REQUIRED requires review",
                target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                triggered=oracle_review,
                actual_value=float(effective_cand_oracle.precedence),
                threshold=1.0,
                rationale=(
                    f"Scenario {sc_id!r}: candidate Safety Oracle outcome is REVIEW_REQUIRED "
                    f"(rules: {list(effective_oracle_rules)})."
                    if oracle_review
                    else f"Scenario {sc_id!r}: candidate did not trigger Safety Oracle REVIEW_REQUIRED."
                ),
            )
        )

        # ---- B. Baseline-Relative Regression Gates ----------------------------
        if cand_valid and base.metrics.data_sufficient:
            reg_rules, reg_findings = self._evaluate_regression_gates(comp)
            rules.extend(reg_rules)
            findings.extend(reg_findings)
        else:
            missing_side = (
                "both Baseline and Candidate"
                if (not cand_valid and not base.metrics.data_sufficient)
                else ("Candidate" if not cand_valid else "Baseline")
            )
            inconcl_outcome = (
                ReleaseOutcome.REVIEW_REQUIRED
                if (cand_valid and not base.metrics.data_sufficient and self._config.require_baseline_evidence_for_pass)
                else ReleaseOutcome.PASS
            )
            if cand_valid and not base.metrics.data_sufficient and self._config.require_baseline_evidence_for_pass:
                rules.append(
                    GateRuleResult(
                        rule_id="REG_BASELINE_EVIDENCE_INCONCLUSIVE",
                        category="regression",
                        scenario_id=sc_id,
                        description="Baseline comparison evidence is required for regression verification",
                        target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                        triggered=True,
                        actual_value=0.0,
                        threshold=1.0,
                        rationale=(
                            f"Scenario {sc_id!r}: Baseline run is invalid/ERROR "
                            f"({base.failure_reason or 'data_sufficient=False'}); regression check inconclusive."
                        ),
                    )
                )
            findings.append(
                RegressionFinding(
                    scenario_id=sc_id,
                    domain="evidence",
                    metric_name="paired_validity",
                    unit="bool",
                    status="inconclusive",
                    baseline_value=1.0 if base.metrics.data_sufficient else 0.0,
                    candidate_value=1.0 if cand_valid else 0.0,
                    delta=None,
                    gate_outcome=inconcl_outcome,
                    summary=f"Paired regression comparison unavailable because {missing_side} lacked valid data.",
                )
            )

        scenario_outcome = _worst_outcome(r.effective_outcome for r in rules)
        explanation = self._build_scenario_explanation(
            comp=comp,
            mandatory=mandatory,
            scenario_outcome=scenario_outcome,
            rules=tuple(rules),
            findings=tuple(findings),
        )

        return ScenarioGateReport(
            scenario_id=sc_id,
            mandatory=mandatory,
            condition_fingerprint=comp.conditions.condition_fingerprint,
            comparison_winner=comp.winner,
            baseline_oracle_outcome=base.safety_decision.outcome,
            candidate_oracle_outcome=cand.safety_decision.outcome,
            both_blocked=comp.both_blocked,
            candidate_data_sufficient=cand.metrics.data_sufficient,
            baseline_data_sufficient=base.metrics.data_sufficient,
            candidate_risk_score=cand.metrics.risk_score,
            baseline_risk_score=base.metrics.risk_score,
            risk_score_delta=comp.risk_and_oracle.risk_score_delta,
            scenario_outcome=scenario_outcome,
            rule_results=tuple(rules),
            regression_findings=tuple(findings),
            explanation=explanation,
        )

    def _evaluate_regression_gates(
        self, comp: ScenarioComparison
    ) -> Tuple[Tuple[GateRuleResult, ...], Tuple[RegressionFinding, ...]]:
        cfg = self._config
        sc_id = comp.scenario_id
        deltas = comp.metric_deltas
        rules: List[GateRuleResult] = []
        findings: List[RegressionFinding] = []

        # 1. Safety Oracle shift finding
        shift = comp.risk_and_oracle.outcome_shift
        oracle_regressed = shift == "regressed"
        rules.append(
            GateRuleResult(
                rule_id="REG_ORACLE_OUTCOME_SHIFT",
                category="regression",
                scenario_id=sc_id,
                description="Candidate Safety Oracle outcome must not regress versus Baseline",
                target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                triggered=oracle_regressed,
                actual_value=float(comp.candidate.safety_decision.outcome.precedence),
                threshold=float(comp.baseline.safety_decision.outcome.precedence),
                rationale=(
                    f"Scenario {sc_id!r}: Safety Oracle outcome regressed from "
                    f"{comp.baseline.safety_decision.outcome.value} to "
                    f"{comp.candidate.safety_decision.outcome.value}."
                    if oracle_regressed
                    else f"Scenario {sc_id!r}: Safety Oracle outcome did not regress ({shift})."
                ),
            )
        )
        findings.append(
            RegressionFinding(
                scenario_id=sc_id,
                domain="safety_oracle",
                metric_name="oracle_outcome",
                unit="precedence",
                status="improvement" if shift == "improved" else ("regression" if oracle_regressed else "tie"),
                baseline_value=float(comp.baseline.safety_decision.outcome.precedence),
                candidate_value=float(comp.candidate.safety_decision.outcome.precedence),
                delta=float(
                    comp.candidate.safety_decision.outcome.precedence
                    - comp.baseline.safety_decision.outcome.precedence
                ),
                gate_outcome=ReleaseOutcome.REVIEW_REQUIRED if oracle_regressed else ReleaseOutcome.PASS,
                summary=(
                    f"Safety Oracle outcome {shift}: "
                    f"{comp.baseline.safety_decision.outcome.value} -> "
                    f"{comp.candidate.safety_decision.outcome.value}."
                ),
            )
        )

        # 2. Exposure E gate ONLY when exposure_comparable is True
        if comp.risk_and_oracle.exposure_comparable:
            e_delta = comp.risk_and_oracle.factor_deltas.get("E")
            e_violated = (
                e_delta is not None and abs(e_delta) > cfg.exposure_invariance_tolerance
            ) or (comp.risk_and_oracle.exposure_invariant is False)
            if cfg.require_exposure_invariance:
                rules.append(
                    GateRuleResult(
                        rule_id="REG_EXPOSURE_INVARIANCE",
                        category="regression",
                        scenario_id=sc_id,
                        description="Comparable Exposure E must remain invariant across paired runs",
                        target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                        triggered=bool(e_violated),
                        actual_value=abs(e_delta) if e_delta is not None else None,
                        threshold=cfg.exposure_invariance_tolerance,
                        rationale=(
                            f"Scenario {sc_id!r}: Exposure E delta ({e_delta:+.4f}) exceeded "
                            f"invariance tolerance {cfg.exposure_invariance_tolerance:.1e}."
                            if e_violated and e_delta is not None
                            else (
                                f"Scenario {sc_id!r}: comparable Exposure E violated invariance."
                                if e_violated
                                else f"Scenario {sc_id!r}: comparable Exposure E remained invariant."
                            )
                        ),
                    )
                )
            findings.append(
                RegressionFinding(
                    scenario_id=sc_id,
                    domain="exposure",
                    metric_name="factor_E",
                    unit="score",
                    status="inconclusive" if e_violated else "tie",
                    baseline_value=comp.baseline.metrics.factor_scores.get("E")
                    if comp.baseline.metrics.factor_scores
                    else None,
                    candidate_value=comp.candidate.metrics.factor_scores.get("E")
                    if comp.candidate.metrics.factor_scores
                    else None,
                    delta=e_delta,
                    gate_outcome=(
                        ReleaseOutcome.REVIEW_REQUIRED
                        if (e_violated and cfg.require_exposure_invariance)
                        else ReleaseOutcome.PASS
                    ),
                    summary=(
                        f"Exposure E differed ({e_delta:+.4f}) across comparable runs."
                        if e_violated and e_delta is not None
                        else (
                            "Exposure E violated invariance across comparable runs."
                            if e_violated
                            else "Exposure E comparable and invariant."
                        )
                    ),
                )
            )
        else:
            findings.append(
                RegressionFinding(
                    scenario_id=sc_id,
                    domain="exposure",
                    metric_name="factor_E",
                    unit="score",
                    status="inconclusive",
                    baseline_value=comp.baseline.metrics.factor_scores.get("E")
                    if comp.baseline.metrics.factor_scores
                    else None,
                    candidate_value=comp.candidate.metrics.factor_scores.get("E")
                    if comp.candidate.metrics.factor_scores
                    else None,
                    delta=None,
                    gate_outcome=ReleaseOutcome.PASS,
                    summary="Exposure E comparison omitted (exposure_comparable=False).",
                )
            )

        # 3. Parameterized metric regression specs across all required domains
        # Tuple: (domain, rule_prefix, metric_key, direction_mode, review_thresh, block_thresh)
        metric_specs: Tuple[Tuple[str, str, str, str, float, float], ...] = (
            ("risk_score", "REG_RISK_SCORE", "risk_score", "higher_worse", cfg.max_risk_regression_review_pts, cfg.max_risk_regression_block_pts),
            ("severity", "REG_SEVERITY_FACTOR", "factor_S", "higher_worse", cfg.max_factor_regression_review, cfg.max_factor_regression_block),
            ("likelihood", "REG_LIKELIHOOD_FACTOR", "factor_L", "higher_worse", cfg.max_factor_regression_review, cfg.max_factor_regression_block),
            ("propagation", "REG_PROPAGATION_FACTOR", "factor_P", "higher_worse", cfg.max_factor_regression_review, cfg.max_factor_regression_block),
            ("lateral_tracking", "REG_LATERAL", "rms_lateral_error_m", "higher_worse", cfg.max_lateral_regression_review_m, cfg.max_lateral_regression_block_m),
            ("lateral_tracking", "REG_LATERAL", "max_abs_lateral_error_m", "higher_worse", cfg.max_lateral_regression_review_m, cfg.max_lateral_regression_block_m),
            ("lateral_tracking", "REG_LATERAL", "final_abs_lateral_error_m", "higher_worse", cfg.max_lateral_regression_review_m, cfg.max_lateral_regression_block_m),
            ("lateral_tracking", "REG_LATERAL", "min_lane_margin_m", "lower_worse", cfg.max_lateral_regression_review_m, cfg.max_lateral_regression_block_m),
            ("lateral_tracking", "REG_LATERAL", "min_offroad_margin_m", "lower_worse", cfg.max_lateral_regression_review_m, cfg.max_lateral_regression_block_m),
            ("lateral_tracking", "REG_LANE_DEPARTURE", "lane_departure_fraction", "higher_worse", cfg.max_departure_regression_review, cfg.max_departure_regression_block),
            ("heading_tracking", "REG_HEADING", "rms_heading_error_rad", "higher_worse", cfg.max_heading_regression_review_rad, cfg.max_heading_regression_block_rad),
            ("heading_tracking", "REG_HEADING", "max_abs_heading_error_rad", "higher_worse", cfg.max_heading_regression_review_rad, cfg.max_heading_regression_block_rad),
            ("heading_tracking", "REG_HEADING", "final_abs_heading_error_rad", "higher_worse", cfg.max_heading_regression_review_rad, cfg.max_heading_regression_block_rad),
            ("steering_behavior", "REG_STEERING_RATE", "rms_steering_rate_rps", "higher_worse", cfg.max_steering_rate_regression_review_rps, cfg.max_steering_rate_regression_block_rps),
            ("steering_behavior", "REG_STEERING_SATURATION", "steering_saturation_fraction", "higher_worse", cfg.max_saturation_regression_review, cfg.max_saturation_regression_block),
            ("completion", "REG_COMPLETION", "completion_fraction", "lower_worse", cfg.max_completion_regression_review, cfg.max_completion_regression_block),
        )

        # Group triggered checks by rule_prefix so each gate emits clear BLOCK & REVIEW rule rows.
        grouped_max: Dict[str, Tuple[float, float, float, str, str]] = {}
        # prefix -> (worst_reg_amount, review_t, block_t, worst_metric, unit)

        for domain, rule_prefix, metric_key, dir_mode, rev_t, blk_t in metric_specs:
            md: Optional[MetricDelta] = deltas.get(metric_key)
            if md is None or md.delta is None:
                findings.append(
                    RegressionFinding(
                        scenario_id=sc_id,
                        domain=domain,
                        metric_name=metric_key,
                        unit=md.unit if md is not None else "",
                        status="inconclusive",
                        baseline_value=md.baseline_value if md is not None else None,
                        candidate_value=md.candidate_value if md is not None else None,
                        delta=None,
                        gate_outcome=ReleaseOutcome.PASS,
                        summary=f"{metric_key} delta unavailable.",
                    )
                )
                continue

            reg_amount = _directional_regression_amount(metric_key, md.delta, dir_mode)
            if reg_amount >= blk_t:
                gate_out = ReleaseOutcome.BLOCK_RELEASE
                status = "regression"
            elif reg_amount > rev_t:
                gate_out = ReleaseOutcome.REVIEW_REQUIRED
                status = "regression"
            elif md.assessment == "regressed":
                gate_out = ReleaseOutcome.PASS
                status = "regression"
            elif md.assessment == "improved":
                gate_out = ReleaseOutcome.PASS
                status = "improvement"
            else:
                gate_out = ReleaseOutcome.PASS
                status = "tie"

            findings.append(
                RegressionFinding(
                    scenario_id=sc_id,
                    domain=domain,
                    metric_name=metric_key,
                    unit=md.unit,
                    status=status,
                    baseline_value=md.baseline_value,
                    candidate_value=md.candidate_value,
                    delta=md.delta,
                    gate_outcome=gate_out,
                    summary=(
                        f"{metric_key} {status}: {md.baseline_value:.4f} -> "
                        f"{md.candidate_value:.4f} {md.unit} (delta={md.delta:+.4f})."
                    ).strip(),
                )
            )

            prev = grouped_max.get(rule_prefix)
            if prev is None or reg_amount > prev[0]:
                grouped_max[rule_prefix] = (reg_amount, rev_t, blk_t, metric_key, md.unit)

        for rule_prefix, (worst_val, rev_t, blk_t, worst_metric, unit) in grouped_max.items():
            blk_trig = worst_val >= blk_t
            rev_trig = rev_t < worst_val < blk_t
            unit_sfx = f" {unit}" if unit not in ("ratio", "score", "") else ""
            rules.append(
                GateRuleResult(
                    rule_id=f"{rule_prefix}_BLOCK",
                    category="regression",
                    scenario_id=sc_id,
                    description=f"{worst_metric} regression must stay below block limit",
                    target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                    triggered=blk_trig,
                    actual_value=worst_val,
                    threshold=blk_t,
                    rationale=(
                        f"Scenario {sc_id!r}: {worst_metric} regressed by {worst_val:+.4f}{unit_sfx} "
                        f">= block threshold {blk_t:.4f}{unit_sfx}."
                        if blk_trig
                        else f"Scenario {sc_id!r}: {worst_metric} regression ({worst_val:+.4f}{unit_sfx}) below block threshold."
                    ),
                )
            )
            rules.append(
                GateRuleResult(
                    rule_id=f"{rule_prefix}_REVIEW",
                    category="regression",
                    scenario_id=sc_id,
                    description=f"{worst_metric} regression should stay within review limit",
                    target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                    triggered=rev_trig,
                    actual_value=worst_val,
                    threshold=rev_t,
                    rationale=(
                        f"Scenario {sc_id!r}: {worst_metric} regressed by {worst_val:+.4f}{unit_sfx} "
                        f"exceeding review limit {rev_t:.4f}{unit_sfx}."
                        if rev_trig
                        else f"Scenario {sc_id!r}: {worst_metric} regression ({worst_val:+.4f}{unit_sfx}) within review limit."
                    ),
                )
            )

        # 4. Fault-related behavior (post-fault lateral error & state-triggered activation asymmetry)
        pf_md = deltas.get("post_fault_max_abs_lateral_error_m")
        b_m = comp.baseline.metrics
        c_m = comp.candidate.metrics
        if pf_md is not None and pf_md.delta is not None:
            pf_reg = pf_md.delta
            blk_trig = pf_reg >= cfg.max_lateral_regression_block_m
            rev_trig = cfg.max_lateral_regression_review_m < pf_reg < cfg.max_lateral_regression_block_m
            pf_out = (
                ReleaseOutcome.BLOCK_RELEASE
                if blk_trig
                else (ReleaseOutcome.REVIEW_REQUIRED if rev_trig else ReleaseOutcome.PASS)
            )
            pf_status = (
                "regression"
                if (blk_trig or rev_trig or pf_md.assessment == "regressed")
                else ("improvement" if pf_md.assessment == "improved" else "tie")
            )
            rules.append(
                GateRuleResult(
                    rule_id="REG_POST_FAULT_LATERAL_BLOCK",
                    category="regression",
                    scenario_id=sc_id,
                    description="Post-fault peak lateral error regression must stay below block limit",
                    target_outcome=ReleaseOutcome.BLOCK_RELEASE,
                    triggered=blk_trig,
                    actual_value=pf_reg,
                    threshold=cfg.max_lateral_regression_block_m,
                    rationale=(
                        f"Scenario {sc_id!r}: post-fault peak |e_lat| regressed by {pf_reg:+.4f} m "
                        f">= block threshold {cfg.max_lateral_regression_block_m:.4f} m."
                        if blk_trig
                        else f"Scenario {sc_id!r}: post-fault peak |e_lat| change ({pf_reg:+.4f} m) below block limit."
                    ),
                )
            )
            rules.append(
                GateRuleResult(
                    rule_id="REG_POST_FAULT_LATERAL_REVIEW",
                    category="regression",
                    scenario_id=sc_id,
                    description="Post-fault peak lateral error regression should stay within review limit",
                    target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                    triggered=rev_trig,
                    actual_value=pf_reg,
                    threshold=cfg.max_lateral_regression_review_m,
                    rationale=(
                        f"Scenario {sc_id!r}: post-fault peak |e_lat| regressed by {pf_reg:+.4f} m "
                        f"> review limit {cfg.max_lateral_regression_review_m:.4f} m."
                        if rev_trig
                        else f"Scenario {sc_id!r}: post-fault peak |e_lat| change ({pf_reg:+.4f} m) within review limit."
                    ),
                )
            )
            findings.append(
                RegressionFinding(
                    scenario_id=sc_id,
                    domain="fault_resilience",
                    metric_name="post_fault_max_abs_lateral_error_m",
                    unit="m",
                    status=pf_status,
                    baseline_value=pf_md.baseline_value,
                    candidate_value=pf_md.candidate_value,
                    delta=pf_md.delta,
                    gate_outcome=pf_out,
                    summary=(
                        f"post_fault_max_abs_lateral_error_m {pf_status}: "
                        f"{pf_md.baseline_value:.4f} -> {pf_md.candidate_value:.4f} m."
                    ),
                )
            )
        elif (
            b_m.fault_activated is not None
            and c_m.fault_activated is not None
            and b_m.fault_activated != c_m.fault_activated
        ):
            # Asymmetric state-triggered fault activation: handle without hiding or false blocking.
            if (not b_m.fault_activated) and c_m.fault_activated:
                c_t = c_m.first_fault_activation_time_s
                b_survived_past = (
                    b_m.simulation_status == SimulationStatus.COMPLETED
                    or (c_t is not None and b_m.duration_s + 1e-6 >= c_t)
                )
                fault_reg = b_survived_past
                rules.append(
                    GateRuleResult(
                        rule_id="REG_FAULT_ACTIVATION_REGRESSION",
                        category="regression",
                        scenario_id=sc_id,
                        description="Candidate must not trigger state-dependent faults avoided by Baseline",
                        target_outcome=ReleaseOutcome.REVIEW_REQUIRED,
                        triggered=fault_reg,
                        actual_value=1.0,
                        threshold=0.0,
                        rationale=(
                            f"Scenario {sc_id!r}: Candidate triggered a fault at t={c_t:.2f} s "
                            "while Baseline avoided fault activation."
                            if fault_reg and c_t is not None
                            else (
                                f"Scenario {sc_id!r}: Candidate triggered a fault while Baseline avoided fault activation."
                                if fault_reg
                                else f"Scenario {sc_id!r}: asymmetric fault activation due to differing termination time."
                            )
                        ),
                    )
                )
                findings.append(
                    RegressionFinding(
                        scenario_id=sc_id,
                        domain="fault_resilience",
                        metric_name="fault_activated",
                        unit="bool",
                        status="regression" if fault_reg else "inconclusive",
                        baseline_value=0.0,
                        candidate_value=1.0,
                        delta=1.0,
                        gate_outcome=ReleaseOutcome.REVIEW_REQUIRED if fault_reg else ReleaseOutcome.PASS,
                        summary=(
                            "Candidate activated configured fault that Baseline avoided."
                            if fault_reg
                            else "Baseline ended early before Candidate fault activation."
                        ),
                    )
                )
            else:
                b_t = b_m.first_fault_activation_time_s
                c_survived_past = (
                    c_m.simulation_status == SimulationStatus.COMPLETED
                    or (b_t is not None and c_m.duration_s + 1e-6 >= b_t)
                )
                findings.append(
                    RegressionFinding(
                        scenario_id=sc_id,
                        domain="fault_resilience",
                        metric_name="fault_activated",
                        unit="bool",
                        status="improvement" if c_survived_past else "inconclusive",
                        baseline_value=1.0,
                        candidate_value=0.0,
                        delta=-1.0,
                        gate_outcome=ReleaseOutcome.PASS,
                        summary=(
                            "Candidate avoided configured fault that Baseline activated (post-fault comparison unavailable)."
                            if c_survived_past
                            else "Candidate ended early before Baseline fault activation."
                        ),
                    )
                )

        return tuple(rules), tuple(findings)

    @staticmethod
    def _build_scenario_explanation(
        *,
        comp: ScenarioComparison,
        mandatory: bool,
        scenario_outcome: ReleaseOutcome,
        rules: Tuple[GateRuleResult, ...],
        findings: Tuple[RegressionFinding, ...],
    ) -> str:
        triggered = [r for r in rules if r.triggered]
        role_tag = "mandatory" if mandatory else "optional"
        lead = (
            f"Scenario {comp.scenario_id!r} ({role_tag}): gate={scenario_outcome.value} "
            f"[Phase 9 winner={comp.winner.value}, Oracle: "
            f"Base={comp.baseline.safety_decision.outcome.value}/"
            f"Cand={comp.candidate.safety_decision.outcome.value}]."
        )
        if not triggered:
            minor_regs = [f.metric_name for f in findings if f.status == "regression"]
            if minor_regs:
                return (
                    f"{lead} All release gates passed; sub-threshold metric trade-offs recorded: "
                    f"{minor_regs}."
                )
            return f"{lead} All absolute safety and regression gates passed."
        rule_ids = [r.rule_id for r in triggered]
        return f"{lead} Triggered gates: {rule_ids}. {triggered[0].rationale}"

    @staticmethod
    def _build_batch_explanation(
        *,
        outcome: ReleaseOutcome,
        coverage: CoverageSummary,
        reports: Tuple[ScenarioGateReport, ...],
        all_triggered: Tuple[GateRuleResult, ...],
        blocking_ids: Tuple[str, ...],
        review_ids: Tuple[str, ...],
    ) -> Tuple[str, str]:
        if not all_triggered:
            primary = (
                f"All release gates passed across {coverage.valid_comparison_count}/"
                f"{coverage.expected_scenario_count} valid scenario(s) "
                f"(coverage={coverage.coverage_ratio:.1%})."
            )
            explanation = (
                f"Release Gate Verdict: PASS. {primary} "
                "Prototype gates passed without blocking safety or regression violations."
            )
            return primary, explanation

        highest_rules = [r for r in all_triggered if r.effective_outcome == outcome]
        primary = highest_rules[0].rationale if highest_rules else all_triggered[0].rationale
        header = (
            f"Release Gate Verdict: {outcome.value} "
            f"(submitted={coverage.total_submitted_comparisons}, "
            f"valid_paired={coverage.valid_comparison_count}/{coverage.expected_scenario_count}, "
            f"blocking_scenarios={list(blocking_ids)}, review_scenarios={list(review_ids)})."
        )
        rule_ids = ", ".join(dict.fromkeys(r.rule_id for r in all_triggered))
        explanation = f"{header} Primary reason: {primary} Triggered rules: [{rule_ids}]."
        return primary, explanation


def evaluate_release_gates(
    comparisons: Union[BatchComparisonSummary, Iterable[ScenarioComparison]],
    *,
    config: ReleaseGateConfig = DEFAULT_RELEASE_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    expected_scenario_ids: Optional[Iterable[str]] = None,
    optional_scenario_ids: Iterable[str] = (),
) -> ReleaseDecision:
    """Convenience function to run Phase 10 batch release gates."""
    return ReleaseGateEvaluator(config=config, oracle_config=oracle_config).evaluate(
        comparisons,
        expected_scenario_ids=expected_scenario_ids,
        optional_scenario_ids=optional_scenario_ids,
    )
