"""Deterministic, explainable Safety Oracle for TrustDrive (Phase 8).

Interprets Phase 7 :class:`analysis.risk_models.RiskAssessment` results and
produces explicit, auditable :class:`validation.oracle_models.SafetyDecision`
outcomes (``PASS``, ``REVIEW_REQUIRED``, ``BLOCK_RELEASE``) without modifying
Phase 7 risk scoring or inspecting controller internals.
"""

import math
from typing import Iterable, List, Optional, Tuple, Union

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
from analysis.risk_engine import RiskEngine
from analysis.risk_models import (
    FactorName,
    InsufficientDataError,
    RiskAssessment,
    RiskValidationError,
    TelemetrySummary,
)
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus
from validation.oracle_config import DEFAULT_ORACLE_CONFIG, SafetyOracleConfig
from validation.oracle_models import (
    InsufficientAssessmentError,
    OracleValidationError,
    RuleEvaluation,
    SafetyDecision,
    SafetyOutcome,
)

_CONSISTENCY_TOLERANCE: float = 1e-9


def _band_rule_evaluations(
    *,
    block_rule_id: str,
    review_rule_id: str,
    label: str,
    value: float,
    review_threshold: float,
    block_threshold: float,
    unit_suffix: str = "",
) -> Tuple[RuleEvaluation, RuleEvaluation]:
    """Evaluate mutually exclusive block and review band rules for one metric."""
    fmt_unit = f" {unit_suffix}" if unit_suffix else ""
    block_triggered = value >= block_threshold
    review_triggered = review_threshold <= value < block_threshold

    block_rule = RuleEvaluation(
        rule_id=block_rule_id,
        description=f"{label} must stay below block threshold",
        target_outcome=SafetyOutcome.BLOCK_RELEASE,
        triggered=block_triggered,
        actual_value=value,
        threshold=block_threshold,
        rationale=(
            f"{label}={value:.4f}{fmt_unit} >= block threshold {block_threshold:.4f}{fmt_unit}."
            if block_triggered
            else f"{label}={value:.4f}{fmt_unit} is below block threshold {block_threshold:.4f}{fmt_unit}."
        ),
    )
    review_rule = RuleEvaluation(
        rule_id=review_rule_id,
        description=f"{label} should stay below review threshold",
        target_outcome=SafetyOutcome.REVIEW_REQUIRED,
        triggered=review_triggered,
        actual_value=value,
        threshold=review_threshold,
        rationale=(
            f"{label}={value:.4f}{fmt_unit} falls in review band "
            f"[{review_threshold:.4f}, {block_threshold:.4f}){fmt_unit}."
            if review_triggered
            else (
                f"{label}={value:.4f}{fmt_unit} exceeded block threshold {block_threshold:.4f}{fmt_unit} "
                "(handled by block rule)."
                if block_triggered
                else f"{label}={value:.4f}{fmt_unit} is below review threshold {review_threshold:.4f}{fmt_unit}."
            )
        ),
    )
    return block_rule, review_rule


class SafetyOracle:
    """Deterministic Safety Oracle interpreting Phase 7 RiskAssessment results.

    Args:
        config: Configurable decision thresholds and completeness/safety gates.
    """

    def __init__(self, config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG) -> None:
        if not isinstance(config, SafetyOracleConfig):
            raise TypeError(
                f"config must be a SafetyOracleConfig, got {type(config).__name__}"
            )
        self._config = config

    @property
    def config(self) -> SafetyOracleConfig:
        """Read-only Safety Oracle configuration."""
        return self._config

    def evaluate(self, assessment: RiskAssessment) -> SafetyDecision:
        """Evaluate a Phase 7 ``RiskAssessment`` and return a ``SafetyDecision``.

        Raises:
            InsufficientAssessmentError: if ``assessment`` is ``None``, carries
                ``SimulationStatus.ERROR``, has fewer than ``min_samples``, or
                is missing required summary/raw metric fields.
            TypeError: if ``assessment`` is a non-``None`` object of the wrong type.
            OracleValidationError: if ``assessment`` contains invalid or
                inconsistent numeric values.
        """
        departure_fraction, curvature_available = self._validate_assessment(assessment)
        cfg = self._config
        summary = assessment.summary

        rules: List[RuleEvaluation] = []

        # 1. Simulation termination status gate
        terminated_early = assessment.simulation_status == SimulationStatus.TERMINATED_EARLY
        status_triggered = cfg.block_on_terminated_early and terminated_early
        rules.append(
            RuleEvaluation(
                rule_id="STATUS_TERMINATED_EARLY",
                description="Off-road early termination blocks release",
                target_outcome=SafetyOutcome.BLOCK_RELEASE,
                triggered=status_triggered,
                actual_value=1.0 if terminated_early else 0.0,
                threshold=0.0,
                rationale=(
                    f"Simulation ended with status={assessment.simulation_status.value} "
                    f"(peak |e_lat|={summary.max_abs_lateral_error_m:.3f} m vs offroad limit "
                    f"{summary.offroad_limit_m:.3f} m)."
                    if status_triggered
                    else f"Simulation status={assessment.simulation_status.value} did not trigger early-termination block."
                ),
            )
        )

        # 2. Master risk score R gates
        rules.extend(
            _band_rule_evaluations(
                block_rule_id="RISK_SCORE_BLOCK",
                review_rule_id="RISK_SCORE_REVIEW",
                label="Risk score R",
                value=assessment.risk_score,
                review_threshold=cfg.pass_max_risk_score,
                block_threshold=cfg.block_min_risk_score,
                unit_suffix="/ 100",
            )
        )

        # 3. Individual factor gates (S, L, P); Exposure E is intentionally not gated alone.
        rules.extend(
            _band_rule_evaluations(
                block_rule_id="SEVERITY_BLOCK",
                review_rule_id="SEVERITY_REVIEW",
                label="Severity S",
                value=assessment.s,
                review_threshold=cfg.review_min_severity,
                block_threshold=cfg.block_min_severity,
            )
        )
        rules.extend(
            _band_rule_evaluations(
                block_rule_id="LIKELIHOOD_BLOCK",
                review_rule_id="LIKELIHOOD_REVIEW",
                label="Likelihood L",
                value=assessment.l,
                review_threshold=cfg.review_min_likelihood,
                block_threshold=cfg.block_min_likelihood,
            )
        )
        rules.extend(
            _band_rule_evaluations(
                block_rule_id="PROPAGATION_BLOCK",
                review_rule_id="PROPAGATION_REVIEW",
                label="Propagation P",
                value=assessment.p,
                review_threshold=cfg.review_min_propagation,
                block_threshold=cfg.block_min_propagation,
            )
        )

        # 4. Physical lane-departure duration gates
        dep_block = departure_fraction >= cfg.block_min_departure_fraction
        dep_review = (
            cfg.max_pass_departure_fraction < departure_fraction < cfg.block_min_departure_fraction
        )
        rules.append(
            RuleEvaluation(
                rule_id="LANE_DEPARTURE_BLOCK",
                description="Sustained lane departure blocks release",
                target_outcome=SafetyOutcome.BLOCK_RELEASE,
                triggered=dep_block,
                actual_value=departure_fraction,
                threshold=cfg.block_min_departure_fraction,
                rationale=(
                    f"Lane-departure time fraction={departure_fraction:.4f} >= block threshold "
                    f"{cfg.block_min_departure_fraction:.4f}."
                    if dep_block
                    else f"Lane-departure time fraction={departure_fraction:.4f} is below block threshold "
                    f"{cfg.block_min_departure_fraction:.4f}."
                ),
            )
        )
        rules.append(
            RuleEvaluation(
                rule_id="LANE_DEPARTURE_REVIEW",
                description="Any lane departure above pass limit requires review",
                target_outcome=SafetyOutcome.REVIEW_REQUIRED,
                triggered=dep_review,
                actual_value=departure_fraction,
                threshold=cfg.max_pass_departure_fraction,
                rationale=(
                    f"Lane-departure time fraction={departure_fraction:.4f} exceeded pass limit "
                    f"{cfg.max_pass_departure_fraction:.4f} (below block threshold "
                    f"{cfg.block_min_departure_fraction:.4f})."
                    if dep_review
                    else (
                        f"Lane-departure time fraction={departure_fraction:.4f} exceeded block threshold "
                        f"{cfg.block_min_departure_fraction:.4f} (handled by block rule)."
                        if dep_block
                        else f"Lane-departure time fraction={departure_fraction:.4f} is within pass limit "
                        f"<= {cfg.max_pass_departure_fraction:.4f}."
                    )
                ),
            )
        )

        # 5. Data-completeness / evaluation-confidence gates (prevent silent PASS)
        short_window = (
            assessment.simulation_status == SimulationStatus.COMPLETED
            and summary.duration_s < cfg.min_pass_duration_s
        )
        rules.append(
            RuleEvaluation(
                rule_id="SHORT_EVALUATION_WINDOW",
                description="Completed run duration must meet minimum pass window",
                target_outcome=SafetyOutcome.REVIEW_REQUIRED,
                triggered=short_window,
                actual_value=summary.duration_s,
                threshold=cfg.min_pass_duration_s,
                rationale=(
                    f"Completed run duration {summary.duration_s:.3f} s is below minimum pass "
                    f"window {cfg.min_pass_duration_s:.3f} s."
                    if short_window
                    else f"Run duration {summary.duration_s:.3f} s satisfies observation-window check."
                ),
            )
        )

        unmeasured_curvature = (
            cfg.require_curvature_available_for_pass and not curvature_available
        )
        rules.append(
            RuleEvaluation(
                rule_id="UNMEASURED_CURVATURE",
                description="Road curvature must be known for an unconditional pass",
                target_outcome=SafetyOutcome.REVIEW_REQUIRED,
                triggered=unmeasured_curvature,
                actual_value=1.0 if curvature_available else 0.0,
                threshold=1.0 if cfg.require_curvature_available_for_pass else 0.0,
                rationale=(
                    "Road curvature was unavailable in Phase 7 (assumed 0.0 1/m fallback); "
                    "cannot issue an unconditional PASS without verified road curvature."
                    if unmeasured_curvature
                    else "Road curvature source verified or not required for pass."
                ),
            )
        )

        missing_scenario_meta = (
            cfg.require_scenario_config_for_pass and not summary.used_scenario_config
        )
        rules.append(
            RuleEvaluation(
                rule_id="MISSING_SCENARIO_METADATA",
                description="ScenarioConfig metadata must be supplied when strictly required",
                target_outcome=SafetyOutcome.REVIEW_REQUIRED,
                triggered=missing_scenario_meta,
                actual_value=1.0 if summary.used_scenario_config else 0.0,
                threshold=1.0 if cfg.require_scenario_config_for_pass else 0.0,
                rationale=(
                    "ScenarioConfig was not supplied and strict metadata verification is enabled."
                    if missing_scenario_meta
                    else "Scenario metadata requirement satisfied."
                ),
            )
        )

        rule_evals = tuple(rules)
        triggered = tuple(r for r in rule_evals if r.triggered)

        if not triggered:
            outcome = SafetyOutcome.PASS
            primary_reason = (
                f"All safety rules passed: R={assessment.risk_score:.2f}/100 (< {cfg.pass_max_risk_score:.2f}), "
                f"S={assessment.s:.3f}, L={assessment.l:.3f}, P={assessment.p:.3f}, "
                f"departure_fraction={departure_fraction:.4f}."
            )
        else:
            outcome = max(
                (r.target_outcome for r in triggered),
                key=lambda item: item.precedence,
            )
            highest_rules = [r for r in triggered if r.target_outcome == outcome]
            primary_reason = highest_rules[0].rationale

        assumptions = assessment.assumptions + cfg.prototype_assumptions()
        explanation = self._build_explanation(
            assessment=assessment,
            outcome=outcome,
            triggered=triggered,
            primary_reason=primary_reason,
        )

        return SafetyDecision(
            scenario_id=assessment.scenario_id,
            controller_name=assessment.controller_name,
            simulation_status=assessment.simulation_status,
            outcome=outcome,
            data_sufficient=True,
            risk_score=assessment.risk_score,
            factor_scores=assessment.factor_scores,
            triggered_rules=triggered,
            rule_evaluations=rule_evals,
            primary_reason=primary_reason,
            explanation=explanation,
            assumptions=assumptions,
            assessment=assessment,
        )

    def evaluate_batch(
        self, assessments: Iterable[RiskAssessment]
    ) -> Tuple[SafetyDecision, ...]:
        """Evaluate an ordered sequence of ``RiskAssessment`` objects deterministically.

        Preserves exact input order and raises immediately if any item is missing
        or invalid (never silently skips items).
        """
        if isinstance(assessments, (str, bytes)):
            raise TypeError("assessments must be an iterable of RiskAssessment")
        try:
            iterator = iter(assessments)
        except TypeError as exc:
            raise TypeError("assessments must be an iterable of RiskAssessment") from exc

        return tuple(self.evaluate(item) for item in iterator)

    def evaluate_run(
        self,
        result: SimulationResult,
        scenario: Optional[ScenarioConfig] = None,
        *,
        risk_engine: Optional[RiskEngine] = None,
        fail_closed: bool = True,
    ) -> SafetyDecision:
        """Run Phase 7 risk evaluation on a ``SimulationResult`` and judge safety.

        Args:
            result: Simulation result produced by ``SimulationEngine`` / ``run_simulation``.
            scenario: Optional ``ScenarioConfig`` paired with ``result``.
            risk_engine: Optional configured ``RiskEngine`` (defaults to ``RiskEngine()``).
            fail_closed: If ``True`` (default), catches Phase 7 ``InsufficientDataError`` /
                ``RiskValidationError`` and returns ``BLOCK_RELEASE`` with
                ``data_sufficient=False``, ``risk_score=None``, and ``assessment=None``.
                If ``False``, re-raises the original Phase 7 exception.
        """
        if not isinstance(fail_closed, bool):
            raise TypeError(
                f"fail_closed must be a bool, got {type(fail_closed).__name__}"
            )
        if risk_engine is not None and not isinstance(risk_engine, RiskEngine):
            raise TypeError(
                f"risk_engine must be a RiskEngine or None, got {type(risk_engine).__name__}"
            )

        engine = risk_engine if risk_engine is not None else RiskEngine()
        try:
            assessment = engine.evaluate(result, scenario)
            return self.evaluate(assessment)
        except (
            InsufficientDataError,
            RiskValidationError,
            InsufficientAssessmentError,
        ) as exc:
            if not fail_closed:
                raise
            return self._build_fail_closed_decision(result, exc)

    def evaluate_runs_batch(
        self,
        items: Iterable[
            Union[SimulationResult, Tuple[SimulationResult, Optional[ScenarioConfig]]]
        ],
        *,
        risk_engine: Optional[RiskEngine] = None,
        fail_closed: bool = True,
    ) -> Tuple[SafetyDecision, ...]:
        """Evaluate an ordered sequence of simulation runs deterministically.

        Preserves exact input order. With ``fail_closed=True``, failed or
        unscorable runs produce ``BLOCK_RELEASE`` (``data_sufficient=False``)
        decisions in-place rather than being skipped.
        """
        if not isinstance(fail_closed, bool):
            raise TypeError(
                f"fail_closed must be a bool, got {type(fail_closed).__name__}"
            )
        if risk_engine is not None and not isinstance(risk_engine, RiskEngine):
            raise TypeError(
                f"risk_engine must be a RiskEngine or None, got {type(risk_engine).__name__}"
            )
        if isinstance(items, (str, bytes)):
            raise TypeError(
                "items must be an iterable of SimulationResult or (SimulationResult, ScenarioConfig)"
            )
        try:
            iterator = iter(items)
        except TypeError as exc:
            raise TypeError(
                "items must be an iterable of SimulationResult or (SimulationResult, ScenarioConfig)"
            ) from exc

        engine = risk_engine if risk_engine is not None else RiskEngine()
        decisions: List[SafetyDecision] = []
        for item in iterator:
            if isinstance(item, SimulationResult):
                decisions.append(
                    self.evaluate_run(
                        item, None, risk_engine=engine, fail_closed=fail_closed
                    )
                )
            elif isinstance(item, tuple) and len(item) == 2:
                decisions.append(
                    self.evaluate_run(
                        item[0], item[1], risk_engine=engine, fail_closed=fail_closed
                    )
                )
            else:
                raise TypeError(
                    "Each batch item must be a SimulationResult or (SimulationResult, ScenarioConfig)"
                )
        return tuple(decisions)

    def _validate_assessment(
        self, assessment: RiskAssessment
    ) -> Tuple[float, bool]:
        if assessment is None:
            raise InsufficientAssessmentError(
                "RiskAssessment is None; cannot evaluate safety without assessment data."
            )
        if not isinstance(assessment, RiskAssessment):
            raise TypeError(
                f"assessment must be a RiskAssessment, got {type(assessment).__name__}"
            )
        if assessment.simulation_status == SimulationStatus.ERROR:
            raise InsufficientAssessmentError(
                f"Cannot evaluate safety for {assessment.scenario_id!r} "
                f"({assessment.controller_name!r}) with simulation_status=ERROR."
            )
        if assessment.formula != MASTER_FORMULA_STR:
            raise OracleValidationError(
                f"Unsupported RiskAssessment formula {assessment.formula!r}; "
                f"expected {MASTER_FORMULA_STR!r}."
            )

        expected_risk = RISK_SCORE_SCALE * (
            WEIGHT_SEVERITY * assessment.severity.score
            + WEIGHT_LIKELIHOOD * assessment.likelihood.score
            + WEIGHT_EXPOSURE * assessment.exposure.score
            + WEIGHT_PROPAGATION * assessment.propagation.score
        )
        if not math.isclose(
            assessment.risk_score,
            expected_risk,
            rel_tol=1e-9,
            abs_tol=_CONSISTENCY_TOLERANCE,
        ):
            raise OracleValidationError(
                f"RiskAssessment.risk_score ({assessment.risk_score:.12g}) is inconsistent "
                f"with Phase 7 formula result ({expected_risk:.12g})."
            )

        summary = assessment.summary
        if not isinstance(summary, TelemetrySummary):
            raise OracleValidationError("RiskAssessment.summary must be a TelemetrySummary")
        if (
            isinstance(summary.sample_count, bool)
            or not isinstance(summary.sample_count, int)
            or summary.sample_count < self._config.min_samples
        ):
            raise InsufficientAssessmentError(
                f"Assessment sample_count ({summary.sample_count!r}) is below required "
                f"minimum {self._config.min_samples}."
            )

        duration_s = require_non_negative_number("summary.duration_s", summary.duration_s)
        if duration_s <= 0.0:
            raise InsufficientAssessmentError(
                f"Assessment duration_s must be > 0, got {duration_s}"
            )
        lane_width_m = require_finite_number("summary.lane_width_m", summary.lane_width_m)
        if lane_width_m <= 0.0:
            raise OracleValidationError(
                f"summary.lane_width_m must be > 0, got {lane_width_m}"
            )
        offroad_limit_m = require_finite_number(
            "summary.offroad_limit_m", summary.offroad_limit_m
        )
        if offroad_limit_m < lane_width_m / 2.0:
            raise OracleValidationError(
                f"summary.offroad_limit_m ({offroad_limit_m}) cannot be less than half lane width "
                f"({lane_width_m / 2.0})"
            )
        require_finite_number(
            "summary.max_abs_lateral_error_m", summary.max_abs_lateral_error_m
        )

        if assessment.likelihood.factor != FactorName.LIKELIHOOD:
            raise OracleValidationError("assessment.likelihood must have FactorName.LIKELIHOOD")
        if assessment.exposure.factor != FactorName.EXPOSURE:
            raise OracleValidationError("assessment.exposure must have FactorName.EXPOSURE")

        if "departure_fraction" not in assessment.likelihood.raw_metrics:
            raise InsufficientAssessmentError(
                "assessment.likelihood.raw_metrics is missing required key 'departure_fraction'."
            )
        departure_fraction = require_unit_interval(
            "likelihood.raw_metrics['departure_fraction']",
            assessment.likelihood.raw_metrics["departure_fraction"],
        )

        if "curvature_available" not in assessment.exposure.raw_metrics:
            raise InsufficientAssessmentError(
                "assessment.exposure.raw_metrics is missing required key 'curvature_available'."
            )
        curvature_flag = require_finite_number(
            "exposure.raw_metrics['curvature_available']",
            assessment.exposure.raw_metrics["curvature_available"],
        )
        if curvature_flag not in (0.0, 1.0):
            raise OracleValidationError(
                f"exposure.raw_metrics['curvature_available'] must be 0.0 or 1.0, got {curvature_flag}"
            )

        return departure_fraction, curvature_flag == 1.0

    def _build_fail_closed_decision(
        self, result: SimulationResult, exc: Exception
    ) -> SafetyDecision:
        scenario_id = (
            result.scenario_id.strip()
            if isinstance(result.scenario_id, str) and result.scenario_id.strip()
            else "<unknown>"
        )
        controller_name = (
            result.controller_name.strip()
            if isinstance(result.controller_name, str) and result.controller_name.strip()
            else "<unknown>"
        )
        source = (
            "SafetyOracle rejected assessment"
            if isinstance(exc, InsufficientAssessmentError)
            else "Phase 7 RiskEngine rejected telemetry"
        )
        failure_msg = (
            f"Fail-closed BLOCK_RELEASE: {source} with "
            f"{type(exc).__name__}: {exc}"
        )
        rule = RuleEvaluation(
            rule_id="INSUFFICIENT_OR_INVALID_TELEMETRY",
            description="Valid, sufficient telemetry assessment is required to pass",
            target_outcome=SafetyOutcome.BLOCK_RELEASE,
            triggered=True,
            actual_value=None,
            threshold=None,
            rationale=failure_msg,
        )
        explanation = (
            f"Scenario {scenario_id!r} ({controller_name}, "
            f"status={result.simulation_status.value}): decision=BLOCK_RELEASE "
            f"(data_sufficient=False). {failure_msg}"
        )
        return SafetyDecision(
            scenario_id=scenario_id,
            controller_name=controller_name,
            simulation_status=result.simulation_status,
            outcome=SafetyOutcome.BLOCK_RELEASE,
            data_sufficient=False,
            risk_score=None,
            factor_scores=None,
            triggered_rules=(rule,),
            rule_evaluations=(rule,),
            primary_reason=failure_msg,
            explanation=explanation,
            assumptions=self._config.prototype_assumptions(),
            assessment=None,
        )

    @staticmethod
    def _build_explanation(
        *,
        assessment: RiskAssessment,
        outcome: SafetyOutcome,
        triggered: Tuple[RuleEvaluation, ...],
        primary_reason: str,
    ) -> str:
        factors = (
            assessment.severity,
            assessment.likelihood,
            assessment.exposure,
            assessment.propagation,
        )
        dominant = max(factors, key=lambda f: f.weighted_contribution)
        header = (
            f"Scenario {assessment.scenario_id!r} ({assessment.controller_name}, "
            f"status={assessment.simulation_status.value}): decision={outcome.value}, "
            f"R={assessment.risk_score:.2f}/100 "
            f"[S={assessment.s:.3f}, L={assessment.l:.3f}, E={assessment.e:.3f}, P={assessment.p:.3f}], "
            f"primary risk driver={dominant.name} ({dominant.factor.value})."
        )
        if not triggered:
            return f"{header} {primary_reason}"
        rule_ids = ", ".join(r.rule_id for r in triggered)
        return f"{header} Triggered rules ({len(triggered)}): [{rule_ids}]. Primary reason: {primary_reason}"


def evaluate_safety(
    assessment: RiskAssessment,
    *,
    config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
) -> SafetyDecision:
    """Convenience function to evaluate a Phase 7 ``RiskAssessment`` with the Safety Oracle."""
    return SafetyOracle(config=config).evaluate(assessment)


def evaluate_run_safety(
    result: SimulationResult,
    scenario: Optional[ScenarioConfig] = None,
    *,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    risk_engine: Optional[RiskEngine] = None,
    fail_closed: bool = True,
) -> SafetyDecision:
    """Convenience function to evaluate a ``SimulationResult`` via Phase 7 and the Safety Oracle."""
    return SafetyOracle(config=oracle_config).evaluate_run(
        result,
        scenario,
        risk_engine=risk_engine,
        fail_closed=fail_closed,
    )
