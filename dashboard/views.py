"""Streamlit view renderers for TrustDrive Phase 11 (Scenario Lab & Suite Release Gate)."""

from typing import Callable, Dict, List, Optional

import pandas as pd
import streamlit as st

from comparison.models import ScenarioComparison
from dashboard import charts, guide, scene_3d, service
from dashboard.service import ScenarioExecutionBundle, SuiteEvaluationBundle
from dashboard.theme import PALETTE, outcome_badge_html
from release.models import GateRuleResult, RegressionFinding, ReleaseDecision
from scenarios.presets import PRESET_NAMES
from utils.config import DEFAULT_CONFIG, SimulationConfig
from validation.oracle_models import SafetyDecision

VIEW_SCENARIO_LAB = "Scenario Lab & 3D Replay"
VIEW_SUITE_RELEASE = "Suite Release Gate"
VIEW_OPTIONS = (VIEW_SCENARIO_LAB, VIEW_SUITE_RELEASE)


def _format_optional(val: Optional[float], fmt: str = ".2f", suffix: str = "") -> str:
    if val is None:
        return "N/A"
    return f"{val:{fmt}}{suffix}"


def _active_eval_for_mode(comparison: ScenarioComparison, controller_mode: str):
    return comparison.baseline if controller_mode == "baseline" else comparison.candidate


def _render_oracle_rules_table(decision: SafetyDecision) -> pd.DataFrame:
    rows = [
        {
            "Rule ID": r.rule_id,
            "Triggered": "YES" if r.triggered else "no",
            "Outcome": r.effective_outcome.value,
            "Actual": _format_optional(r.actual_value, ".4f"),
            "Threshold": _format_optional(r.threshold, ".4f"),
            "Rationale": r.rationale,
        }
        for r in decision.rule_evaluations
    ]
    return pd.DataFrame(rows)


def _render_metric_deltas_table(comparison: ScenarioComparison) -> pd.DataFrame:
    rows = []
    for key, delta in comparison.metric_deltas.items():
        rows.append(
            {
                "Metric": delta.metric_name,
                "Unit": delta.unit or "-",
                "Baseline": _format_optional(delta.baseline_value, ".4f"),
                "Candidate": _format_optional(delta.candidate_value, ".4f"),
                "Delta (Cand - Base)": _format_optional(delta.delta, "+.4f"),
                "Assessment": delta.assessment,
            }
        )
    return pd.DataFrame(rows)


def _render_dynamic_explanation(
    bundle: ScenarioExecutionBundle,
    controller_mode: str,
    suite_bundle: Optional[SuiteEvaluationBundle] = None,
) -> None:
    exp = guide.build_simulation_explanation(
        bundle,
        controller_mode=controller_mode,
        suite_bundle=suite_bundle,
    )
    comp = bundle.comparison
    focus_eval = _active_eval_for_mode(comp, controller_mode)
    focus_label = "Baseline LKA" if controller_mode == "baseline" else "Candidate LKA"
    m = focus_eval.metrics

    st.markdown("#### Simulation Explanation")

    # 1. Scenario & Fault Overview
    st.markdown("##### 1. Scenario & Fault Overview")
    st.markdown(exp.scenario_summary)
    st.markdown(exp.fault_summary)

    st.divider()

    # 2. Design Expectation
    st.markdown("##### 2. Design Expectation")
    st.markdown(exp.expected_behavior)

    st.divider()

    # 3. Observed Simulation Results
    st.markdown(f"##### 3. Observed Simulation Results ({focus_label})")
    row1_c1, row1_c2, row1_c3 = st.columns(3)
    with row1_c1:
        st.metric(
            label="Duration & Completion",
            value=f"{m.duration_s:.2f} s",
            delta=f"{m.completion_fraction:.0%} · {m.simulation_status.value}",
            delta_color="off",
        )
    with row1_c2:
        st.metric(
            label="Peak |Lateral Error|",
            value=_format_optional(m.max_abs_lateral_error_m, ".3f", " m"),
            delta=f"Lane half-width: {bundle.scenario.lane_width / 2.0:.2f} m",
            delta_color="off",
        )
    with row1_c3:
        st.metric(
            label="RMS Lateral Error",
            value=_format_optional(m.rms_lateral_error_m, ".3f", " m"),
            delta=f"Peak |heading|: {_format_optional(m.max_abs_heading_error_rad, '.3f', ' rad')}",
            delta_color="off",
        )

    row2_c1, row2_c2, row2_c3 = st.columns(3)
    with row2_c1:
        st.metric(
            label="Minimum Lane Margin",
            value=_format_optional(m.min_lane_margin_m, ".3f", " m"),
            delta=f"Off-road margin: {_format_optional(m.min_offroad_margin_m, '.3f', ' m')}",
            delta_color="off",
        )
    with row2_c2:
        if m.fault_columns_present:
            fault_val = "Activated" if m.fault_activated else "Not Activated"
            fault_delta = (
                f"First active at t={m.first_fault_activation_time_s:.2f} s"
                if m.first_fault_activation_time_s is not None
                else f"Active fraction: {_format_optional(m.fault_active_fraction, '.1%')}"
            )
        else:
            fault_val = "Clean Run"
            fault_delta = "No fault injector attached"
        st.metric(
            label="Fault Activation Status",
            value=fault_val,
            delta=fault_delta,
            delta_color="off",
        )
    with row2_c3:
        if m.fault_columns_present:
            inv_val = _format_optional(m.sensor_invalid_fraction, ".1%")
            inv_delta = f"Active fault fraction: {_format_optional(m.fault_active_fraction, '.1%')}"
        else:
            inv_val = "0.0%"
            inv_delta = "sensor_valid=True throughout"
        st.metric(
            label="Invalid Sensor Fraction",
            value=inv_val,
            delta=inv_delta,
            delta_color="off",
        )

    st.divider()

    # 4. Baseline vs Candidate Comparison
    st.markdown("##### 4. Baseline vs Candidate Comparison")
    st.markdown(exp.comparison_summary)
    if comp.improvements:
        st.markdown("Key Candidate advantages: " + "; ".join(comp.improvements[:2]))
    if comp.regressions:
        st.markdown("Key Candidate regressions: " + "; ".join(comp.regressions[:2]))

    st.divider()

    # 5. Safety Oracle Decision
    st.markdown("##### 5. Safety Oracle Decision")
    st.markdown(
        outcome_badge_html(focus_eval.safety_decision.outcome),
        unsafe_allow_html=True,
    )
    st.markdown(exp.oracle_summary)

    st.divider()

    # 6. Suite Release Gate Decision
    st.markdown("##### 6. Suite Release Gate Decision")
    if suite_bundle is not None and suite_bundle.fault_profile_id == bundle.fault_profile_id:
        st.markdown(
            outcome_badge_html(
                suite_bundle.release_decision.outcome,
                f"RELEASE GATE: {suite_bundle.release_decision.outcome.value}",
            ),
            unsafe_allow_html=True,
        )
    st.markdown(exp.release_summary)

    # 7. Mathematical Model (collapsed by default)
    with st.expander("7. Mathematical Model (Verified Equations)", expanded=False):
        st.markdown("**Road Curvature & Turning Radius** (`simulator/road.py`)")
        st.latex(r"\kappa = \text{signed road curvature } [\mathrm{m}^{-1}]")
        st.caption(
            "Positive curvature turns left (+y), negative curvature turns right (-y), "
            "and kappa = 0 denotes a straight road."
        )
        st.latex(r"R = \frac{1}{|\kappa|} \quad [\mathrm{m}]")
        st.caption(
            "Constant-curvature circle radius in metres (infinite for straight roads)."
        )

        st.markdown("**LKA Steering Law** (`controller/baseline_lka.py`, `controller/candidate_lka.py`)")
        st.latex(
            r"\delta = \operatorname{clip}\!\left(\delta_{\mathrm{ff}} + \delta_{\mathrm{fb}},\; -\delta_{\max},\; \delta_{\max}\right) \quad [\mathrm{rad}]"
        )
        st.caption(
            "Final front-wheel steering command clamped symmetrically to +/-max_steering_angle_rad; "
            "falls back to 0.0 rad when sensor_valid is False."
        )
        st.latex(r"\delta_{\mathrm{ff}} = \arctan(L \cdot \kappa) \quad [\mathrm{rad}]")
        st.caption(
            "Candidate kinematic curvature feedforward matching vehicle yaw rate to road curvature "
            "(omitted in Baseline LKA, where delta_ff = 0)."
        )
        st.latex(
            r"\delta_{\mathrm{fb}} = -\left(k_{\mathrm{lat}} \, e_{\mathrm{lat}} + k_{\mathrm{heading}} \, e_{\mathrm{heading}}\right) \quad [\mathrm{rad}]"
        )
        st.caption(
            "Proportional feedback correcting lateral offset e_lat (m) and wrapped heading error e_heading (rad)."
        )

        st.markdown("**Risk Engine Master Formula** (`analysis/risk_config.py`)")
        st.latex(
            r"R_{\mathrm{risk}} = 100\,(0.40\,S + 0.25\,L + 0.15\,E + 0.20\,P)"
        )
        st.caption(
            "Weighted combination of normalized [0, 1] Severity (S), Likelihood (L), "
            "Exposure (E), and Propagation (P) scores."
        )


def _render_scenario_and_fault_guide(
    active_scenario_id: str,
    active_fault_id: str,
) -> None:
    st.markdown("#### Scenario & Fault Guide")
    sc_entry = guide.get_scenario_guide(active_scenario_id)
    fp_entry = guide.get_fault_guide(active_fault_id)

    g_left, g_right = st.columns(2)
    with g_left:
        st.markdown(f"**Active Scenario: {sc_entry.scenario_id} — {sc_entry.name}**")
        st.markdown(
            f"- **Geometry & Lane:** {sc_entry.road_geometry} · width `{sc_entry.lane_width_m:.1f} m` "
            f"· `{sc_entry.initial_state_summary}`\n"
            f"- **Speed:** `{sc_entry.speed_mps:.2f} m/s` ({sc_entry.speed_category})\n"
            f"- **Tests:** {sc_entry.tests_behavior}\n"
            f"- **Successful controller:** {sc_entry.expected_success}"
        )
    with g_right:
        st.markdown(f"**Active Fault Profile: {fp_entry.label}**")
        st.markdown(
            f"- **Mechanism:** {fp_entry.mechanism}\n"
            f"- **Affected signal:** {fp_entry.affected_signal}\n"
            f"- **Expected symptoms:** {fp_entry.expected_symptoms}\n"
            f"- **Telemetry identifiers:** `{fp_entry.telemetry_indicators}`"
        )

    st.markdown("**All Preset Scenarios (S1–S6)**")
    sc_rows = [
        {
            "ID": e.scenario_id,
            "Name": e.name,
            "Road Geometry": e.road_geometry,
            "Speed": f"{e.speed_mps:.2f} m/s ({e.speed_category})",
            "Lane Width": f"{e.lane_width_m:.1f} m",
            "Engineering Behavior Tested": e.tests_behavior,
            "Expected Success Criteria": e.expected_success,
        }
        for e in guide.get_scenario_guides()
    ]
    st.dataframe(pd.DataFrame(sc_rows), width="stretch", hide_index=True)

    st.markdown("**Fault Injection Profiles**")
    fp_rows = [
        {
            "Profile": e.label,
            "What It Changes": e.mechanism,
            "Affected Signal / Behavior": e.affected_signal,
            "Symptoms to Observe": e.expected_symptoms,
            "Telemetry Fields": e.telemetry_indicators,
        }
        for e in guide.get_fault_guides()
    ]
    st.dataframe(pd.DataFrame(fp_rows), width="stretch", hide_index=True)


def render_scenario_lab(
    bundle: ScenarioExecutionBundle,
    controller_mode: str,
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    suite_bundle: Optional[SuiteEvaluationBundle] = None,
) -> None:
    """Render View A: Scenario Lab & 3D Replay."""
    if not isinstance(bundle, ScenarioExecutionBundle):
        raise TypeError(
            f"bundle must be a ScenarioExecutionBundle, got {type(bundle).__name__}"
        )
    mode = service.validate_controller_display_mode(controller_mode)

    sc = bundle.scenario
    comp = bundle.comparison
    focus_eval = _active_eval_for_mode(comp, mode)
    focus_label = "Baseline LKA" if mode == "baseline" else "Candidate LKA"
    fault_label = service.FAULT_PROFILE_LABELS.get(bundle.fault_profile_id, bundle.fault_profile_id)
    sc_name = PRESET_NAMES.get(sc.scenario_id, sc.scenario_id)

    st.markdown(
        f"### {sc.scenario_id} — {sc_name} "
        f"<span style='color:{PALETTE.text_secondary};font-size:0.85rem;font-weight:400;'>"
        f"({sc.road_type} · {sc.speed:.2f} m/s · k={sc.curvature:+.4f} 1/m · Fault: {fault_label})"
        f"</span>",
        unsafe_allow_html=True,
    )

    if bundle.has_simulation_error:
        err_parts = []
        if bundle.baseline_error:
            err_parts.append(f"Baseline: {bundle.baseline_error}")
        if bundle.candidate_error:
            err_parts.append(f"Candidate: {bundle.candidate_error}")
        st.error("Simulation error detected (" + "; ".join(err_parts) + "). Fail-closed Safety Oracle applied.")

    # 1. Compact KPI strip
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric(
            label="Scenario",
            value=f"{sc.scenario_id} ({sc.road_type})",
            delta=f"{sc.speed:.1f} m/s · w={sc.lane_width:.1f} m",
            delta_color="off",
        )
    with c2:
        cand_r = comp.risk_and_oracle.candidate_risk_score
        r_delta = comp.risk_and_oracle.risk_score_delta
        shown_r = focus_eval.metrics.risk_score
        r_label = f"{focus_label} Risk R" if mode == "baseline" else "Candidate Risk R"
        st.metric(
            label=r_label,
            value=_format_optional(shown_r, ".2f"),
            delta=(
                f"{r_delta:+.2f} vs Baseline"
                if (mode != "baseline" and r_delta is not None)
                else f"Status: {focus_eval.metrics.simulation_status.value}"
            ),
            delta_color="inverse" if (mode != "baseline" and r_delta is not None) else "off",
        )
    with c3:
        st.markdown("**Safety Oracle Verdict**")
        st.markdown(
            outcome_badge_html(focus_eval.safety_decision.outcome),
            unsafe_allow_html=True,
        )
        st.caption(focus_eval.safety_decision.primary_reason)
    with c4:
        winner_txt = comp.winner.value.upper()
        if comp.both_blocked:
            status_sub = "Both controllers BLOCK_RELEASE"
        else:
            status_sub = f"Basis: {comp.winner_basis}"
        st.metric(
            label="Comparison Winner",
            value=winner_txt,
            delta=status_sub,
            delta_color="off",
        )

    # 2. 3D Simulation Centerpiece
    st.markdown("#### 3D Telemetry Replay")
    st.caption(
        "Driven directly by recorded SimulationResult telemetry and Road geometry "
        "(rear-axle reference, +x forward, +y left). Fault markers represent sensor/telemetry conditions."
    )
    scene_3d.render_3d_viewport(
        bundle,
        initial_mode=mode,
        sim_config=sim_config,
        height=580,
    )

    # 3. Dynamic Simulation Explanation (Expected vs Observed)
    _render_dynamic_explanation(bundle, mode, suite_bundle=suite_bundle)

    # 4. Full-Width Analytical Charts (for maximum readability)
    st.markdown("#### Analytical Telemetry & Risk Charts")
    lat_chart = charts.build_lateral_error_chart(bundle, mode, sim_config=sim_config, height=360)
    st.altair_chart(lat_chart, width="stretch", theme=None)

    sh_chart = charts.build_steering_heading_chart(bundle, mode, sim_config=sim_config, panel_height=220)
    st.altair_chart(sh_chart, width="stretch", theme=None)

    risk_chart = charts.build_risk_breakdown_chart(bundle, mode, height_top=150, height_bottom=250)
    st.altair_chart(risk_chart, width="stretch", theme=None)

    # 5. Risk & Safety Explainability Summary
    st.markdown("#### Risk & Safety Explainability")
    exp_cols = st.columns(2)
    with exp_cols[0]:
        st.markdown("**Dominant Risk Factor & Weighted Contributions**")
        summaries = charts.build_risk_explainability_summary(bundle, mode)
        for item in summaries:
            if not item["available"]:
                st.warning(f"{item['controller']}: Risk unavailable ({item['failure_reason']})")
                continue
            st.markdown(
                f"- **{item['controller']}** — `R = {item['risk_score']:.2f}` "
                f"· Dominant: **{item['dominant_factor']} ({item['dominant_factor_name']})** "
                f"contributing **`{item['dominant_contribution']:.2f}` pts**"
            )
            st.caption(item["dominant_rationale"])
            contrib_line = " | ".join(
                f"{f['factor']} (w={f['weight']:.2f}): {f['weighted_contribution']:.2f}"
                for f in item["factors"]
            )
            st.caption(f"Breakdown (sums to R): {contrib_line}")

    with exp_cols[1]:
        st.markdown("**Safety Oracle & Controller Comparison**")
        st.markdown(
            f"Oracle ({focus_label}): "
            + outcome_badge_html(focus_eval.safety_decision.outcome),
            unsafe_allow_html=True,
        )
        st.caption(focus_eval.safety_decision.explanation)
        st.markdown("**Baseline vs Candidate Findings**")
        st.caption(comp.explanation)
        if comp.improvements:
            st.markdown("Improvements: " + "; ".join(comp.improvements[:3]))
        if comp.regressions:
            st.markdown("Regressions: " + "; ".join(comp.regressions[:3]))

    # 6. Scenario & Fault Reference Guide
    _render_scenario_and_fault_guide(sc.scenario_id, bundle.fault_profile_id)

    # 5. Expandable Technical Details
    with st.expander("Detailed Safety Oracle Rule Evaluations"):
        st.markdown(f"**{focus_label} Rules**")
        st.dataframe(
            _render_oracle_rules_table(focus_eval.safety_decision),
            width="stretch",
            hide_index=True,
        )
        if mode == "compare":
            st.markdown("**Baseline LKA Rules**")
            st.dataframe(
                _render_oracle_rules_table(comp.baseline.safety_decision),
                width="stretch",
                hide_index=True,
            )

    with st.expander("Detailed Comparison Metrics & Trade-offs"):
        st.dataframe(
            _render_metric_deltas_table(comp),
            width="stretch",
            hide_index=True,
        )
        if comp.trade_offs:
            st.markdown("**Trade-offs**")
            for item in comp.trade_offs:
                st.markdown(f"- `{item.metric_name}` ({item.direction}): {item.summary}")

    with st.expander("Fault Activation & Telemetry Coverage Info"):
        if bundle.fault_config is None:
            st.info("No fault injection configured for this run (clean 9-column telemetry).")
        else:
            st.markdown(f"**Fault profile:** `{bundle.fault_profile_id}`")
            for spec in bundle.fault_config.faults:
                st.json(spec.to_dict())
            st.markdown(
                f"- **Candidate** fault activated: `{comp.candidate.metrics.fault_activated}` · "
                f"first activation: `{_format_optional(comp.candidate.metrics.first_fault_activation_time_s, '.2f', ' s')}` · "
                f"active fraction: `{_format_optional(comp.candidate.metrics.fault_active_fraction, '.1%')}` · "
                f"sensor invalid fraction: `{_format_optional(comp.candidate.metrics.sensor_invalid_fraction, '.1%')}`"
            )
            st.markdown(
                f"- **Baseline** fault activated: `{comp.baseline.metrics.fault_activated}` · "
                f"first activation: `{_format_optional(comp.baseline.metrics.first_fault_activation_time_s, '.2f', ' s')}` · "
                f"active fraction: `{_format_optional(comp.baseline.metrics.fault_active_fraction, '.1%')}` · "
                f"sensor invalid fraction: `{_format_optional(comp.baseline.metrics.sensor_invalid_fraction, '.1%')}`"
            )


def _collect_regression_findings(decision: ReleaseDecision) -> List[RegressionFinding]:
    findings: List[RegressionFinding] = []
    for rep in decision.scenario_reports:
        for finding in rep.regression_findings:
            if finding.status == "regression" or finding.gate_outcome.value != "PASS":
                findings.append(finding)
    return findings


def render_suite_release_gate(
    suite: SuiteEvaluationBundle,
    *,
    on_inspect_scenario: Optional[Callable[[str], None]] = None,
) -> None:
    """Render View B: Suite Release Gate across S1-S6 using Phase 10 ReleaseDecision."""
    if not isinstance(suite, SuiteEvaluationBundle):
        raise TypeError(
            f"suite must be a SuiteEvaluationBundle, got {type(suite).__name__}"
        )

    decision = suite.release_decision
    cov = decision.coverage
    batch = suite.batch_summary
    fault_label = service.FAULT_PROFILE_LABELS.get(suite.fault_profile_id, suite.fault_profile_id)

    st.markdown(
        f"### Suite Release Gate (S1–S6) "
        f"<span style='color:{PALETTE.text_secondary};font-size:0.85rem;font-weight:400;'>"
        f"· Fault Profile: {fault_label}"
        f"</span>",
        unsafe_allow_html=True,
    )
    st.caption(
        "Evaluated directly by Phase 9 ControllerComparator and Phase 10 ReleaseGateEvaluator "
        "(illustrative prototype thresholds; simplified 2D SIL proof of concept)."
    )

    # Top verdict & reason
    st.markdown(
        outcome_badge_html(decision.outcome, f"RELEASE GATE: {decision.outcome.value}"),
        unsafe_allow_html=True,
    )
    st.markdown(f"**Primary Reason:** {decision.primary_reason}")

    # KPI summary strip
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.metric(
            label="Scenarios Evaluated",
            value=f"{cov.valid_comparison_count} / {cov.expected_scenario_count}",
            delta=f"Coverage: {cov.coverage_ratio:.0%}",
            delta_color="off",
        )
    with k2:
        counts = dict(decision.outcome_counts)
        st.metric(
            label="Gate Outcomes (S1–S6)",
            value=f"PASS {counts.get('PASS', 0)} · REV {counts.get('REVIEW_REQUIRED', 0)} · BLK {counts.get('BLOCK_RELEASE', 0)}",
            delta=f"Candidate PASS Oracle: {batch.candidate_outcome_counts.get('PASS', 0)}/{batch.total_scenarios}",
            delta_color="off",
        )
    with k3:
        flagged = len(decision.blocking_scenario_ids) + len(decision.review_scenario_ids)
        st.metric(
            label="Flagged Scenarios",
            value=str(flagged),
            delta=(
                f"Block: {', '.join(decision.blocking_scenario_ids) or 'None'} | "
                f"Review: {', '.join(decision.review_scenario_ids) or 'None'}"
            ),
            delta_color="off",
        )
    with k4:
        st.metric(
            label="Mean Risk Delta",
            value=_format_optional(batch.mean_risk_delta, "+.2f", " pts"),
            delta=f"Cand wins: {batch.candidate_wins}/{batch.total_scenarios}",
            delta_color="inverse" if (batch.mean_risk_delta is not None) else "off",
        )

    # Important failures & regression summaries upfront
    if decision.blocking_scenario_ids or decision.review_scenario_ids:
        st.markdown("#### Flagged Scenarios & Gate Drivers")
        if decision.blocking_scenario_ids:
            st.error(
                f"**Blocking scenarios:** {', '.join(decision.blocking_scenario_ids)}"
            )
        if decision.review_scenario_ids:
            st.warning(
                f"**Review required scenarios:** {', '.join(decision.review_scenario_ids)}"
            )
        st.caption(decision.explanation)
    else:
        st.success(decision.explanation)

    regressions = _collect_regression_findings(decision)
    if regressions:
        st.markdown("#### Candidate Regression Summary")
        reg_df = pd.DataFrame(
            [
                {
                    "Scenario": f.scenario_id,
                    "Domain": f.domain,
                    "Metric": f.metric_name,
                    "Baseline": _format_optional(f.baseline_value, ".4f"),
                    "Candidate": _format_optional(f.candidate_value, ".4f"),
                    "Delta": _format_optional(f.delta, "+.4f"),
                    "Gate": f.gate_outcome.value,
                    "Summary": f.summary,
                }
                for f in regressions
            ]
        )
        st.dataframe(reg_df, width="stretch", hide_index=True)

    # Per-scenario S1-S6 summary matrix
    st.markdown("#### Scenario Suite Summary (S1–S6)")
    suite_rows = []
    for rep in decision.scenario_reports:
        suite_rows.append(
            {
                "Scenario": rep.scenario_id,
                "Name": PRESET_NAMES.get(rep.scenario_id, rep.scenario_id),
                "Base Oracle": rep.baseline_oracle_outcome.value,
                "Base R": _format_optional(rep.baseline_risk_score, ".2f"),
                "Cand Oracle": rep.candidate_oracle_outcome.value,
                "Cand R": _format_optional(rep.candidate_risk_score, ".2f"),
                "Delta R": _format_optional(rep.risk_score_delta, "+.2f"),
                "Winner": rep.comparison_winner.value,
                "Release Gate": rep.scenario_outcome.value,
            }
        )
    st.dataframe(pd.DataFrame(suite_rows), width="stretch", hide_index=True)

    if on_inspect_scenario is not None:
        inspect_cols = st.columns([3, 1])
        with inspect_cols[0]:
            target_id = st.selectbox(
                "Inspect a scenario in 3D Scenario Lab",
                options=list(service.SUPPORTED_SCENARIO_IDS),
                format_func=lambda sid: f"{sid} — {PRESET_NAMES.get(sid, sid)}",
                key="release_inspect_target",
            )
        with inspect_cols[1]:
            st.markdown("<div style='height:1.75rem;'></div>", unsafe_allow_html=True)
            if st.button("Open in 3D Lab", key="btn_open_3d_lab", width="stretch"):
                on_inspect_scenario(target_id)
                st.rerun()

    # Expandable detailed rule evaluations
    with st.expander("Detailed Release Gate Rule Evaluations"):
        st.markdown("**Batch Coverage Rules**")
        batch_rule_rows = [
            {
                "Rule ID": r.rule_id,
                "Triggered": "YES" if r.triggered else "no",
                "Outcome": r.effective_outcome.value,
                "Actual": _format_optional(r.actual_value, ".3f"),
                "Threshold": _format_optional(r.threshold, ".3f"),
                "Rationale": r.rationale,
            }
            for r in decision.batch_rule_results
        ]
        st.dataframe(pd.DataFrame(batch_rule_rows), width="stretch", hide_index=True)

        st.markdown("**Scenario Gate Rules**")
        sc_rule_rows = []
        for rep in decision.scenario_reports:
            for r in rep.rule_results:
                sc_rule_rows.append(
                    {
                        "Scenario": rep.scenario_id,
                        "Category": r.category,
                        "Rule ID": r.rule_id,
                        "Triggered": "YES" if r.triggered else "no",
                        "Outcome": r.effective_outcome.value,
                        "Rationale": r.rationale,
                    }
                )
        st.dataframe(pd.DataFrame(sc_rule_rows), width="stretch", hide_index=True)

    with st.expander("Coverage & Suite Metadata"):
        st.json(cov.to_dict())
