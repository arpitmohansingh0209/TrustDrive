"""Comprehensive unit, fairness, determinism, and integration tests for Phase 9."""

import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from analysis import InsufficientDataError, RiskEngine, evaluate_risk
from comparison import (
    COMPARED_METRIC_SPECS,
    COMPARISON_SCHEMA_VERSION,
    BatchComparisonSummary,
    ComparisonConfig,
    ComparisonRunner,
    ComparisonValidationError,
    ComparisonWinner,
    ControllerComparator,
    ControllerRunEvaluation,
    DEFAULT_COMPARISON_CONFIG,
    ExecutionConditions,
    MetricDelta,
    RiskAndOracleComparison,
    RunMetrics,
    ScenarioComparison,
    TradeOffItem,
    UnfairComparisonError,
    compare_runs,
    compare_scenario,
    compare_scenarios,
    compute_condition_fingerprint,
    default_comparison_path,
    default_comparisons_dir,
    save_comparison_json,
)
from comparison.metrics import extract_run_metrics
from comparison.run_comparison import main as cli_main
from controller import (
    BaselineLKAConfig,
    BaselineLKAController,
    CandidateLKAConfig,
    CandidateLKAController,
    Controller,
)
from faults import (
    FaultActivation,
    FaultInjectionConfig,
    FaultInjector,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
)
from scenarios import (
    generate_random_scenarios,
    get_preset,
    get_presets,
    save_scenarios,
)
from simulator import TELEMETRY_COLUMNS, run_simulation
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import Observation, ScenarioConfig, SimulationResult, SimulationStatus
from validation import (
    SafetyDecision,
    SafetyOracle,
    SafetyOracleConfig,
    SafetyOutcome,
    evaluate_run_safety,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHORT = SimulationConfig(duration_s=5.0)


class _CrashingController(Controller):
    def __init__(self, name: str = "crashing_ctrl") -> None:
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def steer(self, observation: Observation, speed_mps: float) -> float:
        return float("nan")


class _EarlyFailController(Controller):
    def __init__(self, steer_rad: float = 0.45, name: str = "hard_steer") -> None:
        self._steer = steer_rad
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def steer(self, observation: Observation, speed_mps: float) -> float:
        return self._steer


# ---- 1. Config, paths, and model validation ---------------------------------


def test_comparison_config_validation_and_paths():
    cfg = DEFAULT_COMPARISON_CONFIG
    assert cfg.risk_tie_tolerance == 0.5
    assert cfg.fail_closed_oracle is True
    assert cfg.require_identical_conditions is True

    with pytest.raises(ValueError):
        ComparisonConfig(risk_tie_tolerance=-0.1)
    with pytest.raises(ValueError):
        ComparisonConfig(risk_tie_tolerance=101.0)
    with pytest.raises(ValueError):
        ComparisonConfig(lateral_tie_tolerance_m=math.nan)
    with pytest.raises(ValueError):
        ComparisonConfig(fraction_tie_tolerance=1.5)
    with pytest.raises(TypeError):
        ComparisonConfig(fail_closed_oracle="yes")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ComparisonConfig(require_identical_conditions=1)  # type: ignore[arg-type]

    assert default_comparisons_dir() == PROJECT_ROOT / "data" / "comparisons"
    p = default_comparison_path("S4 / test")
    assert p.parent == default_comparisons_dir()
    assert p.name == "S4_test.json"


def test_metric_delta_and_comparison_json_serialization(tmp_path):
    delta = MetricDelta(
        metric_name="rms_lateral_error_m",
        unit="m",
        better_direction="lower",
        baseline_value=0.20,
        candidate_value=0.05,
        delta=-0.15,
        relative_change_pct=-75.0,
        assessment="improved",
    )
    assert delta.to_dict()["delta"] == pytest.approx(-0.15)

    with pytest.raises(ComparisonValidationError, match="candidate - baseline"):
        MetricDelta("x", "m", "lower", 0.2, 0.1, -0.5, -50.0, "improved")

    s4 = get_preset("S4")
    comp = compare_scenario(s4, sim_config=SHORT)
    assert comp.schema_version == COMPARISON_SCHEMA_VERSION
    payload = comp.to_dict()
    dumped = json.dumps(payload, allow_nan=False)
    loaded = json.loads(dumped)
    assert loaded["scenario_id"] == "S4"
    assert loaded["winner"] == comp.winner.value

    out_path = tmp_path / "comp_s4.json"
    saved = save_comparison_json(comp, path=out_path)
    assert saved == out_path
    assert json.loads(saved.read_text(encoding="utf-8"))["scenario_id"] == "S4"
    with pytest.raises(FileExistsError):
        save_comparison_json(comp, path=out_path, overwrite=False)
    save_comparison_json(comp, path=out_path, overwrite=True)

    # Default filename under custom comparisons_dir
    saved_default = save_comparison_json(comp, comparisons_dir=tmp_path)
    assert saved_default == tmp_path / "comparison_S4.json"


# ---- 2. Fairness & identical-conditions guards ------------------------------


def test_condition_fingerprint_and_sim_config_propagation():
    s4 = get_preset("S4")
    c1 = compare_scenario(s4, sim_config=SHORT)
    c2 = compare_scenario(s4, sim_config=SHORT)
    assert c1.conditions.condition_fingerprint == c2.conditions.condition_fingerprint

    # Changing any simulation or fault parameter alters fingerprint
    c3 = compare_scenario(s4, sim_config=SimulationConfig(duration_s=5.0, random_seed=99))
    assert c3.conditions.condition_fingerprint != c1.conditions.condition_fingerprint

    # Custom SimulationConfig propagates wheelbase & steering limit to default controllers
    custom_sim = SimulationConfig(
        duration_s=4.0, wheelbase_m=3.1, max_steering_angle_rad=0.35
    )
    c_custom = compare_scenario(s4, sim_config=custom_sim)
    assert c_custom.baseline.controller_config is not None
    assert c_custom.candidate.controller_config is not None
    assert c_custom.baseline.controller_config["max_steering_angle_rad"] == pytest.approx(0.35)
    assert c_custom.candidate.controller_config["max_steering_angle_rad"] == pytest.approx(0.35)
    assert c_custom.candidate.controller_config["wheelbase_m"] == pytest.approx(3.1)

    # Defensive scenario copy: mutating original ScenarioConfig after call does not mutate conditions
    mutable = get_preset("S3")
    comp_mut = compare_scenario(mutable, sim_config=SHORT)
    mutable.speed = 99.0
    assert comp_mut.conditions.speed_mps == pytest.approx(13.89)


def test_mismatched_custom_controllers_raise_unfair_comparison_error():
    s4 = get_preset("S4")
    runner = ComparisonRunner(sim_config=SHORT)

    # Baseline steering limit != sim_config.max_steering_angle_rad
    bad_base = BaselineLKAController(max_steering_angle_rad=0.3)
    with pytest.raises(UnfairComparisonError, match="max_steering_angle_rad"):
        runner.compare_scenario(s4, baseline_controller=bad_base)

    # Candidate wheelbase != sim_config.wheelbase_m
    bad_cand = CandidateLKAController(wheelbase_m=3.2)
    with pytest.raises(UnfairComparisonError, match="wheelbase_m"):
        runner.compare_scenario(s4, candidate_controller=bad_cand)

    # Relaxed fairness config allows custom mismatch
    relaxed = ComparisonRunner(
        sim_config=SHORT,
        comparison_config=ComparisonConfig(require_identical_conditions=False),
    )
    comp = relaxed.compare_scenario(s4, candidate_controller=bad_cand)
    assert comp.scenario_id == "S4"


def test_compare_runs_rejects_unfair_pre_executed_runs():
    s3 = get_preset("S3")
    s4 = get_preset("S4")

    res_s3 = run_simulation(s3, BaselineLKAController(), config=SHORT)
    res_s4 = run_simulation(s4, CandidateLKAController(), config=SHORT)
    with pytest.raises(UnfairComparisonError, match="different scenarios"):
        compare_runs(res_s3, res_s4, sim_config=SHORT)

    # Mismatched fault columns
    bias = FaultInjectionConfig(faults=(SensorBiasFault(lateral_bias_m=0.2),))
    res_clean = run_simulation(s4, BaselineLKAController(), config=SHORT)
    res_fault_cols = run_simulation(s4, CandidateLKAController(), config=SHORT, faults=bias)
    with pytest.raises(UnfairComparisonError, match="fault telemetry column"):
        compare_runs(res_clean, res_fault_cols, s4, sim_config=SHORT)

    # Mismatched initial lateral position
    s4_shifted = ScenarioConfig(
        scenario_id="S4",
        road_type=s4.road_type,
        speed=s4.speed,
        lane_width=s4.lane_width,
        curvature=s4.curvature,
        initial_lateral_position=0.0,
        initial_heading=s4.initial_heading,
    )
    res_b = run_simulation(s4, BaselineLKAController(), config=SHORT)
    res_c_shifted = run_simulation(s4_shifted, CandidateLKAController(), config=SHORT)
    with pytest.raises(UnfairComparisonError, match="initial"):
        compare_runs(res_b, res_c_shifted, s4, sim_config=SHORT)

    # Both COMPLETED with different durations
    res_c_short = run_simulation(
        s4, CandidateLKAController(), config=SimulationConfig(duration_s=3.0)
    )
    with pytest.raises(UnfairComparisonError, match="different durations"):
        compare_runs(res_b, res_c_short, s4, sim_config=SHORT)

    # Unequal durations ARE allowed when one run TERMINATED_EARLY
    res_early = run_simulation(s4, _EarlyFailController(), config=SHORT)
    assert res_early.simulation_status == SimulationStatus.TERMINATED_EARLY
    res_ok = run_simulation(s4, CandidateLKAController(), config=SHORT)
    comp = compare_runs(res_early, res_ok, s4, sim_config=SHORT)
    assert comp.winner == ComparisonWinner.CANDIDATE
    assert comp.winner_basis == "simulation_completion"


# ---- 3. Determinism & seed fairness -----------------------------------------


def test_stochastic_fault_determinism_and_injector_isolation():
    s3 = get_preset("S3")
    fault_cfg = FaultInjectionConfig(
        faults=(
            MissingDataFault(
                fill_mode="hold_last",
                dropout_probability=0.5,
                seed=123,
                start_time_s=1.0,
                duration_s=3.0,
            ),
        )
    )
    c1 = compare_scenario(s3, faults=fault_cfg, sim_config=SHORT)
    c2 = compare_scenario(s3, faults=fault_cfg, sim_config=SHORT)
    assert c1.to_dict() == c2.to_dict()

    # Passing a stateful FaultInjector instance still isolates both runs fairly
    injector = FaultInjector(fault_cfg, time_step_s=SHORT.time_step_s, scenario_id="S3")
    c3 = compare_scenario(s3, faults=injector, sim_config=SHORT)
    assert c3.to_dict() == c1.to_dict()


# ---- 4. Core behavior, exposure rule, and trade-offs ------------------------


def test_presets_s1_to_s6_and_oracle_non_interference():
    runner = ComparisonRunner(sim_config=DEFAULT_CONFIG)
    batch = runner.compare_scenarios(get_presets())
    assert isinstance(batch, BatchComparisonSummary)
    assert batch.total_scenarios == 6
    assert [c.scenario_id for c in batch.comparisons] == ["S1", "S2", "S3", "S4", "S5", "S6"]

    by_id = {c.scenario_id: c for c in batch.comparisons}
    assert by_id["S1"].winner == ComparisonWinner.TIE
    assert by_id["S2"].winner == ComparisonWinner.TIE
    assert by_id["S3"].winner == ComparisonWinner.CANDIDATE
    assert by_id["S4"].winner == ComparisonWinner.CANDIDATE
    assert by_id["S6"].winner == ComparisonWinner.CANDIDATE
    # S5: Candidate has slightly lower L but noticeably higher steering rate & peak heading error
    assert by_id["S5"].winner == ComparisonWinner.BASELINE
    assert by_id["S5"].regressions  # trade-offs surfaced honestly

    # Exact match with standalone Phase 7 & Phase 8 calls on S4
    s4 = get_preset("S4")
    raw_base = run_simulation(s4, BaselineLKAController(), config=DEFAULT_CONFIG)
    raw_cand = run_simulation(s4, CandidateLKAController(), config=DEFAULT_CONFIG)
    assert by_id["S4"].baseline.metrics.risk_score == pytest.approx(
        evaluate_risk(raw_base, s4).risk_score
    )
    assert by_id["S4"].candidate.metrics.risk_score == pytest.approx(
        evaluate_risk(raw_cand, s4).risk_score
    )
    assert by_id["S4"].baseline.safety_decision.outcome == evaluate_run_safety(raw_base, s4).outcome
    assert by_id["S4"].candidate.safety_decision.outcome == evaluate_run_safety(raw_cand, s4).outcome
    assert by_id["S4"].risk_and_oracle.exposure_comparable is True
    assert by_id["S4"].risk_and_oracle.exposure_invariant is True
    assert by_id["S4"].both_blocked is False

    # Factual batch summary statistics (no release gates)
    assert batch.candidate_wins == 3
    assert batch.baseline_wins == 1
    assert batch.ties == 2
    assert batch.inconclusive_count == 0
    assert batch.mean_risk_delta is not None and batch.mean_risk_delta < 0.0
    assert batch.best_risk_improvement is not None and batch.best_risk_improvement[0] == "S4"
    assert batch.worst_risk_regression is not None and batch.worst_risk_regression[0] == "S5"
    batch_json = json.dumps(batch.to_dict(), allow_nan=False)
    assert "Informational Phase 9 comparison only" in json.loads(batch_json)["overall_summary"]


def test_faulted_comparisons_oracle_shift_curvature_tradeoff_and_both_blocked():
    s4 = get_preset("S4")

    # 1. Lateral bias: Candidate stays PASS while Baseline degrades to REVIEW_REQUIRED
    lat_bias = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.60, start_time_s=2.0, duration_s=5.0),)
    )
    c_lat = compare_scenario(s4, faults=lat_bias)
    assert c_lat.baseline.safety_decision.outcome == SafetyOutcome.REVIEW_REQUIRED
    assert c_lat.candidate.safety_decision.outcome == SafetyOutcome.PASS
    assert c_lat.risk_and_oracle.outcome_shift == "improved"
    assert c_lat.winner == ComparisonWinner.CANDIDATE
    assert c_lat.winner_basis == "safety_oracle_outcome"
    assert c_lat.baseline.metrics.post_fault_max_abs_lateral_error_m is not None
    assert c_lat.candidate.metrics.post_fault_max_abs_lateral_error_m is not None

    # 2. Curvature bias: exposes Candidate feedforward sensitivity honestly
    curv_bias = FaultInjectionConfig(
        faults=(SensorBiasFault(curvature_bias_1pm=0.02, start_time_s=2.0, duration_s=5.0),)
    )
    c_curv = compare_scenario(s4, faults=curv_bias)
    assert c_curv.winner == ComparisonWinner.BASELINE
    assert c_curv.regressions  # higher P / R for Candidate
    assert c_curv.improvements  # lower S / L for Candidate
    assert any(item.direction == "trade_off" for item in c_curv.trade_offs)

    # 3. Indefinite NaN dropout: both TERMINATED_EARLY and both BLOCK_RELEASE
    nan_fault = FaultInjectionConfig(
        faults=(MissingDataFault(fill_mode="nan", start_time_s=2.0, duration_s=None),)
    )
    c_blocked = compare_scenario(s4, faults=nan_fault)
    assert c_blocked.both_blocked is True
    assert c_blocked.baseline.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert c_blocked.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert "BLOCK_RELEASE" in c_blocked.explanation
    assert "neither controller is safe to release" in c_blocked.explanation
    assert c_blocked.risk_and_oracle.exposure_comparable is False
    assert c_blocked.risk_and_oracle.exposure_invariant is None
    assert c_blocked.risk_and_oracle.factor_deltas["E"] is None


# ---- 5. Failed, invalid, and Phase 5 JSON bundle edge cases -----------------


def test_error_runs_and_fail_closed_behavior():
    s1 = get_preset("S1")

    # Candidate crashes -> Baseline wins on run_validity
    c_cand_err = compare_scenario(
        s1,
        sim_config=SHORT,
        candidate_controller=_CrashingController("bad_cand"),
    )
    assert c_cand_err.winner == ComparisonWinner.BASELINE
    assert c_cand_err.winner_basis == "run_validity"
    assert c_cand_err.candidate.metrics.data_sufficient is False
    assert c_cand_err.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert c_cand_err.candidate.failure_reason is not None
    assert c_cand_err.risk_and_oracle.exposure_comparable is False
    assert c_cand_err.metric_deltas["rms_lateral_error_m"].assessment == "unavailable"

    # Both crash -> INCONCLUSIVE & both_blocked
    c_both_err = compare_scenario(
        s1,
        sim_config=SHORT,
        baseline_controller=_CrashingController("bad_base"),
        candidate_controller=_CrashingController("bad_cand"),
    )
    assert c_both_err.winner == ComparisonWinner.INCONCLUSIVE
    assert c_both_err.winner_basis == "both_runs_invalid"
    assert c_both_err.both_blocked is True
    assert "BLOCK_RELEASE" in c_both_err.explanation

    # fail_closed_oracle=False re-raises Phase 7 error
    strict_runner = ComparisonRunner(
        sim_config=SHORT,
        comparison_config=ComparisonConfig(fail_closed_oracle=False),
    )

    with pytest.raises(InsufficientDataError):
        strict_runner.compare_scenario(s1, candidate_controller=_CrashingController())


def test_phase5_json_bundle_and_batch_edge_cases(tmp_path):
    random_scenarios = generate_random_scenarios(count=3, seed=42)
    json_path = tmp_path / "rand3.json"
    save_scenarios(random_scenarios, json_path, generation_mode="random", seed=42)

    runner = ComparisonRunner(sim_config=SHORT)
    batch = runner.compare_scenario_file(json_path)
    assert isinstance(batch, BatchComparisonSummary)
    assert batch.total_scenarios == 3
    assert [c.scenario_id for c in batch.comparisons] == [
        s.scenario_id for s in random_scenarios
    ]

    single = runner.compare_scenario_file(json_path, scenario_id=random_scenarios[1].scenario_id)
    assert isinstance(single, ScenarioComparison)
    assert single.scenario_id == random_scenarios[1].scenario_id

    with pytest.raises(ComparisonValidationError, match="Duplicate"):
        compare_scenarios([random_scenarios[0], random_scenarios[0]], sim_config=SHORT)
    with pytest.raises(ComparisonValidationError, match="at least one"):
        compare_scenarios([], sim_config=SHORT)
    with pytest.raises(ComparisonValidationError, match="not found"):
        runner.compare_scenario_file(json_path, scenario_id="DOES_NOT_EXIST")


# ---- 6. Package isolation & CLI tests ---------------------------------------


def test_comparison_pure_modules_and_cli_package_isolation():
    pure_code = (
        "import sys; "
        "import comparison.config, comparison.models, comparison.metrics, comparison.comparator; "
        "forbidden = ['simulator', 'controller', 'faults', 'scenarios', 'pygame', 'streamlit']; "
        "loaded = [m for m in forbidden if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "assert not loaded, f'Forbidden modules imported by pure comparison: {loaded}'"
    )
    proc_pure = subprocess.run(
        [sys.executable, "-c", pure_code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_pure.returncode == 0, proc_pure.stderr or proc_pure.stdout

    full_code = (
        "import sys; "
        "import comparison, comparison.run_comparison; "
        "forbidden = ['pygame', 'streamlit']; "
        "loaded = [m for m in forbidden if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "assert not loaded, f'UI modules imported by comparison: {loaded}'"
    )
    proc_full = subprocess.run(
        [sys.executable, "-c", full_code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_full.returncode == 0, proc_full.stderr or proc_full.stdout


def test_cli_runner(tmp_path, capsys):
    out_file = tmp_path / "cli_s4.json"
    rc = cli_main(["--preset", "S4", "--duration", "4.0", "--output", str(out_file)])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Scenario 'S4'" in captured.out
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["scenario_id"] == "S4"

    # Without --overwrite, saving to existing output fails cleanly with exit code 2
    rc_dup = cli_main(["--preset", "S4", "--duration", "4.0", "--output", str(out_file)])
    assert rc_dup == 2

    rc_all = cli_main(["--all-presets", "--duration", "4.0"])
    assert rc_all == 0


# ---- 7. Targeted regression tests (H1, H2, H3, ZOH, boundaries, isolation) ---


def _build_synthetic_evaluation(
    *,
    role: str,
    scenario_id: str = "SYNTH",
    status: SimulationStatus = SimulationStatus.COMPLETED,
    duration_s: float = 10.0,
    risk_score: float = 40.0,
    rms_lat_m: float = 0.10,
    max_lat_m: float = 0.25,
    final_head_rad: float = 0.01,
    min_offroad_margin_m: float = 2.0,
    rms_steer_rate_rps: float = 0.10,
    exposure_score: float = 0.20,
    fault_activated: bool = False,
    first_fault_time_s: float | None = None,
    fault_active_fraction: float = 0.0,
    outcome: SafetyOutcome = SafetyOutcome.REVIEW_REQUIRED,
) -> ControllerRunEvaluation:
    """Create a schema-valid ControllerRunEvaluation for comparator boundary tests."""
    # Solve Severity S so 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P) == risk_score
    l_score = 0.10
    p_score = 0.10
    s_score = (risk_score / 100.0 - 0.25 * l_score - 0.15 * exposure_score - 0.20 * p_score) / 0.40
    assert 0.0 <= s_score <= 1.0
    factor_scores = {"S": s_score, "L": l_score, "E": exposure_score, "P": p_score}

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
    from validation.oracle_models import RuleEvaluation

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
        max_abs_heading_error_rad=0.05,
        rms_steering_rate_rps=rms_steer_rate_rps,
        fault_columns_present=True,
        fault_active_fraction=fault_active_fraction,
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
            raw_metrics={"departure_fraction": 0.0},
            rationale="Synthetic likelihood.",
        ),
        exposure=FactorBreakdown(
            factor=FactorName.EXPOSURE,
            name="Exposure",
            score=exposure_score,
            weight=WEIGHT_EXPOSURE,
            weighted_contribution=100.0 * WEIGHT_EXPOSURE * exposure_score,
            components={"speed_demand": exposure_score},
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
            raw_metrics={"fault_or_invalid_fraction": fault_active_fraction},
            rationale="Synthetic propagation.",
        ),
        summary=summary,
        assumptions=("Synthetic assumption.",),
        explanation="Synthetic risk assessment.",
    )
    rules: tuple[RuleEvaluation, ...] = ()
    if outcome != SafetyOutcome.PASS:
        rules = (
            RuleEvaluation(
                rule_id="SYNTHETIC_RULE",
                description="Synthetic safety rule",
                target_outcome=outcome,
                triggered=True,
                actual_value=risk_score,
                threshold=25.0 if outcome == SafetyOutcome.REVIEW_REQUIRED else 60.0,
                rationale="Synthetic triggered rule.",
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
        primary_reason="Synthetic safety evaluation.",
        explanation="Synthetic safety decision.",
        assumptions=("Synthetic safety assumption.",),
        assessment=assessment,
    )
    metrics = RunMetrics(
        simulation_status=status,
        sample_count=501,
        duration_s=duration_s,
        completion_fraction=1.0,
        distance_m=150.0,
        data_sufficient=True,
        max_abs_lateral_error_m=max_lat_m,
        rms_lateral_error_m=rms_lat_m,
        final_abs_lateral_error_m=rms_lat_m,
        max_abs_heading_error_rad=0.05,
        rms_heading_error_rad=0.02,
        final_abs_heading_error_rad=final_head_rad,
        lane_departure_fraction=0.0,
        warning_zone_fraction=0.0,
        min_lane_margin_m=1.75 - max_lat_m,
        min_offroad_margin_m=min_offroad_margin_m,
        max_abs_steering_rad=0.10,
        rms_steering_rad=0.05,
        rms_steering_rate_rps=rms_steer_rate_rps,
        steering_saturation_fraction=0.0,
        fault_columns_present=True,
        fault_active_fraction=fault_active_fraction,
        sensor_invalid_fraction=0.0,
        post_fault_max_abs_lateral_error_m=max_lat_m if fault_activated else None,
        fault_activated=fault_activated,
        first_fault_activation_time_s=first_fault_time_s,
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


def _synthetic_conditions(scenario_id: str = "SYNTH", duration_s: float = 10.0) -> ExecutionConditions:
    payload = {"scenario_id": scenario_id, "duration_s": duration_s}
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
        condition_fingerprint=compute_condition_fingerprint(payload),
    )


def test_h1_fairness_duration_intervals_and_scenario_none():
    s4 = get_preset("S4")

    # 1. Both COMPLETED at 5.0 s rejected when comparator expects 30.0 s (DEFAULT_CONFIG)
    res_b_5 = run_simulation(s4, BaselineLKAController(), config=SHORT)
    res_c_5 = run_simulation(s4, CandidateLKAController(), config=SHORT)
    with pytest.raises(UnfairComparisonError, match="expected 30.0000 s"):
        compare_runs(res_b_5, res_c_5, s4, sim_config=DEFAULT_CONFIG)

    # 2. Non-uniform telemetry interval mid-run (first dt matches 0.02, later dt is 0.05)
    df_bad_dt = res_c_5.telemetry.copy()
    df_bad_dt.loc[2:, "time_s"] = df_bad_dt.loc[2:, "time_s"] + 0.03
    res_c_nonuniform = SimulationResult(
        scenario_id=res_c_5.scenario_id,
        controller_name=res_c_5.controller_name,
        telemetry=df_bad_dt,
        simulation_status=SimulationStatus.COMPLETED,
    )
    with pytest.raises(UnfairComparisonError, match="uniformly match"):
        compare_runs(res_b_5, res_c_nonuniform, s4, sim_config=SHORT)

    # 3. Shifted paired timestamps (Candidate shifted by +0.02 s from step 0)
    df_shifted = res_c_5.telemetry.copy()
    df_shifted["time_s"] = df_shifted["time_s"] + 0.02
    res_c_shifted = SimulationResult(
        scenario_id=res_c_5.scenario_id,
        controller_name=res_c_5.controller_name,
        telemetry=df_shifted,
        simulation_status=SimulationStatus.COMPLETED,
    )
    with pytest.raises(UnfairComparisonError, match="initial time_s"):
        compare_runs(res_b_5, res_c_shifted, s4, sim_config=SHORT)

    # 4. scenario=None rejects differing road curvature / Exposure E
    curv_fault = FaultInjectionConfig(faults=(SensorBiasFault(lateral_bias_m=0.05),))
    s4_diff_curv = ScenarioConfig(
        scenario_id="S4",
        road_type="curved",
        speed=s4.speed,
        lane_width=s4.lane_width,
        curvature=0.02,
        initial_lateral_position=s4.initial_lateral_position,
        initial_heading=s4.initial_heading,
    )
    res_b_fault = run_simulation(s4, BaselineLKAController(), config=SHORT, faults=curv_fault)
    res_c_curv = run_simulation(
        s4_diff_curv, CandidateLKAController(), config=SHORT, faults=curv_fault
    )
    with pytest.raises(UnfairComparisonError, match="true_curvature_1pm"):
        compare_runs(res_b_fault, res_c_curv, scenario=None, sim_config=SHORT)

    # Even in compare_evaluations (when telemetry wasn't inspected directly), Exposure E
    # divergence under strict fairness is rejected
    sim_10 = SimulationConfig(duration_s=10.0)
    comp_strict = ControllerComparator(sim_config=sim_10)
    cond = _synthetic_conditions(duration_s=10.0)
    ev_b = _build_synthetic_evaluation(role="baseline", exposure_score=0.20)
    ev_c = _build_synthetic_evaluation(role="candidate", exposure_score=0.50)
    with pytest.raises(UnfairComparisonError, match="Fairness violation"):
        comp_strict.compare_evaluations(ev_b, ev_c, cond)

    # 5. Legitimate unequal TERMINATED_EARLY vs COMPLETED comparison still passes
    res_early = run_simulation(s4, _EarlyFailController(), config=SHORT)
    assert res_early.simulation_status == SimulationStatus.TERMINATED_EARLY
    ok_comp = compare_runs(res_early, res_c_5, s4, sim_config=SHORT)
    assert ok_comp.winner == ComparisonWinner.CANDIDATE
    assert ok_comp.winner_basis == "simulation_completion"


def test_h2_state_triggered_fault_asymmetry_and_activation_timestamps():
    s4 = get_preset("S4")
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
    comp = compare_scenario(s4, faults=state_fault)
    # Valid identical-condition comparison (not treated as UnfairComparisonError)
    assert comp.conditions.faults_configured is True
    assert comp.conditions.faults_enabled_for_scenario is True

    # Baseline crosses 0.18 m at t=0.90 s and activates; Candidate stays below and avoids fault
    assert comp.baseline.metrics.fault_activated is True
    assert comp.baseline.metrics.first_fault_activation_time_s == pytest.approx(0.90)
    assert comp.baseline.metrics.post_fault_max_abs_lateral_error_m is not None

    assert comp.candidate.metrics.fault_activated is False
    assert comp.candidate.metrics.first_fault_activation_time_s is None
    assert comp.candidate.metrics.post_fault_max_abs_lateral_error_m is None
    assert comp.metric_deltas["post_fault_max_abs_lateral_error_m"].assessment == "unavailable"

    assert any(t.category == "fault_activation" for t in comp.trade_offs)
    assert "t=0.90 s" in comp.explanation
    assert "avoided" in comp.explanation.lower()
    assert any("trajectory or survival differences" in note for note in comp.assumptions)

    # Both activated at different timestamps -> surfaced as trade_off with timestamps
    sim_10 = SimulationConfig(duration_s=10.0)
    comparator = ControllerComparator(sim_config=sim_10)
    cond = _synthetic_conditions(duration_s=10.0)
    ev_b_late = _build_synthetic_evaluation(
        role="baseline", fault_activated=True, first_fault_time_s=1.20, fault_active_fraction=0.20
    )
    ev_c_early = _build_synthetic_evaluation(
        role="candidate", fault_activated=True, first_fault_time_s=2.40, fault_active_fraction=0.10
    )
    comp_times = comparator.compare_evaluations(ev_b_late, ev_c_early, cond)
    assert any(
        t.category == "fault_activation" and t.metric_name == "first_fault_activation_time_s"
        for t in comp_times.trade_offs
    )
    assert "t=1.20 s" in comp_times.explanation and "t=2.40 s" in comp_times.explanation

    # Early termination BEFORE fault activation is NOT falsely credited as avoiding the fault
    ev_b_crash = _build_synthetic_evaluation(
        role="baseline",
        status=SimulationStatus.TERMINATED_EARLY,
        duration_s=1.0,
        fault_activated=False,
        first_fault_time_s=None,
        fault_active_fraction=0.0,
        outcome=SafetyOutcome.BLOCK_RELEASE,
    )
    ev_c_ok = _build_synthetic_evaluation(
        role="candidate",
        status=SimulationStatus.COMPLETED,
        duration_s=10.0,
        fault_activated=True,
        first_fault_time_s=2.00,
        fault_active_fraction=0.30,
        outcome=SafetyOutcome.PASS,
    )
    comp_crash = comparator.compare_evaluations(ev_b_crash, ev_c_ok, cond)
    assert comp_crash.winner == ComparisonWinner.CANDIDATE
    fault_items = [t for t in comp_crash.trade_offs if t.category == "fault_activation"]
    assert fault_items and all(t.direction == "trade_off" for t in fault_items)
    assert "early termination" in comp_crash.explanation.lower()


def test_h3_decisive_metric_visibility_tie_boundaries_and_precedence():
    sim_10 = SimulationConfig(duration_s=10.0)
    comparator = ControllerComparator(sim_config=sim_10)
    cond = _synthetic_conditions(duration_s=10.0)

    # 1. R regresses by +1.0 (> 0.5 tol) on base R=40.0 (+2.5% < 5% tradeoff_rel_threshold)
    # Decisive metric 'risk_score' must NOT be hidden from regressions/trade_offs/explanation.
    ev_b = _build_synthetic_evaluation(role="baseline", risk_score=40.0)
    ev_c = _build_synthetic_evaluation(role="candidate", risk_score=41.0)
    comp_r = comparator.compare_evaluations(ev_b, ev_c, cond)
    assert comp_r.winner == ComparisonWinner.BASELINE
    assert comp_r.winner_basis == "risk_score"
    assert any("risk score R worsened" in msg for msg in comp_r.regressions)
    assert any(t.metric_name == "risk_score" for t in comp_r.trade_offs)
    assert "risk score R worsened" in comp_r.explanation

    # 2. Boundary around risk_tie_tolerance = 0.5 (0.51 -> risk_score; 0.49 -> tie-breakers)
    comp_gt = comparator.compare_evaluations(
        _build_synthetic_evaluation(role="baseline", risk_score=40.0, rms_lat_m=0.20),
        _build_synthetic_evaluation(role="candidate", risk_score=40.51, rms_lat_m=0.05),
        cond,
    )
    assert comp_gt.winner == ComparisonWinner.BASELINE
    assert comp_gt.winner_basis == "risk_score"

    # Within 0.5 (0.49): Tier 5 picks rms_lateral_error_m FIRST (beats max_abs_lateral_error_m)
    comp_tb1 = comparator.compare_evaluations(
        _build_synthetic_evaluation(
            role="baseline", risk_score=40.0, rms_lat_m=0.10, max_lat_m=0.20, rms_steer_rate_rps=0.05
        ),
        _build_synthetic_evaluation(
            role="candidate", risk_score=40.49, rms_lat_m=0.05, max_lat_m=0.35, rms_steer_rate_rps=0.20
        ),
        cond,
    )
    assert comp_tb1.winner == ComparisonWinner.CANDIDATE
    assert comp_tb1.winner_basis == "tiebreaker_rms_lateral_error_m"

    # rms_lateral_error_m tied (<= 0.005): Tier 5 picks max_abs_lateral_error_m SECOND
    comp_tb2 = comparator.compare_evaluations(
        _build_synthetic_evaluation(
            role="baseline", risk_score=40.0, rms_lat_m=0.100, max_lat_m=0.30, rms_steer_rate_rps=0.05
        ),
        _build_synthetic_evaluation(
            role="candidate", risk_score=40.0, rms_lat_m=0.102, max_lat_m=0.20, rms_steer_rate_rps=0.20
        ),
        cond,
    )
    assert comp_tb2.winner == ComparisonWinner.CANDIDATE
    assert comp_tb2.winner_basis == "tiebreaker_max_abs_lateral_error_m"

    # Both lateral metrics tied: Tier 5 picks rms_steering_rate_rps THIRD (even if < 5% rel)
    comp_tb3 = comparator.compare_evaluations(
        _build_synthetic_evaluation(
            role="baseline", risk_score=40.0, rms_lat_m=0.10, max_lat_m=0.25, rms_steer_rate_rps=0.500
        ),
        _build_synthetic_evaluation(
            role="candidate", risk_score=40.0, rms_lat_m=0.10, max_lat_m=0.25, rms_steer_rate_rps=0.515
        ),
        cond,
    )
    assert comp_tb3.winner == ComparisonWinner.BASELINE
    assert comp_tb3.winner_basis == "tiebreaker_rms_steering_rate_rps"
    assert any(t.metric_name == "rms_steering_rate_rps" for t in comp_tb3.trade_offs)

    # final_abs_heading_error_rad & min_offroad_margin_m surfaced when meaningfully changed
    comp_extra = comparator.compare_evaluations(
        _build_synthetic_evaluation(
            role="baseline", risk_score=40.0, final_head_rad=0.050, min_offroad_margin_m=1.50
        ),
        _build_synthetic_evaluation(
            role="candidate", risk_score=40.0, final_head_rad=0.010, min_offroad_margin_m=1.90
        ),
        cond,
    )
    surfaced = {t.metric_name for t in comp_extra.trade_offs}
    assert "final_abs_heading_error_rad" in surfaced
    assert "min_offroad_margin_m" in surfaced


def test_hand_calculated_zoh_metrics_and_model_validation():
    # Non-uniform dt intervals: [0.1, 0.3] over [0.0, 0.4] s (total 0.4 s)
    df = pd.DataFrame(
        {
            "time_s": [0.0, 0.1, 0.4],
            "x_m": [0.0, 2.0, 8.0],
            "y_m": [0.1, -0.2, 0.3],
            "heading_rad": [0.02, -0.04, 0.06],
            "speed_mps": [20.0, 20.0, 20.0],
            "lateral_error_m": [0.9, 0.9, 0.9],  # biased/observed differs from truth
            "heading_error_rad": [0.5, 0.5, 0.5],
            "sensor_valid": [True, True, True],
            "steering_angle_rad": [0.1, -0.2, -0.2],
            "fault_active": [False, True, True],
            "fault_activated": ["", "bias_1", ""],
            "true_lateral_error_m": [0.1, -0.2, 0.3],
            "true_heading_error_rad": [0.02, -0.04, 0.06],
            "true_curvature_1pm": [0.0, 0.0, 0.0],
        }
    )
    scenario = ScenarioConfig(
        scenario_id="ZOH_TEST",
        road_type="straight",
        speed=20.0,
        lane_width=3.5,
        curvature=0.0,
        initial_lateral_position=0.1,
        initial_heading=0.02,
    )
    sim_cfg = SimulationConfig(time_step_s=0.1, duration_s=0.4)
    sim_res = SimulationResult(
        scenario_id="ZOH_TEST",
        controller_name="test_ctrl",
        telemetry=df,
        simulation_status=SimulationStatus.COMPLETED,
    )
    assessment = RiskEngine(sim_config=sim_cfg).evaluate(sim_res, scenario)
    decision = SafetyOracle().evaluate(assessment)
    metrics = extract_run_metrics(sim_res, decision, assessment, sim_config=sim_cfg)

    # Hand-calculated ZOH over dt=[0.1, 0.3], total=0.4 (terminal sample has zero weight in RMS)
    expected_rms_lat = math.sqrt((0.1 * (0.1 ** 2) + 0.3 * ((-0.2) ** 2)) / 0.4)
    expected_rms_head = math.sqrt((0.1 * (0.02 ** 2) + 0.3 * ((-0.04) ** 2)) / 0.4)
    expected_rms_steer = math.sqrt((0.1 * (0.1 ** 2) + 0.3 * ((-0.2) ** 2)) / 0.4)

    assert metrics.rms_lateral_error_m == pytest.approx(expected_rms_lat)
    assert metrics.rms_heading_error_rad == pytest.approx(expected_rms_head)
    assert metrics.rms_steering_rad == pytest.approx(expected_rms_steer)
    assert metrics.max_abs_lateral_error_m == pytest.approx(0.3)
    assert metrics.final_abs_lateral_error_m == pytest.approx(0.3)
    assert metrics.final_abs_heading_error_rad == pytest.approx(0.06)
    assert metrics.max_abs_steering_rad == pytest.approx(0.2)
    assert metrics.min_lane_margin_m == pytest.approx(1.75 - 0.3)
    assert metrics.min_offroad_margin_m == pytest.approx(2.25 - 0.3)
    assert metrics.fault_activated is True
    assert metrics.first_fault_activation_time_s == pytest.approx(0.1)

    # Model invariant checks added in Phase 9 fixes
    with pytest.raises(TypeError, match="mapping"):
        ExecutionConditions(
            scenario_id="X",
            road_type="straight",
            speed_mps=15.0,
            lane_width_m=3.5,
            curvature_1pm=0.0,
            initial_lateral_position_m=0.0,
            initial_heading_rad=0.0,
            time_step_s=0.02,
            duration_s=5.0,
            num_steps=250,
            wheelbase_m=2.7,
            max_steering_angle_rad=0.5,
            offroad_margin_m=0.5,
            random_seed=42,
            faults_configured=True,
            faults_enabled_for_scenario=True,
            fault_profile_name=None,
            fault_specs=("not_a_mapping",),  # type: ignore[arg-type]
            condition_fingerprint="abc",
        )

    ev_valid = _build_synthetic_evaluation(role="baseline")
    with pytest.raises(ComparisonValidationError, match="first_fault_activation_time_s"):
        RunMetrics(
            simulation_status=SimulationStatus.COMPLETED,
            sample_count=10,
            duration_s=1.0,
            completion_fraction=1.0,
            distance_m=10.0,
            data_sufficient=True,
            max_abs_lateral_error_m=0.1,
            rms_lateral_error_m=0.05,
            final_abs_lateral_error_m=0.05,
            max_abs_heading_error_rad=0.01,
            rms_heading_error_rad=0.01,
            final_abs_heading_error_rad=0.01,
            lane_departure_fraction=0.0,
            warning_zone_fraction=0.0,
            min_lane_margin_m=1.65,
            min_offroad_margin_m=2.15,
            max_abs_steering_rad=0.05,
            rms_steering_rad=0.02,
            rms_steering_rate_rps=0.01,
            steering_saturation_fraction=0.0,
            fault_columns_present=True,
            fault_active_fraction=0.0,
            sensor_invalid_fraction=0.0,
            post_fault_max_abs_lateral_error_m=None,
            fault_activated=False,
            first_fault_activation_time_s=0.5,
            risk_score=10.0,
            factor_scores={"S": 0.1, "L": 0.1, "E": 0.1, "P": 0.1},
            oracle_outcome=SafetyOutcome.PASS,
            triggered_rule_ids=(),
        )
    with pytest.raises(ComparisonValidationError, match="oracle_improvements"):
        comp_sample = ControllerComparator(sim_config=SimulationConfig(duration_s=10.0)).compare_evaluations(
            ev_valid,
            _build_synthetic_evaluation(role="candidate"),
            _synthetic_conditions(duration_s=10.0),
        )
        BatchComparisonSummary(
            comparisons=(comp_sample,),
            total_scenarios=1,
            candidate_wins=0,
            baseline_wins=0,
            ties=1,
            inconclusive_count=0,
            baseline_outcome_counts={"PASS": 0, "REVIEW_REQUIRED": 1, "BLOCK_RELEASE": 0},
            candidate_outcome_counts={"PASS": 0, "REVIEW_REQUIRED": 1, "BLOCK_RELEASE": 0},
            oracle_improvements=1,
            oracle_regressions=1,
            mean_risk_delta=0.0,
            best_risk_improvement=None,
            worst_risk_regression=None,
            overall_summary="Invalid summary counts.",
        )


def test_lazy_export_isolation_controller_comparator():
    lazy_code = (
        "import sys; "
        "from comparison import ControllerComparator; "
        "forbidden = ['simulator', 'controller', 'faults', 'scenarios', 'pygame', 'streamlit']; "
        "loaded = [m for m in forbidden if any(k == m or k.startswith(m + '.') for k in sys.modules)]; "
        "assert not loaded, f'Forbidden modules imported via lazy export: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", lazy_code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


class _MidRunCrashingController(Controller):
    def __init__(self, fail_step: int = 25, name: str = "mid_crash_ctrl") -> None:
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


def test_audit_midrun_error_corrupted_error_timestamps_and_expected_duration_denom():
    s4 = get_preset("S4")

    # 1. Mid-run ERROR after 25 valid steps -> >= 2 telemetry samples, fail-closed BLOCK_RELEASE
    comp_mid = compare_scenario(
        s4,
        sim_config=SHORT,
        candidate_controller=_MidRunCrashingController(fail_step=25),
    )
    assert comp_mid.winner == ComparisonWinner.BASELINE
    assert comp_mid.winner_basis == "run_validity"
    assert comp_mid.candidate.metrics.simulation_status == SimulationStatus.ERROR
    assert comp_mid.candidate.metrics.sample_count == 25
    assert comp_mid.candidate.metrics.duration_s == pytest.approx(24 * SHORT.time_step_s)
    expected_denom = SHORT.num_steps * SHORT.time_step_s
    assert comp_mid.candidate.metrics.completion_fraction == pytest.approx(
        (24 * SHORT.time_step_s) / expected_denom
    )
    assert comp_mid.candidate.metrics.data_sufficient is False
    assert comp_mid.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert comp_mid.candidate.metrics.fault_activated is None

    # Consistent expected_duration_s denominator when duration_s is not an exact dt multiple
    non_mult = SimulationConfig(time_step_s=0.02, duration_s=0.07)  # num_steps=4 -> 0.08 s
    res_bad_steps = run_simulation(s4, _MidRunCrashingController(fail_step=3), config=non_mult)
    assert res_bad_steps.simulation_status == SimulationStatus.ERROR
    dec_bad = evaluate_run_safety(res_bad_steps, s4, fail_closed=True)
    m_err = extract_run_metrics(res_bad_steps, dec_bad, None, sim_config=non_mult)
    assert m_err.completion_fraction == pytest.approx(0.04 / 0.08)

    # 2. ERROR with corrupted / non-uniform timestamps reaches fail-closed evaluation
    res_b_ok = run_simulation(s4, BaselineLKAController(), config=SHORT)
    res_c_ok = run_simulation(s4, CandidateLKAController(), config=SHORT)
    df_corrupt = res_c_ok.telemetry.iloc[:5].copy()
    df_corrupt["time_s"] = [0.0, 0.05, 0.04, 0.20, 0.25]  # non-uniform & non-monotonic
    res_c_corrupt_err = SimulationResult(
        scenario_id="S4",
        controller_name="corrupt_err",
        telemetry=df_corrupt,
        simulation_status=SimulationStatus.ERROR,
    )
    comp_corrupt = compare_runs(res_b_ok, res_c_corrupt_err, s4, sim_config=SHORT)
    assert comp_corrupt.winner == ComparisonWinner.BASELINE
    assert comp_corrupt.winner_basis == "run_validity"
    assert comp_corrupt.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert comp_corrupt.candidate.metrics.data_sufficient is False

    # 3. Unfair COMPLETED run paired with ERROR run is still rejected
    with pytest.raises(UnfairComparisonError, match="expected 30.0000 s"):
        compare_runs(res_b_ok, res_c_corrupt_err, s4, sim_config=DEFAULT_CONFIG)

    df_bad_completed = res_b_ok.telemetry.copy()
    df_bad_completed.loc[2:, "time_s"] = df_bad_completed.loc[2:, "time_s"] + 0.03
    res_b_bad_dt = SimulationResult(
        scenario_id="S4",
        controller_name="bad_dt_completed",
        telemetry=df_bad_completed,
        simulation_status=SimulationStatus.COMPLETED,
    )
    with pytest.raises(UnfairComparisonError, match="uniformly match"):
        compare_runs(res_b_bad_dt, res_c_corrupt_err, s4, sim_config=SHORT)


def test_audit_disabled_faults_completed_both_blocked_nested_nan_and_batch_json(tmp_path):
    s4 = get_preset("S4")
    clean = compare_scenario(s4, sim_config=SHORT)

    # 1. Disabled FaultInjectionConfig & disabled_scenario_ids
    disabled_cfg = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.50),),
        enabled=False,
        name="disabled_profile",
    )
    comp_disabled = compare_scenario(s4, faults=disabled_cfg, sim_config=SHORT)
    assert comp_disabled.conditions.faults_configured is True
    assert comp_disabled.conditions.faults_enabled_for_scenario is False
    assert comp_disabled.baseline.metrics.fault_columns_present is True
    assert comp_disabled.baseline.metrics.fault_activated is False
    assert comp_disabled.candidate.metrics.fault_activated is False
    assert comp_disabled.baseline.metrics.risk_score == pytest.approx(
        clean.baseline.metrics.risk_score
    )

    disabled_s4_cfg = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.50),),
        enabled=True,
        disabled_scenario_ids=("S4",),
        name="skip_s4_profile",
    )
    comp_skip_s4 = compare_scenario(s4, faults=disabled_s4_cfg, sim_config=SHORT)
    assert comp_skip_s4.conditions.faults_configured is True
    assert comp_skip_s4.conditions.faults_enabled_for_scenario is False
    assert comp_skip_s4.baseline.metrics.fault_activated is False
    assert comp_skip_s4.candidate.metrics.fault_activated is False

    # 2. Both COMPLETED and both receiving BLOCK_RELEASE
    strict_block_oracle = SafetyOracleConfig(pass_max_risk_score=5.0, block_min_risk_score=10.0)
    comp_both_blk = compare_scenario(s4, oracle_config=strict_block_oracle)
    assert comp_both_blk.baseline.metrics.simulation_status == SimulationStatus.COMPLETED
    assert comp_both_blk.candidate.metrics.simulation_status == SimulationStatus.COMPLETED
    assert comp_both_blk.both_blocked is True
    assert comp_both_blk.baseline.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert comp_both_blk.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE
    assert comp_both_blk.winner == ComparisonWinner.CANDIDATE
    assert comp_both_blk.winner_basis == "risk_score"
    assert comp_both_blk.risk_and_oracle.exposure_comparable is True
    assert comp_both_blk.risk_and_oracle.exposure_invariant is True
    assert "BLOCK_RELEASE" in comp_both_blk.explanation
    assert "neither controller is safe to release" in comp_both_blk.explanation

    # 3. Recursive nested NaN / +Inf / -Inf rejection in _clean_json_mapping
    cond = _synthetic_conditions(duration_s=10.0)
    base_kwargs = cond.to_dict()
    for bad_val in (float("nan"), float("inf"), float("-inf")):
        nested_bad = (
            {"fault_type": "sensor_bias", "activation": {"thresholds": [0.1, (bad_val,)]}},
        )
        bad_kwargs = dict(base_kwargs, fault_specs=nested_bad)
        with pytest.raises(ComparisonValidationError, match="must be finite"):
            ExecutionConditions(**bad_kwargs)

    ev_ok = _build_synthetic_evaluation(role="baseline")
    with pytest.raises(ComparisonValidationError, match="must be finite"):
        ControllerRunEvaluation(
            role="baseline",
            controller_name="bad_cfg_ctrl",
            controller_config={"gains": {"inner": [1.0, float("nan")]}},
            metrics=ev_ok.metrics,
            risk_assessment=ev_ok.risk_assessment,
            safety_decision=ev_ok.safety_decision,
        )

    # Valid nested container structures remain supported
    valid_nested = ControllerRunEvaluation(
        role="baseline",
        controller_name="ok_cfg_ctrl",
        controller_config={"gains": {"inner": [1.0, (2, "ok", None, True)]}},
        metrics=ev_ok.metrics,
        risk_assessment=ev_ok.risk_assessment,
        safety_decision=ev_ok.safety_decision,
    )
    assert valid_nested.controller_config is not None

    # 4. BatchComparisonSummary JSON serialization (allow_nan=False) including None optionals
    comp_tie = compare_scenario(get_preset("S1"), sim_config=SHORT)
    comp_mid = compare_scenario(
        s4, sim_config=SHORT, candidate_controller=_MidRunCrashingController(fail_step=25)
    )
    batch = ControllerComparator.summarize_batch([comp_tie, comp_mid, comp_disabled])
    batch_dumped = json.dumps(batch.to_dict(), allow_nan=False)
    batch_loaded = json.loads(batch_dumped)
    assert batch_loaded["total_scenarios"] == 3
    assert batch_loaded["worst_risk_regression"] is None
    batch_path = save_comparison_json(batch, comparisons_dir=tmp_path)
    assert batch_path.exists()
    assert json.loads(batch_path.read_text(encoding="utf-8"))["total_scenarios"] == 3
