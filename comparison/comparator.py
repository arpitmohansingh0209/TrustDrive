"""Pure, deterministic Baseline vs Candidate comparator for Phase 9.

This module compares already-executed ``SimulationResult`` objects (or
pre-evaluated ``RiskAssessment`` / ``SafetyDecision`` pairs) without importing
``simulator``, ``controller``, ``faults``, ``scenarios``, Pygame, or Streamlit.

Relative controller performance (``ComparisonWinner``) is strictly separated
from absolute Phase 8 Safety Oracle outcomes (``PASS`` / ``REVIEW_REQUIRED`` /
``BLOCK_RELEASE``).
"""

from dataclasses import asdict
import hashlib
import json
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from analysis.risk_config import DEFAULT_RISK_CONFIG, RiskEngineConfig
from analysis.risk_engine import RiskEngine
from analysis.risk_models import InsufficientDataError, RiskAssessment, RiskValidationError
from comparison.config import ComparisonConfig, DEFAULT_COMPARISON_CONFIG
from comparison.metrics import compute_metric_deltas, extract_run_metrics
from comparison.models import (
    BatchComparisonSummary,
    ComparisonValidationError,
    ComparisonWinner,
    ControllerRunEvaluation,
    ExecutionConditions,
    MetricDelta,
    RiskAndOracleComparison,
    RunMetrics,
    ScenarioComparison,
    TradeOffItem,
    UnfairComparisonError,
)
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus
from validation.oracle_config import DEFAULT_ORACLE_CONFIG, SafetyOracleConfig
from validation.oracle_models import InsufficientAssessmentError, SafetyDecision, SafetyOutcome
from validation.safety_oracle import SafetyOracle

_FAIRNESS_TOL: float = 1e-6
_FAULT_COLS: Tuple[str, ...] = (
    "fault_active",
    "true_lateral_error_m",
    "true_heading_error_rad",
    "true_curvature_1pm",
)

_METRIC_LABELS: Dict[str, str] = {
    "risk_score": "risk score R",
    "completion_fraction": "completion fraction",
    "max_abs_lateral_error_m": "peak |lateral error|",
    "rms_lateral_error_m": "RMS lateral error",
    "final_abs_lateral_error_m": "final |lateral error|",
    "max_abs_heading_error_rad": "peak |heading error|",
    "rms_heading_error_rad": "RMS heading error",
    "final_abs_heading_error_rad": "final |heading error|",
    "lane_departure_fraction": "lane departure fraction",
    "warning_zone_fraction": "warning-zone fraction",
    "min_lane_margin_m": "minimum lane margin",
    "min_offroad_margin_m": "minimum off-road margin",
    "rms_steering_rate_rps": "RMS steering rate",
    "steering_saturation_fraction": "steering saturation fraction",
    "post_fault_max_abs_lateral_error_m": "post-fault peak |lateral error|",
    "factor_S": "Severity S",
    "factor_L": "Likelihood L",
    "factor_P": "Propagation P",
}


def compute_condition_fingerprint(payload: Mapping[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest of canonical execution settings."""
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _extract_initial_sample(
    df: pd.DataFrame, fault_cols_present: bool
) -> Optional[Tuple[float, float, float, float, float, float, float, float]]:
    """Return (t0, x0, y0, head0, speed0, lat0, head_err0, dt0) if extractable."""
    required = (
        "time_s",
        "x_m",
        "y_m",
        "heading_rad",
        "speed_mps",
        "lateral_error_m",
        "heading_error_rad",
    )
    if len(df) < 2 or not all(col in df.columns for col in required):
        return None
    lat_col = "true_lateral_error_m" if fault_cols_present else "lateral_error_m"
    head_col = "true_heading_error_rad" if fault_cols_present else "heading_error_rad"
    try:
        t = pd.to_numeric(df["time_s"], errors="raise").to_numpy(dtype=np.float64)
        x0 = float(pd.to_numeric(df["x_m"].iloc[0], errors="raise"))
        y0 = float(pd.to_numeric(df["y_m"].iloc[0], errors="raise"))
        h0 = float(pd.to_numeric(df["heading_rad"].iloc[0], errors="raise"))
        v0 = float(pd.to_numeric(df["speed_mps"].iloc[0], errors="raise"))
        lat0 = float(pd.to_numeric(df[lat_col].iloc[0], errors="raise"))
        herr0 = float(pd.to_numeric(df[head_col].iloc[0], errors="raise"))
    except (TypeError, ValueError):
        return None
    vals = (float(t[0]), x0, y0, h0, v0, lat0, herr0, float(t[1] - t[0]))
    if not all(math.isfinite(val) for val in vals):
        return None
    return vals


class ControllerComparator:
    """Deterministic, fair Baseline vs Candidate comparator (Phase 9).

    Evaluates paired simulation results using existing Phase 7 :class:`RiskEngine`
    and Phase 8 :class:`SafetyOracle`, verifies identical scenario/run
    conditions, computes SI deltas, determines relative winner/tie/inconclusive
    separately from absolute Safety Oracle verdicts, and surfaces trade-offs.
    """

    def __init__(
        self,
        config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
        *,
        sim_config: SimulationConfig = DEFAULT_CONFIG,
        risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
        oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    ) -> None:
        if not isinstance(config, ComparisonConfig):
            raise TypeError(f"config must be a ComparisonConfig, got {type(config).__name__}")
        if not isinstance(sim_config, SimulationConfig):
            raise TypeError(
                f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}"
            )
        if not isinstance(risk_config, RiskEngineConfig):
            raise TypeError(
                f"risk_config must be a RiskEngineConfig, got {type(risk_config).__name__}"
            )
        if not isinstance(oracle_config, SafetyOracleConfig):
            raise TypeError(
                f"oracle_config must be a SafetyOracleConfig, got {type(oracle_config).__name__}"
            )
        self._config = config
        self._sim_config = sim_config
        self._risk_config = risk_config
        self._oracle_config = oracle_config
        self._risk_engine = RiskEngine(risk_config=risk_config, sim_config=sim_config)
        self._safety_oracle = SafetyOracle(config=oracle_config)

    @property
    def config(self) -> ComparisonConfig:
        return self._config

    @property
    def sim_config(self) -> SimulationConfig:
        return self._sim_config

    @property
    def risk_config(self) -> RiskEngineConfig:
        return self._risk_config

    @property
    def oracle_config(self) -> SafetyOracleConfig:
        return self._oracle_config

    def compare_runs(
        self,
        baseline_result: SimulationResult,
        candidate_result: SimulationResult,
        scenario: Optional[ScenarioConfig] = None,
        *,
        conditions: Optional[ExecutionConditions] = None,
        baseline_controller_config: Optional[Mapping[str, Any]] = None,
        candidate_controller_config: Optional[Mapping[str, Any]] = None,
        baseline_failure_reason: Optional[str] = None,
        candidate_failure_reason: Optional[str] = None,
    ) -> ScenarioComparison:
        """Compare two already-executed ``SimulationResult`` objects."""
        if not isinstance(baseline_result, SimulationResult):
            raise TypeError(
                f"baseline_result must be a SimulationResult, got {type(baseline_result).__name__}"
            )
        if not isinstance(candidate_result, SimulationResult):
            raise TypeError(
                f"candidate_result must be a SimulationResult, got {type(candidate_result).__name__}"
            )
        if scenario is not None and not isinstance(scenario, ScenarioConfig):
            raise TypeError(
                f"scenario must be a ScenarioConfig or None, got {type(scenario).__name__}"
            )
        if conditions is not None and not isinstance(conditions, ExecutionConditions):
            raise TypeError(
                f"conditions must be an ExecutionConditions or None, got {type(conditions).__name__}"
            )

        self._verify_paired_run_fairness(
            baseline_result=baseline_result,
            candidate_result=candidate_result,
            scenario=scenario,
            conditions=conditions,
        )

        b_eval = self._evaluate_single_run(
            role="baseline",
            result=baseline_result,
            scenario=scenario,
            controller_config=baseline_controller_config,
            explicit_failure_reason=baseline_failure_reason,
        )
        c_eval = self._evaluate_single_run(
            role="candidate",
            result=candidate_result,
            scenario=scenario,
            controller_config=candidate_controller_config,
            explicit_failure_reason=candidate_failure_reason,
        )

        resolved_conditions, extra_assumptions = self._resolve_conditions(
            baseline_result=baseline_result,
            candidate_result=candidate_result,
            scenario=scenario,
            conditions=conditions,
            b_eval=b_eval,
            c_eval=c_eval,
        )

        return self.compare_evaluations(
            baseline=b_eval,
            candidate=c_eval,
            conditions=resolved_conditions,
            extra_assumptions=extra_assumptions,
        )

    def compare_evaluations(
        self,
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
        conditions: ExecutionConditions,
        *,
        extra_assumptions: Tuple[str, ...] = (),
    ) -> ScenarioComparison:
        """Compare two pre-evaluated ``ControllerRunEvaluation`` objects."""
        if not isinstance(baseline, ControllerRunEvaluation) or baseline.role != "baseline":
            raise ComparisonValidationError(
                "baseline must be a ControllerRunEvaluation with role='baseline'"
            )
        if not isinstance(candidate, ControllerRunEvaluation) or candidate.role != "candidate":
            raise ComparisonValidationError(
                "candidate must be a ControllerRunEvaluation with role='candidate'"
            )
        if not isinstance(conditions, ExecutionConditions):
            raise TypeError("conditions must be an ExecutionConditions")

        if self._config.require_identical_conditions:
            if (
                baseline.safety_decision.scenario_id != conditions.scenario_id
                or candidate.safety_decision.scenario_id != conditions.scenario_id
            ):
                raise UnfairComparisonError(
                    "Baseline and Candidate scenario_id values must match ExecutionConditions.scenario_id"
                )
            if (
                baseline.metrics.fault_columns_present != candidate.metrics.fault_columns_present
                and baseline.metrics.sample_count >= 2
                and candidate.metrics.sample_count >= 2
            ):
                raise UnfairComparisonError(
                    "Fairness violation: one run contains fault telemetry columns while the other does not."
                )
            if (
                baseline.metrics.simulation_status == SimulationStatus.COMPLETED
                and candidate.metrics.simulation_status == SimulationStatus.COMPLETED
                and not math.isclose(
                    baseline.metrics.duration_s,
                    candidate.metrics.duration_s,
                    rel_tol=1e-9,
                    abs_tol=_FAIRNESS_TOL,
                )
            ):
                raise UnfairComparisonError(
                    f"Fairness violation: both runs COMPLETED with different durations "
                    f"({baseline.metrics.duration_s:.4f} s vs {candidate.metrics.duration_s:.4f} s)."
                )
            expected_dur = self._sim_config.num_steps * self._sim_config.time_step_s
            for label, eval_item in (("Baseline", baseline), ("Candidate", candidate)):
                if eval_item.metrics.simulation_status == SimulationStatus.COMPLETED and not math.isclose(
                    eval_item.metrics.duration_s,
                    expected_dur,
                    rel_tol=1e-9,
                    abs_tol=_FAIRNESS_TOL,
                ):
                    raise UnfairComparisonError(
                        f"Fairness violation: {label} run COMPLETED with duration "
                        f"{eval_item.metrics.duration_s:.4f} s, expected {expected_dur:.4f} s "
                        f"from SimulationConfig."
                    )

        metric_deltas = compute_metric_deltas(
            baseline.metrics, candidate.metrics, self._config
        )
        risk_and_oracle, exposure_notes = self._compare_risk_and_oracle(
            baseline, candidate
        )
        if self._config.require_identical_conditions:
            if (
                baseline.risk_assessment is not None
                and candidate.risk_assessment is not None
            ):
                b_sum = baseline.risk_assessment.summary
                c_sum = candidate.risk_assessment.summary
                for field_label, b_val, c_val in (
                    ("lane_width_m", b_sum.lane_width_m, c_sum.lane_width_m),
                    ("offroad_limit_m", b_sum.offroad_limit_m, c_sum.offroad_limit_m),
                    ("curvature_1pm", b_sum.curvature_1pm, c_sum.curvature_1pm),
                ):
                    if not math.isclose(b_val, c_val, rel_tol=1e-9, abs_tol=_FAIRNESS_TOL):
                        raise UnfairComparisonError(
                            f"Fairness violation: {field_label} differs between Baseline "
                            f"({b_val}) and Candidate ({c_val})."
                        )
            if risk_and_oracle.exposure_comparable and not risk_and_oracle.exposure_invariant:
                raise UnfairComparisonError(
                    "Fairness violation: Exposure E differed between equal-duration runs "
                    "(incompatible speed, road curvature, or lane width)."
                )

        winner, winner_basis = self._determine_winner(
            baseline, candidate, risk_and_oracle, metric_deltas
        )
        both_blocked = (
            baseline.safety_decision.blocked and candidate.safety_decision.blocked
        )
        decisive_metric: Optional[str] = None
        if winner_basis == "risk_score":
            decisive_metric = "risk_score"
        elif winner_basis.startswith("tiebreaker_"):
            decisive_metric = winner_basis[len("tiebreaker_") :]

        fault_imp, fault_reg, fault_items, fault_note, fault_assumption = (
            self._analyze_fault_activation(baseline, candidate, self._config)
        )
        improvements, regressions, trade_offs = self._extract_trade_offs(
            baseline,
            candidate,
            risk_and_oracle,
            metric_deltas,
            decisive_metric=decisive_metric,
            extra_improvements=fault_imp,
            extra_regressions=fault_reg,
            extra_trade_offs=fault_items,
        )
        explanation = self._build_explanation(
            scenario_id=conditions.scenario_id,
            baseline=baseline,
            candidate=candidate,
            risk_and_oracle=risk_and_oracle,
            metric_deltas=metric_deltas,
            winner=winner,
            winner_basis=winner_basis,
            both_blocked=both_blocked,
            improvements=improvements,
            regressions=regressions,
            fault_activation_note=fault_note,
        )

        assumptions = (
            self._config.prototype_assumptions()
            + tuple(extra_assumptions)
            + exposure_notes
            + ((fault_assumption,) if fault_assumption is not None else ())
        )
        return ScenarioComparison(
            scenario_id=conditions.scenario_id,
            conditions=conditions,
            baseline=baseline,
            candidate=candidate,
            metric_deltas=metric_deltas,
            risk_and_oracle=risk_and_oracle,
            winner=winner,
            winner_basis=winner_basis,
            both_blocked=both_blocked,
            improvements=improvements,
            regressions=regressions,
            trade_offs=trade_offs,
            explanation=explanation,
            assumptions=assumptions,
        )

    @staticmethod
    def summarize_batch(
        comparisons: Iterable[ScenarioComparison],
    ) -> BatchComparisonSummary:
        """Aggregate multiple ``ScenarioComparison`` results factually (no release gates)."""
        if isinstance(comparisons, (str, bytes)):
            raise TypeError("comparisons must be an iterable of ScenarioComparison")
        comp_tuple = tuple(comparisons)
        if not comp_tuple:
            raise ComparisonValidationError(
                "comparisons must contain at least one ScenarioComparison"
            )
        for idx, item in enumerate(comp_tuple):
            if not isinstance(item, ScenarioComparison):
                raise TypeError(
                    f"comparisons[{idx}] must be a ScenarioComparison, got {type(item).__name__}"
                )

        c_wins = sum(1 for c in comp_tuple if c.winner == ComparisonWinner.CANDIDATE)
        b_wins = sum(1 for c in comp_tuple if c.winner == ComparisonWinner.BASELINE)
        ties = sum(1 for c in comp_tuple if c.winner == ComparisonWinner.TIE)
        inconc = sum(1 for c in comp_tuple if c.winner == ComparisonWinner.INCONCLUSIVE)

        base_counts = {o.value: 0 for o in SafetyOutcome}
        cand_counts = {o.value: 0 for o in SafetyOutcome}
        oracle_imp = 0
        oracle_reg = 0
        risk_deltas: List[Tuple[str, float]] = []

        for item in comp_tuple:
            base_counts[item.baseline.safety_decision.outcome.value] += 1
            cand_counts[item.candidate.safety_decision.outcome.value] += 1
            if item.risk_and_oracle.outcome_shift == "improved":
                oracle_imp += 1
            elif item.risk_and_oracle.outcome_shift == "regressed":
                oracle_reg += 1
            if item.risk_and_oracle.risk_score_delta is not None:
                risk_deltas.append((item.scenario_id, item.risk_and_oracle.risk_score_delta))

        mean_risk_delta: Optional[float] = None
        best_imp: Optional[Tuple[str, float]] = None
        worst_reg: Optional[Tuple[str, float]] = None
        if risk_deltas:
            mean_val = sum(d for _, d in risk_deltas) / len(risk_deltas)
            mean_risk_delta = 0.0 if mean_val == 0.0 else mean_val
            min_pair = min(risk_deltas, key=lambda pair: pair[1])
            if min_pair[1] < 0.0:
                best_imp = min_pair
            max_pair = max(risk_deltas, key=lambda pair: pair[1])
            if max_pair[1] > 0.0:
                worst_reg = max_pair

        total = len(comp_tuple)
        mean_str = f"{mean_risk_delta:+.2f} pts" if mean_risk_delta is not None else "N/A"
        overall_summary = (
            f"Compared {total} scenario(s): candidate_wins={c_wins}, baseline_wins={b_wins}, "
            f"ties={ties}, inconclusive={inconc}; Safety Oracle shifts: "
            f"{oracle_imp} improved, {oracle_reg} regressed; "
            f"baseline PASS={base_counts['PASS']}/{total}, "
            f"candidate PASS={cand_counts['PASS']}/{total}; "
            f"mean risk delta (cand - base)={mean_str}. "
            "Informational Phase 9 comparison only (no Phase 10 release gate applied)."
        )

        return BatchComparisonSummary(
            comparisons=comp_tuple,
            total_scenarios=total,
            candidate_wins=c_wins,
            baseline_wins=b_wins,
            ties=ties,
            inconclusive_count=inconc,
            baseline_outcome_counts=base_counts,
            candidate_outcome_counts=cand_counts,
            oracle_improvements=oracle_imp,
            oracle_regressions=oracle_reg,
            mean_risk_delta=mean_risk_delta,
            best_risk_improvement=best_imp,
            worst_risk_regression=worst_reg,
            overall_summary=overall_summary,
        )

    def _verify_paired_run_fairness(
        self,
        *,
        baseline_result: SimulationResult,
        candidate_result: SimulationResult,
        scenario: Optional[ScenarioConfig],
        conditions: Optional[ExecutionConditions],
    ) -> None:
        if baseline_result.scenario_id != candidate_result.scenario_id:
            raise UnfairComparisonError(
                f"Cannot compare different scenarios: baseline={baseline_result.scenario_id!r} "
                f"vs candidate={candidate_result.scenario_id!r}"
            )
        if scenario is not None and scenario.scenario_id != baseline_result.scenario_id:
            raise UnfairComparisonError(
                f"ScenarioConfig.scenario_id ({scenario.scenario_id!r}) does not match "
                f"SimulationResult.scenario_id ({baseline_result.scenario_id!r})"
            )
        if conditions is not None and conditions.scenario_id != baseline_result.scenario_id:
            raise UnfairComparisonError(
                f"ExecutionConditions.scenario_id ({conditions.scenario_id!r}) does not match "
                f"SimulationResult.scenario_id ({baseline_result.scenario_id!r})"
            )

        if not self._config.require_identical_conditions:
            return

        b_df = baseline_result.telemetry
        c_df = candidate_result.telemetry
        b_is_error = baseline_result.simulation_status == SimulationStatus.ERROR
        c_is_error = candidate_result.simulation_status == SimulationStatus.ERROR
        b_fault_cols = all(col in b_df.columns for col in _FAULT_COLS)
        c_fault_cols = all(col in c_df.columns for col in _FAULT_COLS)
        if not (b_is_error or c_is_error):
            if len(b_df) >= 2 and len(c_df) >= 2 and b_fault_cols != c_fault_cols:
                raise UnfairComparisonError(
                    "Fairness violation: fault telemetry column presence differs between Baseline and Candidate."
                )

        # Validate each non-ERROR run's own time grid and COMPLETED duration independently
        # so ERROR runs with corrupted timestamps reach fail-closed evaluation while unfair
        # COMPLETED runs are never accepted silently.
        expected_dur = self._sim_config.num_steps * self._sim_config.time_step_s
        run_times: Dict[str, Optional[np.ndarray]] = {}
        for label, run_res, df_item, is_err in (
            ("Baseline", baseline_result, b_df, b_is_error),
            ("Candidate", candidate_result, c_df, c_is_error),
        ):
            t_arr: Optional[np.ndarray] = None
            if not is_err and "time_s" in df_item.columns and len(df_item) >= 2:
                try:
                    parsed_t = pd.to_numeric(df_item["time_s"], errors="raise").to_numpy(
                        dtype=np.float64
                    )
                except (TypeError, ValueError):
                    parsed_t = None
                if parsed_t is not None and np.all(np.isfinite(parsed_t)):
                    t_arr = parsed_t
                    dt_arr = np.diff(t_arr)
                    if not np.allclose(
                        dt_arr, self._sim_config.time_step_s, rtol=1e-9, atol=_FAIRNESS_TOL
                    ):
                        raise UnfairComparisonError(
                            f"Fairness violation: {label} telemetry intervals do not uniformly match "
                            f"SimulationConfig.time_step_s ({self._sim_config.time_step_s} s)."
                        )
            run_times[label] = t_arr

        if not (b_is_error or c_is_error):
            b_init = _extract_initial_sample(b_df, b_fault_cols)
            c_init = _extract_initial_sample(c_df, c_fault_cols)
            if b_init is not None and c_init is not None:
                labels = (
                    "initial time_s",
                    "initial x_m",
                    "initial y_m",
                    "initial heading_rad",
                    "initial speed_mps",
                    "initial lateral_error",
                    "initial heading_error",
                    "time_step_s",
                )
                for label, b_val, c_val in zip(labels, b_init, c_init):
                    if not math.isclose(b_val, c_val, rel_tol=1e-9, abs_tol=_FAIRNESS_TOL):
                        raise UnfairComparisonError(
                            f"Fairness violation: {label} differs between Baseline ({b_val}) "
                            f"and Candidate ({c_val})."
                        )

            b_times = run_times["Baseline"]
            c_times = run_times["Candidate"]
            if b_times is not None and c_times is not None:
                common_len = min(len(b_times), len(c_times))
                if not np.allclose(
                    b_times[:common_len], c_times[:common_len], rtol=1e-9, atol=_FAIRNESS_TOL
                ):
                    raise UnfairComparisonError(
                        "Fairness violation: paired telemetry timestamps diverge between Baseline and Candidate."
                    )

                b_dur = float(b_times[-1] - b_times[0])
                c_dur = float(c_times[-1] - c_times[0])
                if (
                    baseline_result.simulation_status == SimulationStatus.COMPLETED
                    and candidate_result.simulation_status == SimulationStatus.COMPLETED
                    and not math.isclose(b_dur, c_dur, rel_tol=1e-9, abs_tol=_FAIRNESS_TOL)
                ):
                    raise UnfairComparisonError(
                        f"Fairness violation: both runs COMPLETED with different durations "
                        f"({b_dur:.4f} s vs {c_dur:.4f} s)."
                    )

        for label, run_res, is_err in (
            ("Baseline", baseline_result, b_is_error),
            ("Candidate", candidate_result, c_is_error),
        ):
            t_arr = run_times[label]
            if (
                not is_err
                and run_res.simulation_status == SimulationStatus.COMPLETED
                and t_arr is not None
            ):
                dur = float(t_arr[-1] - t_arr[0])
                if not math.isclose(dur, expected_dur, rel_tol=1e-9, abs_tol=_FAIRNESS_TOL):
                    raise UnfairComparisonError(
                        f"Fairness violation: {label} run COMPLETED with duration {dur:.4f} s, "
                        f"expected {expected_dur:.4f} s from SimulationConfig."
                    )

        if (
            not (b_is_error or c_is_error)
            and scenario is None
            and b_fault_cols
            and c_fault_cols
            and len(b_df) >= 2
            and len(c_df) >= 2
        ):
            try:
                b_curv = pd.to_numeric(b_df["true_curvature_1pm"], errors="raise").to_numpy(
                    dtype=np.float64
                )
                c_curv = pd.to_numeric(c_df["true_curvature_1pm"], errors="raise").to_numpy(
                    dtype=np.float64
                )
            except (TypeError, ValueError):
                b_curv = None
                c_curv = None
            if b_curv is not None and c_curv is not None:
                common_curv = min(len(b_curv), len(c_curv))
                if (
                    np.all(np.isfinite(b_curv))
                    and np.all(np.isfinite(c_curv))
                    and not np.allclose(
                        b_curv[:common_curv], c_curv[:common_curv], rtol=1e-9, atol=_FAIRNESS_TOL
                    )
                ):
                    raise UnfairComparisonError(
                        "Fairness violation: true_curvature_1pm differs between Baseline and Candidate."
                    )

    def _evaluate_single_run(
        self,
        *,
        role: str,
        result: SimulationResult,
        scenario: Optional[ScenarioConfig],
        controller_config: Optional[Mapping[str, Any]],
        explicit_failure_reason: Optional[str],
    ) -> ControllerRunEvaluation:
        assessment: Optional[RiskAssessment] = None
        failure_reason = explicit_failure_reason

        try:
            assessment = self._risk_engine.evaluate(result, scenario)
            decision = self._safety_oracle.evaluate(assessment)
        except (
            InsufficientDataError,
            RiskValidationError,
            InsufficientAssessmentError,
        ) as exc:
            if not self._config.fail_closed_oracle:
                raise
            assessment = None
            decision = self._safety_oracle.evaluate_run(
                result,
                scenario,
                risk_engine=self._risk_engine,
                fail_closed=True,
            )
            if failure_reason is None:
                failure_reason = f"{type(exc).__name__}: {exc}"

        metrics = extract_run_metrics(
            result, decision, assessment, sim_config=self._sim_config
        )
        ctrl_name = (
            result.controller_name.strip()
            if isinstance(result.controller_name, str) and result.controller_name.strip()
            else role
        )
        return ControllerRunEvaluation(
            role=role,
            controller_name=ctrl_name,
            controller_config=controller_config,
            metrics=metrics,
            risk_assessment=assessment,
            safety_decision=decision,
            failure_reason=failure_reason,
        )

    def _resolve_conditions(
        self,
        *,
        baseline_result: SimulationResult,
        candidate_result: SimulationResult,
        scenario: Optional[ScenarioConfig],
        conditions: Optional[ExecutionConditions],
        b_eval: ControllerRunEvaluation,
        c_eval: ControllerRunEvaluation,
    ) -> Tuple[ExecutionConditions, Tuple[str, ...]]:
        if conditions is not None:
            return conditions, ()

        extra: List[str] = []
        if scenario is not None:
            road_type = scenario.road_type
            speed = float(scenario.speed)
            lane_width = float(scenario.lane_width)
            curvature = float(scenario.curvature)
            init_lat = float(scenario.initial_lateral_position)
            init_head = float(scenario.initial_heading)
        else:
            extra.append(
                "ScenarioConfig was not provided to compare_runs(); road geometry in "
                "ExecutionConditions was inferred from telemetry/SimulationConfig."
            )
            ref_assess = b_eval.risk_assessment or c_eval.risk_assessment
            if ref_assess is not None:
                speed = float(ref_assess.summary.mean_speed_mps)
                lane_width = float(ref_assess.summary.lane_width_m)
                curvature = float(ref_assess.summary.curvature_1pm)
            else:
                speed = float(self._sim_config.default_speed_mps)
                lane_width = float(self._sim_config.lane_width_m)
                curvature = 0.0
            road_type = "curved" if abs(curvature) >= 1e-9 else "straight"
            init_lat = 0.0
            init_head = 0.0

        faults_cfg = bool(
            b_eval.metrics.fault_columns_present or c_eval.metrics.fault_columns_present
        )
        faults_active = bool(
            (b_eval.metrics.fault_active_fraction or 0.0) > 0.0
            or (c_eval.metrics.fault_active_fraction or 0.0) > 0.0
        )

        payload: Dict[str, Any] = {
            "scenario": {
                "scenario_id": baseline_result.scenario_id,
                "road_type": road_type,
                "speed": speed,
                "lane_width": lane_width,
                "curvature": curvature,
                "initial_lateral_position": init_lat,
                "initial_heading": init_head,
            },
            "sim_config": asdict(self._sim_config),
            "risk_config": asdict(self._risk_config),
            "oracle_config": asdict(self._oracle_config),
            "faults_configured": faults_cfg,
        }
        fingerprint = compute_condition_fingerprint(payload)
        resolved = ExecutionConditions(
            scenario_id=baseline_result.scenario_id,
            road_type=road_type,
            speed_mps=speed,
            lane_width_m=lane_width,
            curvature_1pm=curvature,
            initial_lateral_position_m=init_lat,
            initial_heading_rad=init_head,
            time_step_s=self._sim_config.time_step_s,
            duration_s=self._sim_config.duration_s,
            num_steps=self._sim_config.num_steps,
            wheelbase_m=self._sim_config.wheelbase_m,
            max_steering_angle_rad=self._sim_config.max_steering_angle_rad,
            offroad_margin_m=self._sim_config.offroad_margin_m,
            random_seed=self._sim_config.random_seed,
            faults_configured=faults_cfg,
            faults_enabled_for_scenario=faults_active,
            fault_profile_name=None,
            fault_specs=(),
            condition_fingerprint=fingerprint,
        )
        return resolved, tuple(extra)

    @staticmethod
    def _compare_risk_and_oracle(
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
    ) -> Tuple[RiskAndOracleComparison, Tuple[str, ...]]:
        b_m = baseline.metrics
        c_m = candidate.metrics
        b_dec = baseline.safety_decision
        c_dec = candidate.safety_decision

        b_risk = b_m.risk_score
        c_risk = c_m.risk_score
        r_delta: Optional[float] = None
        if b_risk is not None and c_risk is not None:
            raw = c_risk - b_risk
            r_delta = 0.0 if raw == 0.0 else float(raw)

        # Approved decision #6: Compare Exposure E only when data validity and
        # duration make the comparison meaningful.
        exposure_comparable = (
            b_m.data_sufficient
            and c_m.data_sufficient
            and math.isclose(b_m.duration_s, c_m.duration_s, rel_tol=1e-6, abs_tol=1e-6)
        )
        exposure_notes: List[str] = []
        factor_deltas: Dict[str, Optional[float]] = {}
        b_fac = b_m.factor_scores or {}
        c_fac = c_m.factor_scores or {}
        for key in ("S", "L", "E", "P"):
            if key == "E" and not exposure_comparable:
                factor_deltas[key] = None
                continue
            bv = b_fac.get(key)
            cv = c_fac.get(key)
            if bv is not None and cv is not None:
                diff = cv - bv
                factor_deltas[key] = 0.0 if diff == 0.0 else float(diff)
            else:
                factor_deltas[key] = None

        exposure_invariant: Optional[bool]
        if exposure_comparable:
            e_diff = factor_deltas["E"]
            assert e_diff is not None
            exposure_invariant = abs(e_diff) <= 1e-6
            if not exposure_invariant:
                exposure_notes.append(
                    f"Exposure E differed slightly ({e_diff:+.4f}) despite matching duration; "
                    "check speed or curvature inputs."
                )
        else:
            exposure_invariant = None
            exposure_notes.append(
                "Exposure E comparison omitted because run durations or data validity differed "
                f"(baseline={b_m.duration_s:.2f}s/sufficient={b_m.data_sufficient}, "
                f"candidate={c_m.duration_s:.2f}s/sufficient={c_m.data_sufficient})."
            )

        if c_dec.outcome.precedence < b_dec.outcome.precedence:
            shift = "improved"
        elif c_dec.outcome.precedence > b_dec.outcome.precedence:
            shift = "regressed"
        else:
            shift = "unchanged"

        b_set = set(b_dec.triggered_rule_ids)
        c_set = set(c_dec.triggered_rule_ids)
        b_only = tuple(r for r in b_dec.triggered_rule_ids if r not in c_set)
        c_only = tuple(r for r in c_dec.triggered_rule_ids if r not in b_set)
        shared = tuple(r for r in b_dec.triggered_rule_ids if r in c_set)

        return (
            RiskAndOracleComparison(
                baseline_risk_score=b_risk,
                candidate_risk_score=c_risk,
                risk_score_delta=r_delta,
                factor_deltas=factor_deltas,
                exposure_comparable=exposure_comparable,
                exposure_invariant=exposure_invariant,
                baseline_outcome=b_dec.outcome,
                candidate_outcome=c_dec.outcome,
                outcome_shift=shift,
                baseline_only_triggered_rules=b_only,
                candidate_only_triggered_rules=c_only,
                shared_triggered_rules=shared,
            ),
            tuple(exposure_notes),
        )

    def _determine_winner(
        self,
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
        risk_and_oracle: RiskAndOracleComparison,
        metric_deltas: Mapping[str, MetricDelta],
    ) -> Tuple[ComparisonWinner, str]:
        b_m = baseline.metrics
        c_m = candidate.metrics

        # Tier 1: Data validity
        if not b_m.data_sufficient and not c_m.data_sufficient:
            return ComparisonWinner.INCONCLUSIVE, "both_runs_invalid"
        if c_m.data_sufficient and not b_m.data_sufficient:
            return ComparisonWinner.CANDIDATE, "run_validity"
        if b_m.data_sufficient and not c_m.data_sufficient:
            return ComparisonWinner.BASELINE, "run_validity"

        # Tier 2: Simulation completion (COMPLETED beats TERMINATED_EARLY)
        b_comp = b_m.simulation_status == SimulationStatus.COMPLETED
        c_comp = c_m.simulation_status == SimulationStatus.COMPLETED
        if c_comp and not b_comp:
            return ComparisonWinner.CANDIDATE, "simulation_completion"
        if b_comp and not c_comp:
            return ComparisonWinner.BASELINE, "simulation_completion"

        # Tier 3: Safety Oracle outcome (PASS > REVIEW_REQUIRED > BLOCK_RELEASE)
        if risk_and_oracle.outcome_shift == "improved":
            return ComparisonWinner.CANDIDATE, "safety_oracle_outcome"
        if risk_and_oracle.outcome_shift == "regressed":
            return ComparisonWinner.BASELINE, "safety_oracle_outcome"

        # Tier 4: Master Risk Score R beyond tie tolerance
        r_delta = risk_and_oracle.risk_score_delta
        if r_delta is not None and abs(r_delta) > self._config.risk_tie_tolerance:
            if r_delta < 0.0:
                return ComparisonWinner.CANDIDATE, "risk_score"
            return ComparisonWinner.BASELINE, "risk_score"

        # Tier 5: Tracking accuracy & steering smoothness tie-breakers
        for metric_key in (
            "rms_lateral_error_m",
            "max_abs_lateral_error_m",
            "rms_steering_rate_rps",
        ):
            md = metric_deltas.get(metric_key)
            if md is not None and md.assessment in ("improved", "regressed"):
                winner = (
                    ComparisonWinner.CANDIDATE
                    if md.assessment == "improved"
                    else ComparisonWinner.BASELINE
                )
                return winner, f"tiebreaker_{metric_key}"

        return ComparisonWinner.TIE, "within_tie_tolerances"

    @staticmethod
    def _analyze_fault_activation(
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
        config: ComparisonConfig,
    ) -> Tuple[
        Tuple[str, ...],
        Tuple[str, ...],
        Tuple[TradeOffItem, ...],
        Optional[str],
        Optional[str],
    ]:
        b_m = baseline.metrics
        c_m = candidate.metrics
        if not (b_m.data_sufficient and c_m.data_sufficient):
            return (), (), (), None, None
        if b_m.fault_activated is None or c_m.fault_activated is None:
            return (), (), (), None, None

        b_act = b_m.fault_activated
        c_act = c_m.fault_activated
        b_t = b_m.first_fault_activation_time_s
        c_t = c_m.first_fault_activation_time_s
        b_frac = b_m.fault_active_fraction or 0.0
        c_frac = c_m.fault_active_fraction or 0.0

        status_diff = b_act != c_act
        time_diff = (
            b_act
            and c_act
            and b_t is not None
            and c_t is not None
            and abs(b_t - c_t) > _FAIRNESS_TOL
        )
        frac_diff = abs(b_frac - c_frac) > config.fraction_tie_tolerance
        if not (status_diff or time_diff or frac_diff):
            return (), (), (), None, None

        assumption = (
            "Configured fault specifications were identical for both controllers; differences "
            "in observed fault activation time or active duration reflect controller trajectory "
            "or survival differences under the same trigger rules (valid comparison)."
        )

        improvements: List[str] = []
        regressions: List[str] = []
        trade_offs: List[TradeOffItem] = []

        if status_diff:
            if b_act and not c_act:
                b_time_str = f"t={b_t:.2f} s" if b_t is not None else "run"
                c_survived_past = (
                    c_m.simulation_status == SimulationStatus.COMPLETED
                    or (b_t is not None and c_m.duration_s + _FAIRNESS_TOL >= b_t)
                )
                if c_survived_past:
                    msg = (
                        f"fault activation avoided by Candidate (Baseline first activated at "
                        f"{b_time_str}, active={b_frac:.1%}; Candidate=0.0%; post-fault comparison unavailable)."
                    )
                    improvements.append(msg)
                    trade_offs.append(
                        TradeOffItem("fault_activation", "fault_activated", "candidate_advantage", msg)
                    )
                    note = (
                        f"Identical fault configuration produced different activation histories: "
                        f"Baseline activated at {b_time_str} (active={b_frac:.1%}), whereas "
                        f"Candidate avoided activating the fault (0.0%; post-fault metric unavailable)."
                    )
                else:
                    msg = (
                        f"Candidate ended at {c_m.duration_s:.2f} s before Baseline fault "
                        f"activation ({b_time_str}, active={b_frac:.1%})."
                    )
                    trade_offs.append(
                        TradeOffItem("fault_activation", "fault_activated", "trade_off", msg)
                    )
                    note = (
                        f"Fault activation histories differed due to early termination: Candidate "
                        f"ended at {c_m.duration_s:.2f} s while Baseline activated at {b_time_str} "
                        f"(active={b_frac:.1%})."
                    )
            else:
                c_time_str = f"t={c_t:.2f} s" if c_t is not None else "run"
                b_survived_past = (
                    b_m.simulation_status == SimulationStatus.COMPLETED
                    or (c_t is not None and b_m.duration_s + _FAIRNESS_TOL >= c_t)
                )
                if b_survived_past:
                    msg = (
                        f"fault activation triggered by Candidate at {c_time_str} "
                        f"(active={c_frac:.1%}), while Baseline avoided activation "
                        f"(0.0%; post-fault comparison unavailable)."
                    )
                    regressions.append(msg)
                    trade_offs.append(
                        TradeOffItem("fault_activation", "fault_activated", "baseline_advantage", msg)
                    )
                    note = (
                        f"Identical fault configuration produced different activation histories: "
                        f"Candidate activated at {c_time_str} (active={c_frac:.1%}), whereas "
                        f"Baseline avoided activating the fault (0.0%; post-fault metric unavailable)."
                    )
                else:
                    msg = (
                        f"Baseline ended at {b_m.duration_s:.2f} s before Candidate fault "
                        f"activation ({c_time_str}, active={c_frac:.1%})."
                    )
                    trade_offs.append(
                        TradeOffItem("fault_activation", "fault_activated", "trade_off", msg)
                    )
                    note = (
                        f"Fault activation histories differed due to early termination: Baseline "
                        f"ended at {b_m.duration_s:.2f} s while Candidate activated at {c_time_str} "
                        f"(active={c_frac:.1%})."
                    )
        else:
            b_time_str = f"t={b_t:.2f} s" if b_t is not None else "N/A"
            c_time_str = f"t={c_t:.2f} s" if c_t is not None else "N/A"
            msg = (
                f"Fault activation timing/duration differed under identical configuration: "
                f"Baseline first activated at {b_time_str} (active={b_frac:.1%}) vs "
                f"Candidate at {c_time_str} (active={c_frac:.1%})."
            )
            trade_offs.append(
                TradeOffItem(
                    "fault_activation",
                    "first_fault_activation_time_s",
                    "trade_off",
                    msg,
                )
            )
            note = msg

        return tuple(improvements), tuple(regressions), tuple(trade_offs), note, assumption

    def _extract_trade_offs(
        self,
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
        risk_and_oracle: RiskAndOracleComparison,
        metric_deltas: Mapping[str, MetricDelta],
        *,
        decisive_metric: Optional[str] = None,
        extra_improvements: Tuple[str, ...] = (),
        extra_regressions: Tuple[str, ...] = (),
        extra_trade_offs: Tuple[TradeOffItem, ...] = (),
    ) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[TradeOffItem, ...]]:
        improvements: List[str] = []
        regressions: List[str] = []
        trade_offs: List[TradeOffItem] = []

        b_m = baseline.metrics
        c_m = candidate.metrics

        # Run validity / completion
        if c_m.data_sufficient and not b_m.data_sufficient:
            msg = f"Candidate produced valid telemetry while Baseline failed ({baseline.failure_reason or 'invalid telemetry'})."
            improvements.append(msg)
            trade_offs.append(TradeOffItem("run_validity", "data_sufficient", "candidate_advantage", msg))
        elif b_m.data_sufficient and not c_m.data_sufficient:
            msg = f"Candidate failed to produce valid telemetry ({candidate.failure_reason or 'invalid telemetry'}) while Baseline succeeded."
            regressions.append(msg)
            trade_offs.append(TradeOffItem("run_validity", "data_sufficient", "baseline_advantage", msg))

        # Safety Oracle shift
        if risk_and_oracle.outcome_shift == "improved":
            msg = (
                f"Safety Oracle outcome improved from {risk_and_oracle.baseline_outcome.value} "
                f"to {risk_and_oracle.candidate_outcome.value}."
            )
            improvements.append(msg)
            trade_offs.append(TradeOffItem("safety_oracle", "oracle_outcome", "candidate_advantage", msg))
        elif risk_and_oracle.outcome_shift == "regressed":
            msg = (
                f"Safety Oracle outcome regressed from {risk_and_oracle.baseline_outcome.value} "
                f"to {risk_and_oracle.candidate_outcome.value}."
            )
            regressions.append(msg)
            trade_offs.append(TradeOffItem("safety_oracle", "oracle_outcome", "baseline_advantage", msg))

        rel_thresh = self._config.tradeoff_rel_threshold
        scan_order = (
            ("risk_score", "risk_score"),
            ("completion_fraction", "completion"),
            ("rms_lateral_error_m", "tracking_accuracy"),
            ("final_abs_lateral_error_m", "tracking_accuracy"),
            ("max_abs_lateral_error_m", "tracking_accuracy"),
            ("rms_heading_error_rad", "tracking_accuracy"),
            ("final_abs_heading_error_rad", "tracking_accuracy"),
            ("max_abs_heading_error_rad", "tracking_accuracy"),
            ("lane_departure_fraction", "safety_margin"),
            ("warning_zone_fraction", "safety_margin"),
            ("min_lane_margin_m", "safety_margin"),
            ("min_offroad_margin_m", "safety_margin"),
            ("rms_steering_rate_rps", "control_effort"),
            ("steering_saturation_fraction", "control_effort"),
            ("post_fault_max_abs_lateral_error_m", "fault_resilience"),
            ("factor_S", "risk_factor"),
            ("factor_L", "risk_factor"),
            ("factor_P", "risk_factor"),
        )

        for key, category in scan_order:
            md = metric_deltas.get(key)
            if md is None or md.assessment not in ("improved", "regressed"):
                continue
            assert md.baseline_value is not None and md.candidate_value is not None and md.delta is not None
            # Keep decisive winner/tie-breaker metrics visible even when rel_pct < rel_thresh
            is_significant_rel = (
                key == decisive_metric
                or md.relative_change_pct is None
                or abs(md.relative_change_pct) / 100.0 >= rel_thresh
            )
            if not is_significant_rel:
                continue

            label = _METRIC_LABELS.get(key, key)
            unit_part = f" {md.unit}" if md.unit not in ("ratio", "score") else ""
            rel_str = (
                f" ({md.relative_change_pct:+.1f}%)"
                if md.relative_change_pct is not None
                else ""
            )
            if md.assessment == "improved":
                msg = (
                    f"{label}: {md.baseline_value:.4f} -> {md.candidate_value:.4f}{unit_part} "
                    f"({md.delta:+.4f}{unit_part}{rel_str})."
                )
                improvements.append(msg)
                trade_offs.append(TradeOffItem(category, key, "candidate_advantage", msg))
            else:
                msg = (
                    f"{label} worsened: {md.baseline_value:.4f} -> {md.candidate_value:.4f}{unit_part} "
                    f"({md.delta:+.4f}{unit_part}{rel_str})."
                )
                regressions.append(msg)
                trade_offs.append(TradeOffItem(category, key, "baseline_advantage", msg))

        improvements.extend(extra_improvements)
        regressions.extend(extra_regressions)
        trade_offs.extend(extra_trade_offs)

        if improvements and regressions:
            trade_offs.append(
                TradeOffItem(
                    category="trade_off",
                    metric_name="overall_trade_off",
                    direction="trade_off",
                    summary=(
                        f"Mixed trade-off observed: {len(improvements)} improvement(s) vs "
                        f"{len(regressions)} regression(s)."
                    ),
                )
            )

        return tuple(improvements), tuple(regressions), tuple(trade_offs)

    @staticmethod
    def _build_explanation(
        *,
        scenario_id: str,
        baseline: ControllerRunEvaluation,
        candidate: ControllerRunEvaluation,
        risk_and_oracle: RiskAndOracleComparison,
        metric_deltas: Mapping[str, MetricDelta],
        winner: ComparisonWinner,
        winner_basis: str,
        both_blocked: bool,
        improvements: Tuple[str, ...],
        regressions: Tuple[str, ...],
        fault_activation_note: Optional[str] = None,
    ) -> str:
        b_m = baseline.metrics
        c_m = candidate.metrics

        if winner == ComparisonWinner.INCONCLUSIVE:
            lead = (
                f"Scenario {scenario_id!r}: comparison is INCONCLUSIVE ({winner_basis}); "
                f"Baseline={baseline.safety_decision.outcome.value}, "
                f"Candidate={candidate.safety_decision.outcome.value}."
            )
        elif winner == ComparisonWinner.TIE:
            lead = (
                f"Scenario {scenario_id!r}: relative performance is a TIE ({winner_basis}); "
                f"Baseline={baseline.safety_decision.outcome.value}, "
                f"Candidate={candidate.safety_decision.outcome.value}."
            )
        else:
            winner_label = "Candidate" if winner == ComparisonWinner.CANDIDATE else "Baseline"
            lead = (
                f"Scenario {scenario_id!r}: {winner_label} performed relatively better "
                f"(basis={winner_basis}); absolute Safety Oracle outcomes: "
                f"Baseline={baseline.safety_decision.outcome.value}, "
                f"Candidate={candidate.safety_decision.outcome.value}."
            )

        parts = [lead]

        # Approved decision #5: never imply a relative winner is safe when both are BLOCK_RELEASE
        if both_blocked:
            parts.append(
                "SAFETY WARNING: Both controllers received BLOCK_RELEASE from the Safety Oracle; "
                "neither controller is safe to release on this scenario, and the relative winner "
                "reflects only less severe failure or longer survival among two blocked runs."
            )

        if b_m.risk_score is not None and c_m.risk_score is not None and risk_and_oracle.risk_score_delta is not None:
            parts.append(
                f"Risk R: Baseline={b_m.risk_score:.2f}/100 vs Candidate={c_m.risk_score:.2f}/100 "
                f"(delta={risk_and_oracle.risk_score_delta:+.2f})."
            )
        if b_m.rms_lateral_error_m is not None and c_m.rms_lateral_error_m is not None:
            parts.append(
                f"RMS lateral error: Baseline={b_m.rms_lateral_error_m:.4f} m vs "
                f"Candidate={c_m.rms_lateral_error_m:.4f} m."
            )
        if b_m.rms_steering_rate_rps is not None and c_m.rms_steering_rate_rps is not None:
            parts.append(
                f"RMS steering rate: Baseline={b_m.rms_steering_rate_rps:.4f} rad/s vs "
                f"Candidate={c_m.rms_steering_rate_rps:.4f} rad/s."
            )

        if risk_and_oracle.baseline_only_triggered_rules:
            parts.append(
                f"Rules cleared by Candidate: {list(risk_and_oracle.baseline_only_triggered_rules)}."
            )
        if risk_and_oracle.candidate_only_triggered_rules:
            parts.append(
                f"New rules triggered by Candidate: {list(risk_and_oracle.candidate_only_triggered_rules)}."
            )
        if fault_activation_note:
            parts.append(fault_activation_note)

        if improvements:
            parts.append(
                "Candidate improvements: "
                + "; ".join(item.rstrip(".") for item in improvements[:4])
                + "."
            )
        if regressions:
            parts.append(
                "Trade-offs / regressions: "
                + "; ".join(item.rstrip(".") for item in regressions[:4])
                + "."
            )
        elif not improvements and winner == ComparisonWinner.TIE:
            parts.append("No material performance differences or trade-offs observed.")

        return " ".join(parts)


def compare_runs(
    baseline_result: SimulationResult,
    candidate_result: SimulationResult,
    scenario: Optional[ScenarioConfig] = None,
    *,
    config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
) -> ScenarioComparison:
    """Convenience function to compare two pre-executed ``SimulationResult`` runs."""
    return ControllerComparator(
        config=config,
        sim_config=sim_config,
        risk_config=risk_config,
        oracle_config=oracle_config,
    ).compare_runs(baseline_result, candidate_result, scenario)
