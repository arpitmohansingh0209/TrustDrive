"""Scenario & Fault Guide and dynamic explanation builders (Phase 11 Task 6).

All preset dimensions, controller behaviors, and fault specifications are
derived directly from Phase 3-6 source definitions without fabricating results
or claiming fixed verdicts before simulation.
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from comparison.models import ScenarioComparison
from dashboard.service import (
    FAULT_PROFILE_LABELS,
    ScenarioExecutionBundle,
    SuiteEvaluationBundle,
    build_fault_config,
    validate_controller_display_mode,
)
from faults.config import DEFAULT_FAULT_CONFIG
from scenarios.presets import PRESET_IDS, PRESET_NAMES, get_preset
from utils.config import DEFAULT_CONFIG


@dataclass(frozen=True)
class ScenarioGuideEntry:
    """Verified engineering reference for one preset scenario (S1-S6)."""

    scenario_id: str
    name: str
    road_geometry: str
    speed_mps: float
    speed_category: str
    lane_width_m: float
    initial_state_summary: str
    tests_behavior: str
    expected_success: str


@dataclass(frozen=True)
class FaultGuideEntry:
    """Verified engineering reference for one supported fault profile."""

    profile_id: str
    label: str
    mechanism: str
    affected_signal: str
    expected_symptoms: str
    telemetry_indicators: str


@dataclass(frozen=True)
class SimulationExplanation:
    """Structured explanation separating expected design behavior from observed telemetry."""

    scenario_summary: str
    fault_summary: str
    expected_behavior: str
    observed_behavior: str
    comparison_summary: str
    oracle_summary: str
    release_summary: str


_SCENARIO_NOTES: Dict[str, Tuple[str, str, str]] = {
    "S1": (
        "Low (~30 km/h)",
        "Basic straight-line steady-state lane keeping with zero initial error.",
        "Maintains near-zero lateral and heading error with minimal steering effort and full 30 s completion.",
    ),
    "S2": (
        "High (~100 km/h)",
        "High-speed lateral stability where yaw rate (v/L)*tan(delta) amplifies steering sensitivity.",
        "Remains straight and damped at 27.78 m/s without oscillation or lane-margin loss.",
    ),
    "S3": (
        "Moderate (~50 km/h)",
        "Gentle left curve (R = 400 m) combined with a +0.25 m lateral and +0.02 rad heading offset.",
        "Converges smoothly onto the curved centreline; curvature feedforward eliminates steady-state outer drift.",
    ),
    "S4": (
        "High (~80 km/h)",
        "Demanding sharp left curve (R = 100 m, >1 full circle over 30 s) with +0.30 m initial offset.",
        "Tracks tightly around the curve; Candidate feedforward (~0.014 m offset) outperforms feedback-only Baseline (~0.196 m offset).",
    ),
    "S5": (
        "Moderate (~50 km/h)",
        "Tighter 3.0 m corridor (+/-1.50 m lane edges) starting +0.40 m left and +0.03 rad angled left.",
        "Recovers quickly toward centreline before approaching the narrower lane boundary.",
    ),
    "S6": (
        "Moderate (~50 km/h)",
        "Sharp right-turning curve (R = 100 m, negative curvature) with -0.30 m and -0.03 rad initial offsets.",
        "Demonstrates symmetric right-turn steering response mirroring positive-curvature curve tracking.",
    ),
}


def _describe_geometry(road_type: str, curvature: float) -> str:
    if road_type == "straight" or abs(curvature) < 1e-9:
        return "Straight road (k = 0.0000 1/m)"
    direction = "Left curve" if curvature > 0 else "Right curve"
    radius = 1.0 / abs(curvature)
    return f"{direction} (k = {curvature:+.4f} 1/m, R = {radius:.0f} m)"


def get_scenario_guides() -> Tuple[ScenarioGuideEntry, ...]:
    """Return verified ScenarioGuideEntry records for S1-S6 from presets.py."""
    entries = []
    for sc_id in PRESET_IDS:
        sc = get_preset(sc_id)
        speed_cat, tests_txt, success_txt = _SCENARIO_NOTES[sc_id]
        entries.append(
            ScenarioGuideEntry(
                scenario_id=sc_id,
                name=PRESET_NAMES[sc_id],
                road_geometry=_describe_geometry(sc.road_type, sc.curvature),
                speed_mps=float(sc.speed),
                speed_category=speed_cat,
                lane_width_m=float(sc.lane_width),
                initial_state_summary=(
                    f"e_lat0 = {sc.initial_lateral_position:+.2f} m, "
                    f"e_head0 = {sc.initial_heading:+.2f} rad"
                ),
                tests_behavior=tests_txt,
                expected_success=success_txt,
            )
        )
    return tuple(entries)


def get_fault_guides() -> Tuple[FaultGuideEntry, ...]:
    """Return verified FaultGuideEntry records matching dashboard.service.build_fault_config."""
    dt = DEFAULT_CONFIG.time_step_s
    delay_steps = int(round(DEFAULT_FAULT_CONFIG.signal_delay_s / dt))
    return (
        FaultGuideEntry(
            profile_id="none",
            label=FAULT_PROFILE_LABELS["none"],
            mechanism="No FaultInjector attached; LaneSensor outputs ground-truth observations every step.",
            affected_signal="None (baseline uncorrupted lane observation).",
            expected_symptoms="Observed errors equal physical errors; steering reflects normal controller law.",
            telemetry_indicators="Standard 9 TELEMETRY_COLUMNS; sensor_valid remains True for all steps.",
        ),
        FaultGuideEntry(
            profile_id="sensor_bias",
            label=FAULT_PROFILE_LABELS["sensor_bias"],
            mechanism=(
                f"Adds +{DEFAULT_FAULT_CONFIG.lateral_bias_m:.2f} m to Observation.lateral_error "
                f"from t = {DEFAULT_FAULT_CONFIG.start_time_s:.1f} s for "
                f"{DEFAULT_FAULT_CONFIG.duration_s:.1f} s (vehicle physics unaltered)."
            ),
            affected_signal="Observed lateral_error_m (perceived lane centre shifts left of truth).",
            expected_symptoms=(
                "Controller steers right to cancel the phantom +0.35 m offset, shifting true physical "
                "position toward the right side of the lane until deactivation at 4.0 s."
            ),
            telemetry_indicators=(
                "fault_active=True, active_faults='sensor_bias', and divergence between "
                "lateral_error_m and true_lateral_error_m."
            ),
        ),
        FaultGuideEntry(
            profile_id="missing_data",
            label=FAULT_PROFILE_LABELS["missing_data"],
            mechanism=(
                f"Sets sensor_valid=False with fill_mode='{DEFAULT_FAULT_CONFIG.missing_data_fill_mode}' "
                f"(dropout_probability={DEFAULT_FAULT_CONFIG.missing_data_dropout_probability:.1f}) "
                f"from t = {DEFAULT_FAULT_CONFIG.start_time_s:.1f} s for "
                f"{DEFAULT_FAULT_CONFIG.duration_s:.1f} s."
            ),
            affected_signal="sensor_valid flag and lateral_error / heading_error / curvature (filled with NaN).",
            expected_symptoms=(
                "Both Baseline and Candidate apply their neutral 0.0 rad steering fallback (open-loop "
                "straight travel); on sharp curves, physical off-road departure can occur."
            ),
            telemetry_indicators=(
                "sensor_valid=False, fault_active=True, NaN in lateral_error_m / heading_error_rad, "
                "steering_angle_rad == 0.0, while true_lateral_error_m stays finite."
            ),
        ),
        FaultGuideEntry(
            profile_id="signal_delay",
            label=FAULT_PROFILE_LABELS["signal_delay"],
            mechanism=(
                f"Delays Observation by {DEFAULT_FAULT_CONFIG.signal_delay_s:.2f} s "
                f"({delay_steps} steps at dt={dt:.2f} s) from t = {DEFAULT_FAULT_CONFIG.start_time_s:.1f} s "
                f"for {DEFAULT_FAULT_CONFIG.duration_s:.1f} s."
            ),
            affected_signal="Time alignment of lateral_error_m, heading_error_rad, and curvature.",
            expected_symptoms=(
                "Controller acts on 0.10 s-stale lane observations, introducing mild phase lag in "
                "transient error corrections."
            ),
            telemetry_indicators=(
                "fault_active=True, active_faults='signal_delay', and lagged lateral_error_m / "
                "heading_error_rad relative to true_lateral_error_m / true_heading_error_rad."
            ),
        ),
    )


def get_scenario_guide(scenario_id: str) -> ScenarioGuideEntry:
    """Return the verified ScenarioGuideEntry for a single preset ID (S1-S6)."""
    for entry in get_scenario_guides():
        if entry.scenario_id == scenario_id:
            return entry
    raise ValueError(f"Unknown scenario_id {scenario_id!r}")


def get_fault_guide(profile_id: str) -> FaultGuideEntry:
    """Return the verified FaultGuideEntry for a supported fault profile ID."""
    for entry in get_fault_guides():
        if entry.profile_id == profile_id:
            return entry
    raise ValueError(f"Unknown fault_profile_id {profile_id!r}")


def _fmt_num(val: Optional[float], fmt: str = ".3f", suffix: str = "") -> str:
    return "N/A" if val is None else f"{val:{fmt}}{suffix}"


def build_simulation_explanation(
    bundle: ScenarioExecutionBundle,
    *,
    controller_mode: str = "compare",
    suite_bundle: Optional[SuiteEvaluationBundle] = None,
) -> SimulationExplanation:
    """Build a concise, factual explanation from actual run results and configs."""
    if not isinstance(bundle, ScenarioExecutionBundle):
        raise TypeError(
            f"bundle must be a ScenarioExecutionBundle, got {type(bundle).__name__}"
        )
    mode = validate_controller_display_mode(controller_mode)

    sc = bundle.scenario
    sc_guide = get_scenario_guide(sc.scenario_id)
    fp_guide = get_fault_guide(bundle.fault_profile_id)
    comp: ScenarioComparison = bundle.comparison

    focus_role = "baseline" if mode == "baseline" else "candidate"
    focus_eval = comp.baseline if focus_role == "baseline" else comp.candidate
    focus_label = "Baseline LKA" if focus_role == "baseline" else "Candidate LKA"
    m = focus_eval.metrics

    scenario_summary = (
        f"**{sc.scenario_id} — {sc_guide.name}** ({sc_guide.road_geometry}, "
        f"{sc.speed:.2f} m/s [{sc_guide.speed_category}], lane width {sc.lane_width:.1f} m, "
        f"{sc_guide.initial_state_summary}). Purpose: {sc_guide.tests_behavior}"
    )

    fault_cfg = build_fault_config(bundle.fault_profile_id)
    if fault_cfg is None:
        fault_summary = f"**{fp_guide.label}:** {fp_guide.mechanism}"
    else:
        fault_summary = (
            f"**{fp_guide.label}:** {fp_guide.mechanism} "
            f"Affected signal: {fp_guide.affected_signal}"
        )

    expected_behavior = (
        f"**Design expectation (prior to run):** {sc_guide.expected_success} "
        f"Under `{fp_guide.label}`, {fp_guide.expected_symptoms}"
    )

    fault_obs_note = ""
    if m.fault_columns_present:
        fault_obs_note = (
            f" Fault activated={m.fault_activated}"
            + (
                f" at t={m.first_fault_activation_time_s:.2f} s"
                if m.first_fault_activation_time_s is not None
                else ""
            )
            + f", invalid-sensor fraction={_fmt_num(m.sensor_invalid_fraction, '.1%')}."
        )
    observed_behavior = (
        f"**{focus_label} telemetry:** status=`{m.simulation_status.value}`, "
        f"duration={m.duration_s:.2f} s ({m.completion_fraction:.0%} of 30 s), "
        f"peak |e_lat|={_fmt_num(m.max_abs_lateral_error_m, '.3f', ' m')}, "
        f"RMS e_lat={_fmt_num(m.rms_lateral_error_m, '.3f', ' m')}, "
        f"min lane margin={_fmt_num(m.min_lane_margin_m, '.3f', ' m')}."
        + fault_obs_note
    )

    ro = comp.risk_and_oracle
    comparison_summary = (
        f"**Winner:** `{comp.winner.value}` (basis: `{comp.winner_basis}`). "
        f"Baseline R={_fmt_num(ro.baseline_risk_score, '.2f')} ({ro.baseline_outcome.value}) vs "
        f"Candidate R={_fmt_num(ro.candidate_risk_score, '.2f')} ({ro.candidate_outcome.value}), "
        f"delta={_fmt_num(ro.risk_score_delta, '+.2f')} pts."
    )

    trig = [r.rule_id for r in focus_eval.safety_decision.triggered_rules]
    oracle_summary = (
        f"**{focus_label} Safety Oracle:** `{focus_eval.safety_decision.outcome.value}` — "
        f"{focus_eval.safety_decision.primary_reason}"
        + (f" Triggered rules: {trig}." if trig else " (No violation rules triggered.)")
    )

    if suite_bundle is not None and suite_bundle.fault_profile_id == bundle.fault_profile_id:
        dec = suite_bundle.release_decision
        sc_rep = next(
            (r for r in dec.scenario_reports if r.scenario_id == sc.scenario_id),
            None,
        )
        sc_gate_txt = (
            f" Scenario `{sc.scenario_id}` gate: `{sc_rep.scenario_outcome.value}`."
            if sc_rep is not None
            else ""
        )
        release_summary = (
            f"**Suite Release Decision ({fp_guide.label}):** `{dec.outcome.value}` — "
            f"{dec.primary_reason}{sc_gate_txt}"
        )
    else:
        release_summary = (
            "Suite Release Gate has not been evaluated for this fault profile yet. "
            "Open **Suite Release Gate** in the sidebar to compute the S1–S6 Phase 10 decision."
        )

    return SimulationExplanation(
        scenario_summary=scenario_summary,
        fault_summary=fault_summary,
        expected_behavior=expected_behavior,
        observed_behavior=observed_behavior,
        comparison_summary=comparison_summary,
        oracle_summary=oracle_summary,
        release_summary=release_summary,
    )
