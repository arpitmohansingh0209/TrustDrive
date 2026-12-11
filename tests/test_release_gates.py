"""Comprehensive tests for Phase 10 batch release gates (`release/`)."""

import json
import math
from pathlib import Path
import subprocess
import sys

import pytest

from analysis.risk_config import (
    WEIGHT_EXPOSURE,
    WEIGHT_LIKELIHOOD,
    WEIGHT_PROPAGATION,
    WEIGHT_SEVERITY,
)
from analysis.risk_models import (
    FactorBreakdown,
    FactorName,
    RiskAssessment,
    TelemetrySummary,
)
from comparison import (
    ComparisonConfig,
    ComparisonRunner,
    ComparisonWinner,
    ControllerComparator,
    ControllerRunEvaluation,
    ExecutionConditions,
    RunMetrics,
    ScenarioComparison,
    compare_scenario,
    compare_scenarios,
    compute_condition_fingerprint,
)
from controller import Controller
from faults import FaultActivation, FaultInjectionConfig, MissingDataFault, SensorBiasFault
from release import (
    DEFAULT_RELEASE_CONFIG,
    RELEASE_SCHEMA_VERSION,
    CoverageSummary,
    GateRuleResult,
    RegressionFinding,
    ReleaseDecision,
    ReleaseGateConfig,
    ReleaseGateEvaluator,
    ReleaseOutcome,
    ReleaseValidationError,
    ScenarioGateReport,
    default_release_path,
    default_releases_dir,
    evaluate_release_gates,
    release_decision_to_json,
    save_release_json,
)
from scenarios import get_preset, get_presets
from utils.config import SimulationConfig
from utils.data_models import Observation, SimulationStatus
from validation import (
    DEFAULT_ORACLE_CONFIG,
    RuleEvaluation,
    SafetyDecision,
    SafetyOracleConfig,
    SafetyOutcome,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHORT = SimulationConfig(duration_s=5.0)


class _CrashingController(Controller):
    def __init__(self, fail_step: int = 0, name: str = "crash_ctrl") -> None:
        self._fail_step = fail_step
        self._name = name
        self._step = 0

    @property
    def name(self) -> str:
        return self._name

    def reset(self) -> None:
        self._step = 0

    def steer(self, observation: Observation, speed_mps: float) -> float:
        if self._step >= self._fail_step:
            return float("nan")
        self._step += 1
        return 0.0


class _DelayedOffroadController(Controller):
    """Leaves the road later than _ImmediateOffroadController so it wins comparison yet fails safety."""

    def __init__(self, steer_after_step: int = 40, name: str = "delayed_fail") -> None:
        self._after = steer_after_step
        self._name = name
        self._step = 0

    @property
    def name(self) -> str:
        return self._name

    def reset(self) -> None:
        self._step = 0

    def steer(self, observation: Observation, speed_mps: float) -> float:
        self._step += 1
        return 0.40 if self._step > self._after else 0.0


def _make_eval(
    *,
    role: str,
    scenario_id: str = "SC_SYN",
    status: SimulationStatus = SimulationStatus.COMPLETED,
    duration_s: float = 10.0,
    completion_fraction: float = 1.0,
    risk_score: float = 12.0,
    s_score: float | None = None,
    l_score: float = 0.05,
    e_score: float = 0.20,
    p_score: float = 0.05,
    rms_lat_m: float = 0.05,
    max_lat_m: float = 0.15,
    final_lat_m: float = 0.02,
    rms_head_rad: float = 0.01,
    max_head_rad: float = 0.02,
    final_head_rad: float = 0.005,
    departure_frac: float = 0.0,
    rms_steer_rate: float = 0.02,
    steer_sat_frac: float = 0.0,
    post_fault_lat: float | None = None,
    fault_activated: bool = False,
    first_fault_time: float | None = None,
    outcome: SafetyOutcome = SafetyOutcome.PASS,
    data_sufficient: bool = True,
) -> ControllerRunEvaluation:
    if not data_sufficient:
        decision = SafetyDecision(
            scenario_id=scenario_id,
            controller_name=f"{role}_ctrl",
            simulation_status=status,
            outcome=SafetyOutcome.BLOCK_RELEASE,
            data_sufficient=False,
            risk_score=None,
            factor_scores=None,
            triggered_rules=(
                RuleEvaluation(
                    rule_id="INSUFFICIENT_OR_INVALID_TELEMETRY",
                    description="Invalid telemetry",
                    target_outcome=SafetyOutcome.BLOCK_RELEASE,
                    triggered=True,
                    actual_value=None,
                    threshold=None,
                    rationale="Synthetic invalid telemetry.",
                ),
            ),
            rule_evaluations=(
                RuleEvaluation(
                    rule_id="INSUFFICIENT_OR_INVALID_TELEMETRY",
                    description="Invalid telemetry",
                    target_outcome=SafetyOutcome.BLOCK_RELEASE,
                    triggered=True,
                    actual_value=None,
                    threshold=None,
                    rationale="Synthetic invalid telemetry.",
                ),
            ),
            primary_reason="Invalid telemetry.",
            explanation="Synthetic invalid telemetry BLOCK_RELEASE.",
            assumptions=("Synthetic assumption.",),
            assessment=None,
        )
        metrics = RunMetrics(
            simulation_status=status,
            sample_count=10,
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
            fault_columns_present=True,
            fault_active_fraction=None,
            sensor_invalid_fraction=None,
            post_fault_max_abs_lateral_error_m=None,
            fault_activated=None,
            first_fault_activation_time_s=None,
            risk_score=None,
            factor_scores=None,
            oracle_outcome=SafetyOutcome.BLOCK_RELEASE,
            triggered_rule_ids=("INSUFFICIENT_OR_INVALID_TELEMETRY",),
        )
        return ControllerRunEvaluation(
            role=role,
            controller_name=f"{role}_ctrl",
            controller_config={"name": f"{role}_ctrl"},
            metrics=metrics,
            risk_assessment=None,
            safety_decision=decision,
            failure_reason="Synthetic invalid/errored run",
        )

    if s_score is None:
        s_score = (risk_score / 100.0 - 0.25 * l_score - 0.15 * e_score - 0.20 * p_score) / 0.40
    else:
        risk_score = 100.0 * (0.40 * s_score + 0.25 * l_score + 0.15 * e_score + 0.20 * p_score)

    factor_scores = {"S": s_score, "L": l_score, "E": e_score, "P": p_score}
    summary = TelemetrySummary(
        sample_count=501,
        duration_s=duration_s,
        distance_m=150.0,
        mean_speed_mps=15.0,
        lane_width_m=3.5,
        offroad_limit_m=2.25,
        curvature_1pm=0.01,
        max_abs_lateral_error_m=max_lat_m,
        rms_lateral_error_m=rms_lat_m,
        max_abs_heading_error_rad=max_head_rad,
        rms_steering_rate_rps=rms_steer_rate,
        fault_columns_present=True,
        fault_active_fraction=0.2 if fault_activated else 0.0,
        sensor_invalid_fraction=0.0,
        used_scenario_config=True,
    )
    assessment = RiskAssessment(
        scenario_id=scenario_id,
        controller_name=f"{role}_ctrl",
        simulation_status=status,
        risk_score=risk_score,
        severity=FactorBreakdown(
            factor=FactorName.SEVERITY,
            name="Severity",
            score=s_score,
            weight=WEIGHT_SEVERITY,
            weighted_contribution=100.0 * WEIGHT_SEVERITY * s_score,
            components={"lateral_excursion": s_score},
            raw_metrics={"max_abs_lateral_error_m": max_lat_m},
            rationale="Synthetic severity.",
        ),
        likelihood=FactorBreakdown(
            factor=FactorName.LIKELIHOOD,
            name="Likelihood",
            score=l_score,
            weight=WEIGHT_LIKELIHOOD,
            weighted_contribution=100.0 * WEIGHT_LIKELIHOOD * l_score,
            components={"rms_lateral_ratio": l_score},
            raw_metrics={"departure_fraction": departure_frac},
            rationale="Synthetic likelihood.",
        ),
        exposure=FactorBreakdown(
            factor=FactorName.EXPOSURE,
            name="Exposure",
            score=e_score,
            weight=WEIGHT_EXPOSURE,
            weighted_contribution=100.0 * WEIGHT_EXPOSURE * e_score,
            components={"speed_demand": e_score},
            raw_metrics={"curvature_available": 1.0},
            rationale="Synthetic exposure.",
        ),
        propagation=FactorBreakdown(
            factor=FactorName.PROPAGATION,
            name="Propagation",
            score=p_score,
            weight=WEIGHT_PROPAGATION,
            weighted_contribution=100.0 * WEIGHT_PROPAGATION * p_score,
            components={"control_instability": p_score},
            raw_metrics={
                "fault_or_invalid_fraction": 0.2 if fault_activated else 0.0,
                "peak_post_lateral_error_m": post_fault_lat if post_fault_lat is not None else max_lat_m,
            },
            rationale="Synthetic propagation.",
        ),
        summary=summary,
        assumptions=("Synthetic risk assumption.",),
        explanation="Synthetic risk assessment.",
    )
    rules: tuple[RuleEvaluation, ...] = ()
    if outcome != SafetyOutcome.PASS:
        rules = (
            RuleEvaluation(
                rule_id="SYNTHETIC_ORACLE_RULE",
                description="Synthetic rule",
                target_outcome=outcome,
                triggered=True,
                actual_value=risk_score,
                threshold=25.0 if outcome == SafetyOutcome.REVIEW_REQUIRED else 60.0,
                rationale="Synthetic oracle trigger.",
            ),
        )
    decision = SafetyDecision(
        scenario_id=scenario_id,
        controller_name=f"{role}_ctrl",
        simulation_status=status,
        outcome=outcome,
        data_sufficient=True,
        risk_score=risk_score,
        factor_scores=factor_scores,
        triggered_rules=rules,
        rule_evaluations=rules,
        primary_reason="Synthetic oracle decision.",
        explanation="Synthetic oracle decision explanation.",
        assumptions=("Synthetic oracle assumption.",),
        assessment=assessment,
    )
    metrics = RunMetrics(
        simulation_status=status,
        sample_count=501,
        duration_s=duration_s,
        completion_fraction=completion_fraction,
        distance_m=150.0,
        data_sufficient=True,
        max_abs_lateral_error_m=max_lat_m,
        rms_lateral_error_m=rms_lat_m,
        final_abs_lateral_error_m=final_lat_m,
        max_abs_heading_error_rad=max_head_rad,
        rms_heading_error_rad=rms_head_rad,
        final_abs_heading_error_rad=final_head_rad,
        lane_departure_fraction=departure_frac,
        warning_zone_fraction=0.0,
        min_lane_margin_m=1.75 - max_lat_m,
        min_offroad_margin_m=2.25 - max_lat_m,
        max_abs_steering_rad=0.10,
        rms_steering_rad=0.05,
        rms_steering_rate_rps=rms_steer_rate,
        steering_saturation_fraction=steer_sat_frac,
        fault_columns_present=True,
        fault_active_fraction=0.2 if fault_activated else 0.0,
        sensor_invalid_fraction=0.0,
        post_fault_max_abs_lateral_error_m=post_fault_lat,
        fault_activated=fault_activated,
        first_fault_activation_time_s=first_fault_time,
        risk_score=risk_score,
        factor_scores=factor_scores,
        oracle_outcome=outcome,
        triggered_rule_ids=tuple(r.rule_id for r in rules),
    )
    return ControllerRunEvaluation(
        role=role,
        controller_name=f"{role}_ctrl",
        controller_config={"name": f"{role}_ctrl"},
        metrics=metrics,
        risk_assessment=assessment,
        safety_decision=decision,
    )


def _synth_conditions(scenario_id: str = "SC_SYN", duration_s: float = 10.0) -> ExecutionConditions:
    return ExecutionConditions(
        scenario_id=scenario_id,
        road_type="curved",
        speed_mps=15.0,
        lane_width_m=3.5,
        curvature_1pm=0.01,
        initial_lateral_position_m=0.0,
        initial_heading_rad=0.0,
        time_step_s=0.02,
        duration_s=duration_s,
        num_steps=int(round(duration_s / 0.02)),
        wheelbase_m=2.7,
        max_steering_angle_rad=0.5,
        offroad_margin_m=0.5,
        random_seed=42,
        faults_configured=True,
        faults_enabled_for_scenario=True,
        fault_profile_name="synthetic",
        fault_specs=(),
        condition_fingerprint=compute_condition_fingerprint({"scenario_id": scenario_id}),
    )


def _compare_pair(
    base_eval: ControllerRunEvaluation,
    cand_eval: ControllerRunEvaluation,
    *,
    scenario_id: str = "SC_SYN",
    duration_s: float = 10.0,
    strict_conditions: bool = True,
) -> ScenarioComparison:
    comp_cfg = ComparisonConfig(require_identical_conditions=strict_conditions)
    comparator = ControllerComparator(
        config=comp_cfg,
        sim_config=SimulationConfig(duration_s=duration_s),
    )
    return comparator.compare_evaluations(
        base_eval, cand_eval, _synth_conditions(scenario_id=scenario_id, duration_s=duration_s)
    )


# ---- 1. Config & Model Validation -------------------------------------------


def test_release_config_and_paths_validation():
    cfg = DEFAULT_RELEASE_CONFIG
    assert cfg.max_risk_regression_review_pts == 0.5
    assert cfg.min_coverage_ratio == 1.0
    assert default_releases_dir() == PROJECT_ROOT / "data" / "releases"
    assert default_release_path("v1.0 / gate").name == "v1_0_gate.json"

    with pytest.raises(ValueError):
        ReleaseGateConfig(min_valid_scenarios=0)
    with pytest.raises(TypeError):
        ReleaseGateConfig(min_valid_scenarios=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ReleaseGateConfig(min_coverage_ratio=0.0)
    with pytest.raises(ValueError):
        ReleaseGateConfig(min_coverage_ratio=0.8, block_below_coverage_ratio=0.8)
    with pytest.raises(ValueError):
        ReleaseGateConfig(max_risk_regression_review_pts=5.0, max_risk_regression_block_pts=5.0)
    with pytest.raises(ValueError):
        ReleaseGateConfig(max_risk_regression_block_pts=105.0)
    with pytest.raises(ValueError):
        ReleaseGateConfig(max_lateral_regression_review_m=math.nan)
    with pytest.raises(TypeError):
        ReleaseGateConfig(block_on_duplicate_scenarios="yes")  # type: ignore[arg-type]


def test_model_invariants_and_non_finite_rejection():
    with pytest.raises(ReleaseValidationError, match="REVIEW_REQUIRED or BLOCK_RELEASE"):
        GateRuleResult(
            rule_id="R1",
            category="coverage",
            description="Bad target",
            target_outcome=ReleaseOutcome.PASS,
            triggered=False,
            actual_value=0.0,
            threshold=0.0,
            rationale="Invalid target.",
        )
    with pytest.raises(ValueError, match="finite"):
        GateRuleResult(
            rule_id="R1",
            category="coverage",
            description="Non-finite",
            target_outcome=ReleaseOutcome.BLOCK_RELEASE,
            triggered=True,
            actual_value=float("nan"),
            threshold=1.0,
            rationale="Bad float.",
        )
    with pytest.raises(ReleaseValidationError, match="gate_outcome"):
        RegressionFinding(
            scenario_id="S1",
            domain="risk_score",
            metric_name="risk_score",
            unit="pts",
            status="improvement",
            baseline_value=10.0,
            candidate_value=8.0,
            delta=-2.0,
            gate_outcome=ReleaseOutcome.REVIEW_REQUIRED,
            summary="Inconsistent improvement with REVIEW_REQUIRED.",
        )
    with pytest.raises(ReleaseValidationError, match="exceed"):
        CoverageSummary(
            expected_scenario_count=2,
            total_submitted_comparisons=1,
            unique_scenario_count=1,
            valid_comparison_count=2,
            valid_candidate_count=1,
            invalid_comparison_count=0,
            coverage_ratio=0.5,
            candidate_coverage_ratio=0.5,
            missing_mandatory_scenario_ids=(),
            missing_optional_scenario_ids=(),
            duplicate_scenario_ids=(),
            invalid_scenario_ids=(),
        )

    # Non-iterable / bad item types fail loud
    with pytest.raises(TypeError):
        evaluate_release_gates("not_a_batch")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        evaluate_release_gates([123])  # type: ignore[list-item]
    with pytest.raises(ReleaseValidationError, match="empty"):
        evaluate_release_gates([], expected_scenario_ids=[])
    with pytest.raises(ReleaseValidationError, match="Duplicate"):
        evaluate_release_gates([], expected_scenario_ids=["S1", "S1"])


# ---- 2. Absolute Safety & Precedence Edge Cases -----------------------------


def test_empty_batch_always_blocks_never_passes():
    dec = evaluate_release_gates([])
    assert dec.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert dec.blocked is True
    assert dec.passed is False
    assert "COV_EMPTY_BATCH" in dec.triggered_rule_ids
    assert "COV_MIN_VALID_SCENARIOS" in dec.triggered_rule_ids

    dec_exp = evaluate_release_gates([], expected_scenario_ids=["S1", "S2"])
    assert dec_exp.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert "COV_MISSING_MANDATORY_SCENARIO" in dec_exp.triggered_rule_ids
    assert dec_exp.coverage.missing_mandatory_scenario_ids == ("S1", "S2")


def test_candidate_wins_comparison_but_fails_absolute_safety_blocks_release():
    # Real Phase 9 run: Candidate survives slightly longer under indefinite NaN dropout
    # so winner == CANDIDATE, yet BOTH receive BLOCK_RELEASE -> release gate MUST BLOCK_RELEASE.
    s4 = get_preset("S4")
    nan_fault = FaultInjectionConfig(
        faults=(MissingDataFault(fill_mode="nan", start_time_s=2.0, duration_s=None),)
    )
    comp = compare_scenario(s4, faults=nan_fault)
    assert comp.winner == ComparisonWinner.CANDIDATE
    assert comp.both_blocked is True

    dec = evaluate_release_gates([comp])
    assert dec.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert dec.blocking_scenario_ids == ("S4",)
    assert "ABS_CAND_EARLY_TERMINATION" in dec.triggered_rule_ids
    assert "ABS_CAND_ORACLE_BLOCK" in dec.triggered_rule_ids

    # Also test Candidate failing absolute oracle while Baseline had ERROR (Candidate still blocked!)
    comp_base_err = compare_scenario(
        s4,
        sim_config=SHORT,
        baseline_controller=_CrashingController(fail_step=0),
        candidate_controller=_DelayedOffroadController(steer_after_step=40),
    )
    assert comp_base_err.winner == ComparisonWinner.CANDIDATE
    dec2 = evaluate_release_gates([comp_base_err])
    assert dec2.outcome == ReleaseOutcome.BLOCK_RELEASE

    # Defense-in-depth: upstream Comparison built with lax OracleConfig cannot sneak PASS past ReleaseGateEvaluator
    lax_oracle = SafetyOracleConfig(pass_max_risk_score=90.0, block_min_risk_score=95.0)
    comp_lax = ComparisonRunner(oracle_config=lax_oracle).compare_scenario(
        s4,
        faults=FaultInjectionConfig(faults=(SensorBiasFault(lateral_bias_m=0.85),)),
    )
    assert comp_lax.candidate.safety_decision.outcome == SafetyOutcome.PASS
    dec_reverified = evaluate_release_gates([comp_lax], oracle_config=DEFAULT_ORACLE_CONFIG)
    assert dec_reverified.outcome != ReleaseOutcome.PASS
    assert "ABS_CAND_ORACLE_REVIEW" in dec_reverified.triggered_rule_ids
    oracle_rev_rule = next(
        r for r in dec_reverified.triggered_rules if r.rule_id == "ABS_CAND_ORACLE_REVIEW"
    )
    assert "RISK_SCORE_REVIEW" in oracle_rev_rule.rationale
    with pytest.raises(TypeError):
        dec_reverified.outcome_counts["PASS"] = 99  # type: ignore[index]


def test_error_and_early_termination_handling():
    s4 = get_preset("S4")

    # 1. Candidate mid-run ERROR -> BLOCK_RELEASE
    comp_cand_err = compare_scenario(
        s4, sim_config=SHORT, candidate_controller=_CrashingController(fail_step=25)
    )
    dec_ce = evaluate_release_gates([comp_cand_err])
    assert dec_ce.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert "ABS_CAND_DATA_SUFFICIENT" in dec_ce.triggered_rule_ids
    assert "ABS_CAND_SIM_ERROR" in dec_ce.triggered_rule_ids

    # 2. Baseline ERROR + Candidate PASS -> Candidate is valid, yet missing baseline evidence triggers REVIEW_REQUIRED
    comp_base_err = compare_scenario(
        s4, sim_config=SHORT, baseline_controller=_CrashingController(fail_step=15)
    )
    dec_be = evaluate_release_gates([comp_base_err])
    assert dec_be.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_BASELINE_EVIDENCE_INCONCLUSIVE" in dec_be.triggered_rule_ids
    assert "COV_EVIDENCE_INCOMPLETE_REVIEW" in dec_be.triggered_rule_ids

    # 3. Both ERROR -> BLOCK_RELEASE
    comp_both_err = compare_scenario(
        s4,
        sim_config=SHORT,
        baseline_controller=_CrashingController(fail_step=0),
        candidate_controller=_CrashingController(fail_step=0),
    )
    dec_be2 = evaluate_release_gates([comp_both_err])
    assert dec_be2.outcome == ReleaseOutcome.BLOCK_RELEASE

    # 4. Indefinite NaN fault -> both TERMINATED_EARLY + exposure_comparable=False -> BLOCK_RELEASE
    nan_fault = FaultInjectionConfig(
        faults=(MissingDataFault(fill_mode="nan", start_time_s=2.0, duration_s=None),)
    )
    comp_nan = compare_scenario(s4, faults=nan_fault)
    dec_nan = evaluate_release_gates([comp_nan])
    assert dec_nan.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert comp_nan.risk_and_oracle.exposure_comparable is False


def test_precedence_and_optional_vs_mandatory_scenarios():
    ev_pass_b = _make_eval(role="baseline", scenario_id="S_PASS", risk_score=10.0)
    ev_pass_c = _make_eval(role="candidate", scenario_id="S_PASS", risk_score=9.5)
    c_pass = _compare_pair(ev_pass_b, ev_pass_c, scenario_id="S_PASS")

    ev_rev_b = _make_eval(role="baseline", scenario_id="S_REV", risk_score=23.5, outcome=SafetyOutcome.PASS)
    ev_rev_c = _make_eval(
        role="candidate", scenario_id="S_REV", risk_score=25.5, outcome=SafetyOutcome.REVIEW_REQUIRED
    )
    c_rev = _compare_pair(ev_rev_b, ev_rev_c, scenario_id="S_REV")

    ev_blk_b = _make_eval(role="baseline", scenario_id="S_BLK", risk_score=15.0, outcome=SafetyOutcome.PASS)
    ev_blk_c = _make_eval(
        role="candidate",
        scenario_id="S_BLK",
        status=SimulationStatus.TERMINATED_EARLY,
        duration_s=4.0,
        completion_fraction=0.4,
        s_score=0.90,
        l_score=0.90,
        p_score=0.80,
        outcome=SafetyOutcome.BLOCK_RELEASE,
    )
    c_blk = _compare_pair(ev_blk_b, ev_blk_c, scenario_id="S_BLK")

    # PASS + REVIEW_REQUIRED -> REVIEW_REQUIRED
    dec_rev = evaluate_release_gates([c_pass, c_rev])
    assert dec_rev.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert dec_rev.review_scenario_ids == ("S_REV",)

    # PASS + REVIEW_REQUIRED + mandatory BLOCK_RELEASE -> BLOCK_RELEASE (individual scenario preserved)
    dec_blk = evaluate_release_gates([c_pass, c_rev, c_blk])
    assert dec_blk.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert dec_blk.blocking_scenario_ids == ("S_BLK",)
    assert dec_blk.outcome_counts == {"PASS": 1, "REVIEW_REQUIRED": 1, "BLOCK_RELEASE": 1}

    # Optional scenario BLOCK_RELEASE escalates to REVIEW_REQUIRED (never silent PASS)
    dec_opt = evaluate_release_gates([c_pass, c_blk], optional_scenario_ids=["S_BLK"])
    assert dec_opt.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert dec_opt.scenario_reports[1].mandatory is False
    assert dec_opt.scenario_reports[1].scenario_outcome == ReleaseOutcome.BLOCK_RELEASE


# ---- 3. Individual Regression Gates & Regression Masking Prevention ---------


def test_every_regression_gate_detects_degradation_even_when_total_risk_improves():
    # Candidate improves overall risk R (18.0 -> 15.0) while significantly regressing lateral RMS (+0.08 m)
    # and steering saturation (+0.05) -> MUST NOT hide behind total risk improvement!
    base_good_track = _make_eval(
        role="baseline",
        scenario_id="MASK_LAT",
        risk_score=18.0,
        rms_lat_m=0.05,
        steer_sat_frac=0.0,
    )
    cand_bad_lat = _make_eval(
        role="candidate",
        scenario_id="MASK_LAT",
        s_score=0.05,
        l_score=0.04,
        p_score=0.05,
        rms_lat_m=0.14,  # +0.09 m > 0.05 m review
        steer_sat_frac=0.03,  # +0.03 > 0.02 review
        outcome=SafetyOutcome.PASS,
    )
    comp_masked = _compare_pair(base_good_track, cand_bad_lat, scenario_id="MASK_LAT")
    assert comp_masked.candidate.metrics.risk_score < comp_masked.baseline.metrics.risk_score
    assert comp_masked.winner == ComparisonWinner.CANDIDATE

    dec_masked = evaluate_release_gates([comp_masked])
    assert dec_masked.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_LATERAL_REVIEW" in dec_masked.triggered_rule_ids
    assert "REG_STEERING_SATURATION_REVIEW" in dec_masked.triggered_rule_ids

    # Test severe regression -> BLOCK_RELEASE for each remaining domain:
    cases = [
        (
            "RISK_BLK",
            dict(s_score=0.15, l_score=0.10, p_score=0.10),
            dict(s_score=0.30, l_score=0.10, p_score=0.10),  # +6.0 risk pts >= 5.0; +0.15 S >= 0.10
            {"REG_RISK_SCORE_BLOCK", "REG_SEVERITY_FACTOR_BLOCK"},
        ),
        (
            "LIK_BLK",
            dict(s_score=0.05, l_score=0.05, p_score=0.05),
            dict(s_score=0.05, l_score=0.18, p_score=0.05),  # +0.13 L >= 0.10
            {"REG_LIKELIHOOD_FACTOR_BLOCK"},
        ),
        (
            "PROP_BLK",
            dict(s_score=0.05, l_score=0.05, p_score=0.05),
            dict(s_score=0.05, l_score=0.05, p_score=0.18),  # +0.13 P >= 0.10
            {"REG_PROPAGATION_FACTOR_BLOCK"},
        ),
        (
            "HEAD_BLK",
            dict(rms_head_rad=0.01),
            dict(rms_head_rad=0.07),  # +0.06 rad >= 0.05
            {"REG_HEADING_BLOCK"},
        ),
        (
            "STEER_BLK",
            dict(rms_steer_rate=0.02),
            dict(rms_steer_rate=0.15),  # +0.13 rad/s >= 0.10
            {"REG_STEERING_RATE_BLOCK"},
        ),
        (
            "DEP_BLK",
            dict(departure_frac=0.0),
            dict(departure_frac=0.06, outcome=SafetyOutcome.REVIEW_REQUIRED),  # +0.06 >= 0.05
            {"REG_LANE_DEPARTURE_BLOCK"},
        ),
        (
            "COMP_BLK",
            dict(duration_s=10.0, completion_fraction=1.0),
            dict(duration_s=8.5, completion_fraction=0.85),  # -0.15 drop >= 0.10
            {"REG_COMPLETION_BLOCK"},
        ),
        (
            "POSTFAULT_BLK",
            dict(fault_activated=True, first_fault_time=1.0, post_fault_lat=0.10),
            dict(fault_activated=True, first_fault_time=1.0, post_fault_lat=0.40),  # +0.30 >= 0.25
            {"REG_POST_FAULT_LATERAL_BLOCK"},
        ),
    ]
    for sc_id, b_kw, c_kw, expected_rules in cases:
        b_ev = _make_eval(role="baseline", scenario_id=sc_id, **b_kw)
        c_ev = _make_eval(role="candidate", scenario_id=sc_id, **c_kw)
        comp = _compare_pair(b_ev, c_ev, scenario_id=sc_id, strict_conditions=False)
        dec = evaluate_release_gates([comp])
        assert dec.outcome == ReleaseOutcome.BLOCK_RELEASE, f"Failed for {sc_id}"
        assert expected_rules.issubset(set(dec.triggered_rule_ids)), f"Missing rules for {sc_id}: {dec.triggered_rule_ids}"

    # Exposure E deviation when exposure_comparable=True & require_identical_conditions=False -> REVIEW_REQUIRED
    comp_exp = _compare_pair(
        _make_eval(role="baseline", scenario_id="EXP_DEV", e_score=0.20),
        _make_eval(role="candidate", scenario_id="EXP_DEV", e_score=0.30),
        scenario_id="EXP_DEV",
        strict_conditions=False,
    )
    dec_exp = evaluate_release_gates([comp_exp])
    assert dec_exp.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_EXPOSURE_INVARIANCE" in dec_exp.triggered_rule_ids

    # Candidate-only asymmetric state-triggered fault activation -> REG_FAULT_ACTIVATION_REGRESSION (REVIEW_REQUIRED)
    comp_fault_cand_only = _compare_pair(
        _make_eval(role="baseline", scenario_id="FAULT_ASYM", fault_activated=False, first_fault_time=None),
        _make_eval(role="candidate", scenario_id="FAULT_ASYM", fault_activated=True, first_fault_time=2.5),
        scenario_id="FAULT_ASYM",
        strict_conditions=False,
    )
    dec_fault_cand = evaluate_release_gates([comp_fault_cand_only])
    assert dec_fault_cand.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_FAULT_ACTIVATION_REGRESSION" in dec_fault_cand.triggered_rule_ids

    # Lane/offroad margin drops are tracked and gated in REG_LATERAL domain
    comp_margin = _compare_pair(
        _make_eval(role="baseline", scenario_id="MARGIN_DROP", max_lat_m=0.15),
        _make_eval(role="candidate", scenario_id="MARGIN_DROP", max_lat_m=0.25),
        scenario_id="MARGIN_DROP",
    )
    dec_margin = evaluate_release_gates([comp_margin])
    assert dec_margin.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_LATERAL_REVIEW" in dec_margin.triggered_rule_ids
    assert any(
        f.metric_name == "min_lane_margin_m" and f.status == "regression" and f.gate_outcome == ReleaseOutcome.REVIEW_REQUIRED
        for f in dec_margin.scenario_reports[0].regression_findings
    )
    assert any(
        f.metric_name == "min_offroad_margin_m" and f.status == "regression" and f.gate_outcome == ReleaseOutcome.REVIEW_REQUIRED
        for f in dec_margin.scenario_reports[0].regression_findings
    )


# ---- 4. Coverage Gates: Missing, Duplicate, Insufficient Coverage ------------


def test_coverage_gates_missing_duplicate_and_insufficient_ratio():
    s1 = compare_scenario(get_preset("S1"), sim_config=SHORT)
    s2 = compare_scenario(get_preset("S2"), sim_config=SHORT)
    s3 = compare_scenario(get_preset("S3"), sim_config=SHORT)

    # Duplicate scenario ID -> BLOCK_RELEASE and cannot inflate coverage_ratio to 1.0!
    dec_dup = evaluate_release_gates([s1, s1], expected_scenario_ids=["S1", "S2"])
    assert dec_dup.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert dec_dup.coverage.duplicate_scenario_ids == ("S1",)
    assert dec_dup.coverage.missing_mandatory_scenario_ids == ("S2",)
    assert dec_dup.coverage.coverage_ratio == pytest.approx(0.5)
    assert len(dec_dup.scenario_reports) == 2  # both preserved
    assert "COV_DUPLICATE_SCENARIO" in dec_dup.triggered_rule_ids
    assert "COV_MISSING_MANDATORY_SCENARIO" in dec_dup.triggered_rule_ids

    # Missing optional scenario -> REVIEW_REQUIRED (not BLOCK_RELEASE)
    dec_opt_miss = evaluate_release_gates(
        [s1, s2],
        expected_scenario_ids=["S1", "S2", "S3"],
        optional_scenario_ids=["S3"],
        config=ReleaseGateConfig(min_coverage_ratio=1.0, block_below_coverage_ratio=0.5),
    )
    assert dec_opt_miss.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "COV_MISSING_OPTIONAL_SCENARIO" in dec_opt_miss.triggered_rule_ids
    assert "COV_EVIDENCE_INCOMPLETE_REVIEW" in dec_opt_miss.triggered_rule_ids

    # Below min_valid_scenarios -> BLOCK_RELEASE
    dec_min_valid = evaluate_release_gates(
        [s1, s2], config=ReleaseGateConfig(min_valid_scenarios=3)
    )
    assert dec_min_valid.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert "COV_MIN_VALID_SCENARIOS" in dec_min_valid.triggered_rule_ids

    # Candidate valid coverage below block_below_coverage_ratio (e.g. 1/3 < 0.5) -> BLOCK_RELEASE
    s4_err = compare_scenario(
        get_preset("S4"), sim_config=SHORT, candidate_controller=_CrashingController(fail_step=0)
    )
    dec_low_cov = evaluate_release_gates(
        [s1, s4_err, s3],
        expected_scenario_ids=["S1", "S4", "S3", "S5"],
        optional_scenario_ids=["S4", "S5"],
        config=ReleaseGateConfig(min_coverage_ratio=0.9, block_below_coverage_ratio=0.6),
    )
    assert dec_low_cov.outcome == ReleaseOutcome.BLOCK_RELEASE
    assert "COV_CANDIDATE_COVERAGE_BLOCK" in dec_low_cov.triggered_rule_ids
    assert s3.scenario_id == "S3"


# ---- 5. Real Phase 9 Integration, Determinism, JSON, Isolation ---------------


def test_real_phase9_integration_determinism_and_json_serialization(tmp_path):
    presets = get_presets()
    batch = compare_scenarios(presets)

    # Clean S1-S6 presets: Candidate PASSES all 6 Oracle gates; S5 trade-off surfaced informatively
    dec1 = evaluate_release_gates(batch, expected_scenario_ids=["S1", "S2", "S3", "S4", "S5", "S6"])
    dec2 = evaluate_release_gates(batch, expected_scenario_ids=["S1", "S2", "S3", "S4", "S5", "S6"])
    assert dec1.schema_version == RELEASE_SCHEMA_VERSION
    assert dec1.outcome == ReleaseOutcome.PASS
    assert dec1.to_dict() == dec2.to_dict()

    # Tighter config catches S5's real +38.8% (+0.0128 rad/s) steering-rate trade-off as REVIEW_REQUIRED
    strict_steer_cfg = ReleaseGateConfig(max_steering_rate_regression_review_rps=0.01)
    dec_s5_review = evaluate_release_gates(
        batch,
        config=strict_steer_cfg,
        expected_scenario_ids=["S1", "S2", "S3", "S4", "S5", "S6"],
    )
    assert dec_s5_review.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert dec_s5_review.review_scenario_ids == ("S5",)

    # Real S4 + curvature bias exposes Candidate feedforward sensitivity (R +0.51 > 0.50 -> REVIEW_REQUIRED)
    curv_bias = FaultInjectionConfig(
        faults=(SensorBiasFault(curvature_bias_1pm=0.02, start_time_s=2.0, duration_s=5.0),)
    )
    comp_curv = compare_scenario(get_preset("S4"), faults=curv_bias)
    dec_curv = evaluate_release_gates([comp_curv])
    assert dec_curv.outcome == ReleaseOutcome.REVIEW_REQUIRED
    assert "REG_RISK_SCORE_REVIEW" in dec_curv.triggered_rule_ids

    # Real S4 + state-triggered fault where Candidate avoids activation: PASS with improvement finding
    state_fault = FaultInjectionConfig(
        faults=(
            SensorBiasFault(
                lateral_bias_m=0.40,
                activation=FaultActivation.when_abs_lateral_error_ge(
                    0.18, min_time_s=0.5, duration_s=3.0
                ),
            ),
        )
    )
    comp_state = compare_scenario(get_preset("S4"), faults=state_fault)
    dec_state = evaluate_release_gates([comp_state])
    assert dec_state.outcome == ReleaseOutcome.PASS
    assert any(
        f.metric_name == "fault_activated" and f.status == "improvement"
        for f in dec_state.scenario_reports[0].regression_findings
    )

    # JSON serialization (allow_nan=False) & file persistence with overwrite guard
    raw_json = release_decision_to_json(dec_curv)
    loaded = json.loads(raw_json)
    assert loaded["outcome"] == "REVIEW_REQUIRED"
    assert len(loaded["scenario_reports"]) == 1

    out_file = tmp_path / "gate_s4.json"
    saved = save_release_json(dec_curv, path=out_file)
    assert saved == out_file
    with pytest.raises(FileExistsError):
        save_release_json(dec_curv, path=out_file, overwrite=False)
    save_release_json(dec_curv, path=out_file, overwrite=True)

    default_saved = save_release_json(dec1, releases_dir=tmp_path)
    assert default_saved == tmp_path / "release_decision.json"


def test_release_package_isolation():
    code = (
        "import sys; "
        "import release; "
        "from release import ReleaseGateEvaluator, evaluate_release_gates, save_release_json; "
        "forbidden = ['simulator', 'controller', 'faults', 'scenarios', 'comparison.runner', 'pygame', 'streamlit']; "
        "loaded = [m for m in forbidden if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "assert not loaded, f'Forbidden modules imported by release: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
