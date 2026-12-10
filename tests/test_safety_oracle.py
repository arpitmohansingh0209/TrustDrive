"""Comprehensive unit and integration tests for Phase 8 Safety Oracle."""

import dataclasses
import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from analysis import (
    MASTER_FORMULA_STR,
    RISK_SCORE_SCALE,
    WEIGHT_EXPOSURE,
    WEIGHT_LIKELIHOOD,
    WEIGHT_PROPAGATION,
    WEIGHT_SEVERITY,
    FactorBreakdown,
    FactorName,
    InsufficientDataError,
    RiskAssessment,
    RiskEngine,
    RiskValidationError,
    TelemetrySummary,
    evaluate_risk,
)
from controller import BaselineLKAController, CandidateLKAController
from faults import (
    FaultInjectionConfig,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
)
from scenarios import get_preset, get_presets
from simulator import TELEMETRY_COLUMNS, run_simulation, save_result_csv
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus
from validation import (
    DEFAULT_ORACLE_CONFIG,
    InsufficientAssessmentError,
    OracleValidationError,
    RuleEvaluation,
    SafetyDecision,
    SafetyOracle,
    SafetyOracleConfig,
    SafetyOutcome,
    evaluate_run_safety,
    evaluate_safety,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHORT = SimulationConfig(duration_s=5.0)


def _make_assessment(
    *,
    scenario_id: str = "S_SYNTH",
    controller_name: str = "candidate_lka",
    simulation_status: SimulationStatus = SimulationStatus.COMPLETED,
    s: float = 0.0,
    l: float = 0.0,
    e: float = 0.1,
    p: float = 0.0,
    departure_fraction: float = 0.0,
    curvature_available: float = 1.0,
    sample_count: int = 100,
    duration_s: float = 10.0,
    lane_width_m: float = 3.5,
    offroad_limit_m: float = 2.25,
    max_abs_lat: float = 0.1,
    used_scenario_config: bool = True,
    include_departure_metric: bool = True,
    include_curvature_metric: bool = True,
) -> RiskAssessment:
    s_bd = FactorBreakdown(
        factor=FactorName.SEVERITY,
        name="Severity",
        score=s,
        weight=WEIGHT_SEVERITY,
        weighted_contribution=RISK_SCORE_SCALE * WEIGHT_SEVERITY * s,
        components={"lateral_excursion": s},
        raw_metrics={
            "max_abs_lateral_error_m": max_abs_lat,
            "offroad_limit_m": offroad_limit_m,
        },
        rationale="Synthetic severity.",
    )
    l_raw = {"rms_lateral_error_m": 0.05}
    if include_departure_metric:
        l_raw["departure_fraction"] = departure_fraction
    l_bd = FactorBreakdown(
        factor=FactorName.LIKELIHOOD,
        name="Likelihood",
        score=l,
        weight=WEIGHT_LIKELIHOOD,
        weighted_contribution=RISK_SCORE_SCALE * WEIGHT_LIKELIHOOD * l,
        components={"lane_departure": departure_fraction},
        raw_metrics=l_raw,
        rationale="Synthetic likelihood.",
    )
    e_raw = {"mean_speed_mps": 20.0}
    if include_curvature_metric:
        e_raw["curvature_available"] = curvature_available
    e_bd = FactorBreakdown(
        factor=FactorName.EXPOSURE,
        name="Exposure",
        score=e,
        weight=WEIGHT_EXPOSURE,
        weighted_contribution=RISK_SCORE_SCALE * WEIGHT_EXPOSURE * e,
        components={"speed_demand": e},
        raw_metrics=e_raw,
        rationale="Synthetic exposure.",
    )
    p_bd = FactorBreakdown(
        factor=FactorName.PROPAGATION,
        name="Propagation",
        score=p,
        weight=WEIGHT_PROPAGATION,
        weighted_contribution=RISK_SCORE_SCALE * WEIGHT_PROPAGATION * p,
        components={"fault_presence": p},
        raw_metrics={"fault_or_invalid_fraction": p, "error_growth_m": 0.0},
        rationale="Synthetic propagation.",
    )
    risk_score = RISK_SCORE_SCALE * (
        WEIGHT_SEVERITY * s
        + WEIGHT_LIKELIHOOD * l
        + WEIGHT_EXPOSURE * e
        + WEIGHT_PROPAGATION * p
    )
    summary = TelemetrySummary(
        sample_count=sample_count,
        duration_s=duration_s,
        distance_m=20.0 * duration_s,
        mean_speed_mps=20.0,
        lane_width_m=lane_width_m,
        offroad_limit_m=offroad_limit_m,
        curvature_1pm=0.0,
        max_abs_lateral_error_m=max_abs_lat,
        rms_lateral_error_m=0.05,
        max_abs_heading_error_rad=0.01,
        rms_steering_rate_rps=0.02,
        fault_columns_present=False,
        fault_active_fraction=0.0,
        sensor_invalid_fraction=0.0,
        used_scenario_config=used_scenario_config,
    )
    return RiskAssessment(
        scenario_id=scenario_id,
        controller_name=controller_name,
        simulation_status=simulation_status,
        risk_score=risk_score,
        severity=s_bd,
        likelihood=l_bd,
        exposure=e_bd,
        propagation=p_bd,
        summary=summary,
        assumptions=("Illustrative Phase 7 synthetic fixture.",),
        explanation="Synthetic assessment.",
        formula=MASTER_FORMULA_STR,
    )


# ---- 1. Configuration validation & immutability -----------------------------


def test_oracle_config_defaults_immutability_and_validation():
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_ORACLE_CONFIG.pass_max_risk_score = 30.0  # type: ignore[misc]

    assert DEFAULT_ORACLE_CONFIG.pass_max_risk_score == 25.0
    assert DEFAULT_ORACLE_CONFIG.block_min_risk_score == 60.0
    assert DEFAULT_ORACLE_CONFIG.min_samples == 2

    with pytest.raises(ValueError):
        SafetyOracleConfig(pass_max_risk_score=60.0, block_min_risk_score=60.0)
    with pytest.raises(ValueError):
        SafetyOracleConfig(pass_max_risk_score=101.0)
    with pytest.raises(ValueError):
        SafetyOracleConfig(review_min_severity=0.75, block_min_severity=0.70)
    with pytest.raises(ValueError):
        SafetyOracleConfig(review_min_likelihood=0.60, block_min_likelihood=0.60)
    with pytest.raises(ValueError):
        SafetyOracleConfig(review_min_propagation=0.80, block_min_propagation=0.60)
    with pytest.raises(ValueError):
        SafetyOracleConfig(max_pass_departure_fraction=0.20, block_min_departure_fraction=0.10)
    with pytest.raises(ValueError):
        SafetyOracleConfig(min_samples=1)
    with pytest.raises(TypeError):
        SafetyOracleConfig(min_samples=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        SafetyOracleConfig(block_on_terminated_early="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SafetyOracleConfig(min_pass_duration_s=-0.1)


# ---- 2. Explicit PASS, model invariants, and serialization ------------------


def test_explicit_pass_behavior_and_json_serialization():
    assessment = _make_assessment(s=0.05, l=0.02, e=0.20, p=0.01)
    d1 = evaluate_safety(assessment)
    d2 = evaluate_safety(assessment)

    assert d1 == d2
    assert d1.to_dict() == d2.to_dict()
    assert d1.outcome == SafetyOutcome.PASS
    assert d1.passed is True
    assert d1.needs_review is False
    assert d1.blocked is False
    assert d1.data_sufficient is True
    assert d1.triggered_rules == ()
    assert d1.triggered_rule_ids == ()
    assert len(d1.rule_evaluations) > 0
    assert all(not r.triggered for r in d1.rule_evaluations)
    assert all(r.effective_outcome == SafetyOutcome.PASS for r in d1.rule_evaluations)
    assert "passed" in d1.primary_reason.lower()
    assert d1.risk_score == pytest.approx(assessment.risk_score)
    assert d1.factor_scores == assessment.factor_scores

    payload = json.loads(json.dumps(d1.to_dict()))
    assert payload["outcome"] == "PASS"
    assert payload["data_sufficient"] is True
    assert payload["triggered_rules"] == []
    assert payload["assessment"]["scenario_id"] == "S_SYNTH"
    assert "prototype" in " ".join(payload["assumptions"]).lower()


def test_safety_decision_and_rule_evaluation_invariants():
    with pytest.raises(OracleValidationError, match="REVIEW_REQUIRED or BLOCK_RELEASE"):
        RuleEvaluation(
            rule_id="BAD",
            description="Invalid target outcome",
            target_outcome=SafetyOutcome.PASS,
            triggered=False,
            actual_value=0.0,
            threshold=1.0,
            rationale="Should fail.",
        )

    assessment = _make_assessment()
    clean_rule = RuleEvaluation(
        rule_id="R1",
        description="Check R",
        target_outcome=SafetyOutcome.REVIEW_REQUIRED,
        triggered=False,
        actual_value=assessment.risk_score,
        threshold=25.0,
        rationale="Within limit.",
    )
    fired_rule = RuleEvaluation(
        rule_id="R2",
        description="Check block",
        target_outcome=SafetyOutcome.BLOCK_RELEASE,
        triggered=True,
        actual_value=70.0,
        threshold=60.0,
        rationale="Exceeded limit.",
    )

    # Cannot pass when a rule triggered
    with pytest.raises(OracleValidationError, match="outcome"):
        SafetyDecision(
            scenario_id="S_SYNTH",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            outcome=SafetyOutcome.PASS,
            data_sufficient=True,
            risk_score=assessment.risk_score,
            factor_scores=assessment.factor_scores,
            triggered_rules=(fired_rule,),
            rule_evaluations=(clean_rule, fired_rule),
            primary_reason="Mismatch.",
            explanation="Mismatch.",
            assumptions=("Note.",),
            assessment=assessment,
        )

    # Cannot report REVIEW_REQUIRED when no rules triggered
    with pytest.raises(OracleValidationError, match="outcome"):
        SafetyDecision(
            scenario_id="S_SYNTH",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            outcome=SafetyOutcome.REVIEW_REQUIRED,
            data_sufficient=True,
            risk_score=assessment.risk_score,
            factor_scores=assessment.factor_scores,
            triggered_rules=(),
            rule_evaluations=(clean_rule,),
            primary_reason="Mismatch.",
            explanation="Mismatch.",
            assumptions=("Note.",),
            assessment=assessment,
        )

    # data_sufficient=False must force BLOCK_RELEASE, risk_score=None, assessment=None
    with pytest.raises(OracleValidationError, match="BLOCK_RELEASE"):
        SafetyDecision(
            scenario_id="S_SYNTH",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.ERROR,
            outcome=SafetyOutcome.REVIEW_REQUIRED,
            data_sufficient=False,
            risk_score=None,
            factor_scores=None,
            triggered_rules=(fired_rule,),
            rule_evaluations=(fired_rule,),
            primary_reason="Bad.",
            explanation="Bad.",
            assumptions=("Note.",),
            assessment=None,
        )
    with pytest.raises(OracleValidationError, match="risk_score must be None"):
        SafetyDecision(
            scenario_id="S_SYNTH",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.ERROR,
            outcome=SafetyOutcome.BLOCK_RELEASE,
            data_sufficient=False,
            risk_score=10.0,
            factor_scores=None,
            triggered_rules=(fired_rule,),
            rule_evaluations=(fired_rule,),
            primary_reason="Bad.",
            explanation="Bad.",
            assumptions=("Note.",),
            assessment=None,
        )

    # assumptions rejects bare str / bytes but accepts list / tuple
    for bad_assumptions in ("Single string note", b"bytes note"):
        with pytest.raises(TypeError, match="assumptions"):
            SafetyDecision(
                scenario_id="S_SYNTH",
                controller_name="candidate_lka",
                simulation_status=SimulationStatus.COMPLETED,
                outcome=SafetyOutcome.PASS,
                data_sufficient=True,
                risk_score=assessment.risk_score,
                factor_scores=assessment.factor_scores,
                triggered_rules=(),
                rule_evaluations=(clean_rule,),
                primary_reason="Passed.",
                explanation="Passed.",
                assumptions=bad_assumptions,  # type: ignore[arg-type]
                assessment=assessment,
            )

    list_decision = SafetyDecision(
        scenario_id="S_SYNTH",
        controller_name="candidate_lka",
        simulation_status=SimulationStatus.COMPLETED,
        outcome=SafetyOutcome.PASS,
        data_sufficient=True,
        risk_score=assessment.risk_score,
        factor_scores=assessment.factor_scores,
        triggered_rules=(),
        rule_evaluations=(clean_rule,),
        primary_reason="Passed.",
        explanation="Passed.",
        assumptions=["Note A", "Note B"],  # type: ignore[arg-type]
        assessment=assessment,
    )
    assert list_decision.assumptions == ("Note A", "Note B")


# ---- 3. Decision boundaries, factor overrides, and precedence ---------------


def test_risk_score_half_open_boundaries():
    # R = 15 * E; with S=L=P=0, E=1.0 -> R = 15.0 (PASS)
    # Set S=0.25, L=0.20, E=0.6666..., P=0.0 -> R = 10 + 5 + 10 = 25.0 (REVIEW)
    # Below 25.0: S=0.24, L=0.20, E=0.60, P=0.0 -> R = 9.6 + 5.0 + 9.0 = 23.6 < 25 -> PASS
    pass_case = _make_assessment(s=0.24, l=0.20, e=0.60, p=0.0)
    assert pass_case.risk_score < 25.0
    assert evaluate_safety(pass_case).outcome == SafetyOutcome.PASS

    # Exact review boundary R == 25.0 (keep S < 0.35, L < 0.25, P < 0.25)
    # 0.40*0.30 + 0.25*0.20 + 0.15*(0.08/0.15) + 0.20*0.0 = 0.12 + 0.05 + 0.08 = 0.25 -> R=25.0
    review_boundary = _make_assessment(s=0.30, l=0.20, e=0.08 / 0.15, p=0.0)
    assert review_boundary.risk_score == pytest.approx(25.0)
    dec_rev = evaluate_safety(review_boundary)
    assert dec_rev.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec_rev.triggered_rule_ids == ("RISK_SCORE_REVIEW",)

    # Just below block boundary R = 59.99 (with S < 0.70, L < 0.60, P < 0.60)
    # 0.40*0.65 + 0.25*0.55 + 0.15*0.80 + 0.20*0.412 = 26 + 13.75 + 12 + 8.24 = 59.99
    near_block = _make_assessment(s=0.65, l=0.55, e=0.80, p=0.412)
    assert near_block.risk_score == pytest.approx(59.99)
    assert evaluate_safety(near_block).outcome == SafetyOutcome.REVIEW_REQUIRED

    # Exact block boundary R == 60.0 (keep S < 0.70, L < 0.60, P < 0.60)
    # 0.40*0.65 + 0.25*0.56 + 0.15*0.80 + 0.20*0.40 = 26 + 14 + 12 + 8 = 60.0
    block_boundary = _make_assessment(s=0.65, l=0.56, e=0.80, p=0.40)
    assert block_boundary.risk_score == pytest.approx(60.0)
    dec_blk = evaluate_safety(block_boundary)
    assert dec_blk.outcome == SafetyOutcome.BLOCK_RELEASE
    assert "RISK_SCORE_BLOCK" in dec_blk.triggered_rule_ids


def test_individual_factor_gates_override_low_total_risk_and_exposure_does_not_gate():
    # High Exposure (E=1.0) alone yields R=15.0 < 25 and must PASS
    high_exposure = _make_assessment(s=0.0, l=0.0, e=1.0, p=0.0)
    assert high_exposure.risk_score == pytest.approx(15.0)
    assert evaluate_safety(high_exposure).outcome == SafetyOutcome.PASS

    # Propagation >= 0.25 gives R=5.0 < 25 yet must trigger REVIEW_REQUIRED
    p_review = _make_assessment(s=0.0, l=0.0, e=0.0, p=0.25)
    assert p_review.risk_score == pytest.approx(5.0)
    dec_p_rev = evaluate_safety(p_review)
    assert dec_p_rev.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec_p_rev.triggered_rule_ids == ("PROPAGATION_REVIEW",)

    # Propagation >= 0.60 gives R=12.0 < 25 yet must trigger BLOCK_RELEASE
    p_block = _make_assessment(s=0.0, l=0.0, e=0.0, p=0.60)
    assert p_block.risk_score == pytest.approx(12.0)
    dec_p_blk = evaluate_safety(p_block)
    assert dec_p_blk.outcome == SafetyOutcome.BLOCK_RELEASE
    assert dec_p_blk.triggered_rule_ids == ("PROPAGATION_BLOCK",)

    # Severity >= 0.35 (R=14.0 < 25) -> REVIEW_REQUIRED; Severity >= 0.70 (R=28.0) -> BLOCK_RELEASE
    assert evaluate_safety(_make_assessment(s=0.35, e=0.0)).outcome == SafetyOutcome.REVIEW_REQUIRED
    dec_s_blk = evaluate_safety(_make_assessment(s=0.70, e=0.0))
    assert dec_s_blk.outcome == SafetyOutcome.BLOCK_RELEASE
    assert "SEVERITY_BLOCK" in dec_s_blk.triggered_rule_ids

    # Likelihood >= 0.25 (R=6.25 < 25) -> REVIEW_REQUIRED; Likelihood >= 0.60 (R=15.0 < 25) -> BLOCK_RELEASE
    assert evaluate_safety(_make_assessment(l=0.25, e=0.0)).outcome == SafetyOutcome.REVIEW_REQUIRED
    dec_l_blk = evaluate_safety(_make_assessment(l=0.60, e=0.0))
    assert dec_l_blk.outcome == SafetyOutcome.BLOCK_RELEASE
    assert dec_l_blk.triggered_rule_ids == ("LIKELIHOOD_BLOCK",)


def test_lane_departure_terminated_early_and_custom_config():
    # Brief lane departure with low R -> REVIEW_REQUIRED
    brief_dep = _make_assessment(departure_fraction=0.01)
    dec_brief = evaluate_safety(brief_dep)
    assert dec_brief.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec_brief.triggered_rule_ids == ("LANE_DEPARTURE_REVIEW",)

    # Sustained lane departure >= 0.10 -> BLOCK_RELEASE
    long_dep = _make_assessment(departure_fraction=0.10)
    dec_long = evaluate_safety(long_dep)
    assert dec_long.outcome == SafetyOutcome.BLOCK_RELEASE
    assert dec_long.triggered_rule_ids == ("LANE_DEPARTURE_BLOCK",)

    # TERMINATED_EARLY with low R still blocks when block_on_terminated_early=True
    early = _make_assessment(simulation_status=SimulationStatus.TERMINATED_EARLY)
    dec_early = evaluate_safety(early)
    assert dec_early.outcome == SafetyOutcome.BLOCK_RELEASE
    assert "STATUS_TERMINATED_EARLY" in dec_early.triggered_rule_ids

    # Custom config can relax thresholds deterministically
    lenient = SafetyOracleConfig(
        pass_max_risk_score=40.0,
        block_min_risk_score=80.0,
        review_min_propagation=0.50,
        block_min_propagation=0.90,
        block_on_terminated_early=False,
    )
    assert evaluate_safety(early, config=lenient).outcome == SafetyOutcome.PASS


def test_mixed_review_and_block_rules_preserve_all_and_prioritize_block_reason():
    # S=0.40 triggers SEVERITY_REVIEW, R=29.0 triggers RISK_SCORE_REVIEW (both appear
    # earlier in canonical rule order), while P=0.65 triggers PROPAGATION_BLOCK.
    mixed = _make_assessment(s=0.40, l=0.0, e=0.0, p=0.65)
    assert mixed.risk_score == pytest.approx(29.0)

    decision = evaluate_safety(mixed)
    assert decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert decision.triggered_rule_ids == (
        "RISK_SCORE_REVIEW",
        "SEVERITY_REVIEW",
        "PROPAGATION_BLOCK",
    )
    prop_block = next(
        r for r in decision.triggered_rules if r.rule_id == "PROPAGATION_BLOCK"
    )
    assert decision.primary_reason == prop_block.rationale
    assert "Propagation P=0.6500 >= block threshold 0.6000" in decision.primary_reason


# ---- 4. Missing, invalid, insufficient data & fail_closed -----------------


def test_rejects_missing_and_invalid_assessments():
    with pytest.raises(InsufficientAssessmentError, match="None"):
        evaluate_safety(None)  # type: ignore[arg-type]

    with pytest.raises(TypeError):
        evaluate_safety("not_an_assessment")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        SafetyOracle("not_a_config")  # type: ignore[arg-type]

    err_assessment = _make_assessment(simulation_status=SimulationStatus.ERROR)
    with pytest.raises(InsufficientAssessmentError, match="ERROR"):
        evaluate_safety(err_assessment)

    short_samples = _make_assessment(sample_count=1)
    with pytest.raises(InsufficientAssessmentError, match="sample_count"):
        evaluate_safety(short_samples)

    zero_dur = _make_assessment(duration_s=0.0)
    with pytest.raises(InsufficientAssessmentError, match="duration_s"):
        evaluate_safety(zero_dur)

    missing_dep = _make_assessment(include_departure_metric=False)
    with pytest.raises(InsufficientAssessmentError, match="departure_fraction"):
        evaluate_safety(missing_dep)

    missing_curv = _make_assessment(include_curvature_metric=False)
    with pytest.raises(InsufficientAssessmentError, match="curvature_available"):
        evaluate_safety(missing_curv)

    bad_curv_flag = _make_assessment(curvature_available=0.5)
    with pytest.raises(OracleValidationError, match="curvature_available"):
        evaluate_safety(bad_curv_flag)

    zero_lane_width = _make_assessment(lane_width_m=0.0)
    with pytest.raises(OracleValidationError, match="lane_width_m"):
        evaluate_safety(zero_lane_width)

    negative_lane_width = _make_assessment(lane_width_m=-3.5)
    with pytest.raises(OracleValidationError, match="lane_width_m"):
        evaluate_safety(negative_lane_width)

    invalid_offroad_limit = _make_assessment(lane_width_m=3.5, offroad_limit_m=1.0)
    with pytest.raises(OracleValidationError, match="offroad_limit_m"):
        evaluate_safety(invalid_offroad_limit)


def test_incomplete_context_escalates_pass_to_review_required():
    no_curv = _make_assessment(curvature_available=0.0, used_scenario_config=False)
    dec = evaluate_safety(no_curv)
    assert dec.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec.triggered_rule_ids == ("UNMEASURED_CURVATURE",)

    short_win = _make_assessment(duration_s=0.5)
    dec_short = evaluate_safety(short_win)
    assert dec_short.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec_short.triggered_rule_ids == ("SHORT_EVALUATION_WINDOW",)

    strict_meta = SafetyOracleConfig(require_scenario_config_for_pass=True)
    missing_meta = _make_assessment(curvature_available=1.0, used_scenario_config=False)
    dec_meta = evaluate_safety(missing_meta, config=strict_meta)
    assert dec_meta.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert dec_meta.triggered_rule_ids == ("MISSING_SCENARIO_METADATA",)


def test_evaluate_run_fail_closed_true_and_false():
    empty_df = pd.DataFrame(columns=list(TELEMETRY_COLUMNS))
    err_result = SimulationResult(
        scenario_id="S_ERR",
        controller_name="candidate_lka",
        telemetry=empty_df,
        simulation_status=SimulationStatus.ERROR,
    )

    # fail_closed=True returns BLOCK_RELEASE with data_sufficient=False
    blocked = evaluate_run_safety(err_result, fail_closed=True)
    assert blocked.outcome == SafetyOutcome.BLOCK_RELEASE
    assert blocked.blocked is True
    assert blocked.data_sufficient is False
    assert blocked.risk_score is None
    assert blocked.factor_scores is None
    assert blocked.assessment is None
    assert blocked.triggered_rule_ids == ("INSUFFICIENT_OR_INVALID_TELEMETRY",)
    assert "InsufficientDataError" in blocked.primary_reason
    payload = json.loads(json.dumps(blocked.to_dict()))
    assert payload["outcome"] == "BLOCK_RELEASE"
    assert payload["data_sufficient"] is False
    assert payload["risk_score"] is None
    assert payload["assessment"] is None

    # fail_closed=False re-raises the original Phase 7 exception
    with pytest.raises(InsufficientDataError, match="ERROR"):
        evaluate_run_safety(err_result, fail_closed=False)

    # Type errors on invalid arguments are not swallowed even when fail_closed=True
    with pytest.raises(TypeError):
        evaluate_run_safety("bad_result", fail_closed=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        evaluate_run_safety(err_result, fail_closed="yes")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        evaluate_run_safety(err_result, risk_engine="bad")  # type: ignore[arg-type]

    # RiskValidationError (e.g. ScenarioConfig mismatch) also obeys fail_closed
    s1 = get_preset("S1")
    s2 = get_preset("S2")
    ok_s1 = run_simulation(s1, CandidateLKAController(), config=SHORT)
    mismatched_blocked = evaluate_run_safety(
        ok_s1, s2, risk_engine=RiskEngine(sim_config=SHORT), fail_closed=True
    )
    assert mismatched_blocked.outcome == SafetyOutcome.BLOCK_RELEASE
    assert mismatched_blocked.data_sufficient is False
    assert mismatched_blocked.risk_score is None
    assert mismatched_blocked.assessment is None
    assert "RiskValidationError" in mismatched_blocked.primary_reason

    with pytest.raises(RiskValidationError, match="does not match"):
        evaluate_run_safety(
            ok_s1, s2, risk_engine=RiskEngine(sim_config=SHORT), fail_closed=False
        )

    # Mismatched min_samples between RiskEngine (2) and SafetyOracleConfig (5)
    short_df = ok_s1.telemetry.iloc[:3].copy()
    three_row_res = SimulationResult(
        scenario_id="S1",
        controller_name="candidate_lka",
        telemetry=short_df,
        simulation_status=SimulationStatus.COMPLETED,
    )
    strict_oracle_cfg = SafetyOracleConfig(min_samples=5)
    oracle_blocked = evaluate_run_safety(
        three_row_res,
        s1,
        oracle_config=strict_oracle_cfg,
        risk_engine=RiskEngine(sim_config=SHORT),
        fail_closed=True,
    )
    assert oracle_blocked.outcome == SafetyOutcome.BLOCK_RELEASE
    assert oracle_blocked.data_sufficient is False
    assert oracle_blocked.risk_score is None
    assert oracle_blocked.assessment is None
    assert "InsufficientAssessmentError" in oracle_blocked.primary_reason

    with pytest.raises(InsufficientAssessmentError, match="sample_count"):
        evaluate_run_safety(
            three_row_res,
            s1,
            oracle_config=strict_oracle_cfg,
            risk_engine=RiskEngine(sim_config=SHORT),
            fail_closed=False,
        )


# ---- 5. Deterministic batch ordering ----------------------------------------


def test_batch_methods_preserve_order_and_never_skip_failed_runs():
    oracle = SafetyOracle()
    a1 = _make_assessment(scenario_id="A1", s=0.05, e=0.10)
    a2 = _make_assessment(scenario_id="A2", s=0.40, e=0.10)
    a3 = _make_assessment(scenario_id="A3", s=0.75, e=0.10)

    decisions = oracle.evaluate_batch([a1, a2, a3])
    assert [d.scenario_id for d in decisions] == ["A1", "A2", "A3"]
    assert [d.outcome for d in decisions] == [
        SafetyOutcome.PASS,
        SafetyOutcome.REVIEW_REQUIRED,
        SafetyOutcome.BLOCK_RELEASE,
    ]

    with pytest.raises(InsufficientAssessmentError):
        oracle.evaluate_batch([a1, None, a3])  # type: ignore[list-item]
    with pytest.raises(TypeError):
        oracle.evaluate_batch("invalid")  # type: ignore[arg-type]

    s1 = get_preset("S1")
    ok_run = run_simulation(s1, CandidateLKAController(), config=SHORT)
    bad_run = SimulationResult(
        "S_BAD",
        "baseline_lka",
        pd.DataFrame(columns=list(TELEMETRY_COLUMNS)),
        SimulationStatus.ERROR,
    )
    run_decisions = oracle.evaluate_runs_batch(
        [(ok_run, s1), bad_run, (ok_run, s1)],
        risk_engine=RiskEngine(sim_config=SHORT),
        fail_closed=True,
    )
    assert len(run_decisions) == 3
    assert [d.scenario_id for d in run_decisions] == ["S1", "S_BAD", "S1"]
    assert [d.outcome for d in run_decisions] == [
        SafetyOutcome.PASS,
        SafetyOutcome.BLOCK_RELEASE,
        SafetyOutcome.PASS,
    ]
    assert [d.data_sufficient for d in run_decisions] == [True, False, True]

    with pytest.raises(InsufficientDataError):
        oracle.evaluate_runs_batch(
            [(ok_run, s1), bad_run],
            risk_engine=RiskEngine(sim_config=SHORT),
            fail_closed=False,
        )


# ---- 6. Phase 2-7 integration: all 12 clean S1-S6 runs & faults -------------


@pytest.mark.parametrize(
    "controller_cls", [BaselineLKAController, CandidateLKAController]
)
@pytest.mark.parametrize("preset_id", ["S1", "S2", "S3", "S4", "S5", "S6"])
def test_all_12_clean_preset_runs_pass_and_preserve_phase7_scores(
    controller_cls, preset_id
):
    scenario = get_preset(preset_id)
    sim_result = run_simulation(scenario, controller_cls(), config=DEFAULT_CONFIG)
    assessment = evaluate_risk(sim_result, scenario, sim_config=DEFAULT_CONFIG)
    decision = evaluate_safety(assessment)

    assert decision.outcome == SafetyOutcome.PASS
    assert decision.passed is True
    assert decision.data_sufficient is True
    assert decision.triggered_rules == ()
    assert decision.risk_score == pytest.approx(assessment.risk_score)
    assert decision.factor_scores == assessment.factor_scores
    assert decision.assessment is assessment


def test_faulted_runs_csv_roundtrip_and_phase7_non_interference(tmp_path):
    s4 = get_preset("S4")

    # Faulted run causing REVIEW_REQUIRED (0.60 m bias pushes R > 25)
    bias_cfg = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.60, start_time_s=2.0, duration_s=5.0),)
    )
    bias_res = run_simulation(s4, BaselineLKAController(), faults=bias_cfg)
    bias_risk = evaluate_risk(bias_res, s4)
    bias_decision = evaluate_safety(bias_risk)
    assert bias_decision.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert "RISK_SCORE_REVIEW" in bias_decision.triggered_rule_ids

    # Delay fault on S3 completes cleanly and evaluates deterministically
    s3 = get_preset("S3")
    delay_cfg = FaultInjectionConfig(
        faults=(SignalDelayFault(delay_s=0.30, start_time_s=1.0, duration_s=2.0),)
    )
    delay_res = run_simulation(s3, CandidateLKAController(), config=SHORT, faults=delay_cfg)
    delay_decision = evaluate_run_safety(
        delay_res, s3, risk_engine=RiskEngine(sim_config=SHORT)
    )
    assert delay_decision.data_sufficient is True
    assert delay_decision.outcome in (
        SafetyOutcome.PASS,
        SafetyOutcome.REVIEW_REQUIRED,
    )

    # Severe missing-data fault causing TERMINATED_EARLY -> BLOCK_RELEASE
    dropout_cfg = FaultInjectionConfig(
        faults=(MissingDataFault(fill_mode="nan", start_time_s=2.0, duration_s=None),)
    )
    crash_res = run_simulation(s4, CandidateLKAController(), faults=dropout_cfg)
    assert crash_res.simulation_status == SimulationStatus.TERMINATED_EARLY
    crash_risk = evaluate_risk(crash_res, s4)
    crash_decision = evaluate_safety(crash_risk)
    assert crash_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert "STATUS_TERMINATED_EARLY" in crash_decision.triggered_rule_ids
    assert "RISK_SCORE_BLOCK" in crash_decision.triggered_rule_ids

    # CSV round-trip without ScenarioConfig: clean 9-col telemetry lacks curvature -> REVIEW_REQUIRED
    s1 = get_preset("S1")
    clean_s1 = run_simulation(s1, CandidateLKAController(), config=SHORT)
    csv_path = save_result_csv(clean_s1, results_dir=tmp_path)
    reloaded = SimulationResult(
        scenario_id=clean_s1.scenario_id,
        controller_name=clean_s1.controller_name,
        telemetry=pd.read_csv(csv_path),
        simulation_status=clean_s1.simulation_status,
    )
    reloaded_decision = evaluate_run_safety(
        reloaded, None, risk_engine=RiskEngine(sim_config=SHORT)
    )
    assert reloaded_decision.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert "UNMEASURED_CURVATURE" in reloaded_decision.triggered_rule_ids


# ---- 7. Architecture & package isolation ------------------------------------


def test_validation_package_isolation():
    code = (
        "import sys; "
        "import validation; "
        "forbidden = ['simulator', 'controller', 'faults', 'scenarios', 'pygame', 'streamlit']; "
        "loaded = [m for m in forbidden if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "assert not loaded, f'Forbidden modules imported: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
