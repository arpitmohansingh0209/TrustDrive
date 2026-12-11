"""Analytical Altair charts and risk explainability helpers (Phase 11 Task 4).

Consumes ``ScenarioExecutionBundle`` and Phase 7-9 models directly without
modifying original telemetry DataFrames, altering the Phase 7 risk formula,
or fabricating missing telemetry values.
"""

from typing import Any, Dict, List, Optional, Tuple

import altair as alt
import numpy as np
import pandas as pd

from analysis.risk_models import FactorBreakdown, RiskAssessment
from dashboard.service import (
    ScenarioExecutionBundle,
    explain_risk_assessment,
    validate_controller_display_mode,
)
from dashboard.theme import PALETTE, altair_theme_dict
from utils.config import DEFAULT_CONFIG, SimulationConfig

_FACTOR_ORDER: Tuple[str, ...] = ("S", "L", "E", "P")
alt.data_transformers.disable_max_rows()
_FACTOR_COLORS: Dict[str, str] = {
    "S": PALETTE.status_block,       # #C95649
    "L": PALETTE.candidate_amber,    # #D98A36
    "E": PALETTE.baseline_titanium,  # #8F98A3
    "P": PALETTE.status_review,      # #D49A3A
}
_CONTROLLER_COLORS: Dict[str, str] = {
    "Candidate LKA": PALETTE.candidate_amber,
    "Baseline LKA": PALETTE.baseline_titanium,
}


def _validate_bundle_and_mode(
    bundle: ScenarioExecutionBundle,
    controller_mode: str,
) -> str:
    if not isinstance(bundle, ScenarioExecutionBundle):
        raise TypeError(
            f"bundle must be a ScenarioExecutionBundle, got {type(bundle).__name__}"
        )
    return validate_controller_display_mode(controller_mode)


def _selected_roles(controller_mode: str) -> List[Tuple[str, str]]:
    if controller_mode == "candidate":
        return [("candidate", "Candidate LKA")]
    if controller_mode == "baseline":
        return [("baseline", "Baseline LKA")]
    return [("candidate", "Candidate LKA"), ("baseline", "Baseline LKA")]


def _finite_series(df: pd.DataFrame, col: str) -> pd.Series:
    """Return numeric series with +/-inf converted to NaN (never to 0.0)."""
    numeric = pd.to_numeric(df[col], errors="coerce")
    return numeric.replace([np.inf, -np.inf], np.nan)


def _apply_theme(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    return chart.configure(**altair_theme_dict()["config"])


def _empty_chart(title: str, message: str, height: int = 240) -> alt.Chart:
    df = pd.DataFrame({"x": [0.5], "y": [0.5], "msg": [message]})
    chart = (
        alt.Chart(df, title=title)
        .mark_text(color=PALETTE.text_secondary, fontSize=12)
        .encode(
            x=alt.X("x:Q", axis=None, scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("y:Q", axis=None, scale=alt.Scale(domain=[0, 1])),
            text="msg:N",
        )
        .properties(height=height)
    )
    return _apply_theme(chart)


def extract_fault_windows(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
) -> pd.DataFrame:
    """Extract contiguous [start_s, end_s] fault-active windows without mutating telemetry."""
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    windows: List[Dict[str, Any]] = []
    # Check primary selected role first; in compare mode include union of active fault windows.
    for role, label in _selected_roles(mode):
        df = bundle.result_for_role(role).telemetry
        if df.empty or "time_s" not in df.columns or "fault_active" not in df.columns:
            continue
        times = _finite_series(df, "time_s").to_numpy(dtype=float)
        flags = df["fault_active"].fillna(False).astype(bool).to_numpy()
        in_window = False
        start_t = 0.0
        for idx, active in enumerate(flags):
            t_val = times[idx]
            if not np.isfinite(t_val):
                continue
            if active and not in_window:
                in_window = True
                start_t = float(t_val)
            elif not active and in_window:
                prev_t = float(times[idx - 1]) if idx > 0 and np.isfinite(times[idx - 1]) else start_t
                windows.append({"start_s": start_t, "end_s": prev_t, "source": label})
                in_window = False
        if in_window:
            end_t = float(times[-1]) if len(times) > 0 and np.isfinite(times[-1]) else start_t
            windows.append({"start_s": start_t, "end_s": end_t, "source": label})

    if not windows:
        return pd.DataFrame(columns=["start_s", "end_s", "source"])
    return pd.DataFrame(windows)


def extract_lateral_error_frame(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
    *,
    include_observed: bool = True,
) -> pd.DataFrame:
    """Extract lateral error time-series (physical truth + optional faulted observations).

    Preserves NaN for dropped/missing observations and never replaces missing
    values with zeros or confuses lateral error with world y_m position.
    """
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    frames: List[pd.DataFrame] = []

    for role, label in _selected_roles(mode):
        df = bundle.result_for_role(role).telemetry
        if df.empty or "time_s" not in df.columns:
            continue

        time_col = _finite_series(df, "time_s")
        has_truth = "true_lateral_error_m" in df.columns
        truth_col_name = "true_lateral_error_m" if has_truth else "lateral_error_m"
        if truth_col_name not in df.columns:
            continue

        sensor_valid = (
            df["sensor_valid"].fillna(True).astype(bool)
            if "sensor_valid" in df.columns
            else pd.Series(True, index=df.index)
        )
        fault_active = (
            df["fault_active"].fillna(False).astype(bool)
            if "fault_active" in df.columns
            else pd.Series(False, index=df.index)
        )

        truth_vals = _finite_series(df, truth_col_name)
        true_frame = pd.DataFrame(
            {
                "time_s": time_col,
                "controller": label,
                "role": role,
                "series": f"{label} (Physical)",
                "trace_kind": "physical",
                "lateral_error_m": truth_vals,
                "sensor_valid": sensor_valid,
                "fault_active": fault_active,
            }
        )
        true_frame = true_frame.dropna(subset=["time_s"])
        if not true_frame.empty:
            frames.append(true_frame)

        # Include faulted observation line only when fault columns exist and observed != truth.
        if include_observed and has_truth and "lateral_error_m" in df.columns:
            obs_vals = _finite_series(df, "lateral_error_m")
            differs = (
                (obs_vals.isna() != truth_vals.isna())
                | (~np.isclose(obs_vals.fillna(0.0), truth_vals.fillna(0.0), atol=1e-6))
            )
            if bool(differs.any()):
                obs_frame = pd.DataFrame(
                    {
                        "time_s": time_col,
                        "controller": label,
                        "role": role,
                        "series": f"{label} (Sensor Obs)",
                        "trace_kind": "observed",
                        "lateral_error_m": obs_vals,
                        "sensor_valid": sensor_valid,
                        "fault_active": fault_active,
                    }
                ).dropna(subset=["time_s"])
                if not obs_frame.empty:
                    frames.append(obs_frame)

    if not frames:
        return pd.DataFrame(
            columns=[
                "time_s",
                "controller",
                "role",
                "series",
                "trace_kind",
                "lateral_error_m",
                "sensor_valid",
                "fault_active",
            ]
        )
    return pd.concat(frames, ignore_index=True)


def extract_steering_heading_frame(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
) -> pd.DataFrame:
    """Extract steering command (rad) and ground-truth heading error (rad) over time."""
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    frames: List[pd.DataFrame] = []

    for role, label in _selected_roles(mode):
        df = bundle.result_for_role(role).telemetry
        if df.empty or "time_s" not in df.columns or "steering_angle_rad" not in df.columns:
            continue
        head_col = "true_heading_error_rad" if "true_heading_error_rad" in df.columns else "heading_error_rad"
        if head_col not in df.columns:
            continue

        sensor_valid = (
            df["sensor_valid"].fillna(True).astype(bool)
            if "sensor_valid" in df.columns
            else pd.Series(True, index=df.index)
        )
        fault_active = (
            df["fault_active"].fillna(False).astype(bool)
            if "fault_active" in df.columns
            else pd.Series(False, index=df.index)
        )

        part = pd.DataFrame(
            {
                "time_s": _finite_series(df, "time_s"),
                "controller": label,
                "role": role,
                "steering_angle_rad": _finite_series(df, "steering_angle_rad"),
                "heading_error_rad": _finite_series(df, head_col),
                "sensor_valid": sensor_valid,
                "fault_active": fault_active,
            }
        ).dropna(subset=["time_s"])
        if not part.empty:
            frames.append(part)

    if not frames:
        return pd.DataFrame(
            columns=[
                "time_s",
                "controller",
                "role",
                "steering_angle_rad",
                "heading_error_rad",
                "sensor_valid",
                "fault_active",
            ]
        )
    return pd.concat(frames, ignore_index=True)


def _format_raw_metrics(breakdown: FactorBreakdown) -> str:
    parts = [f"{k}={v:.4g}" for k, v in breakdown.raw_metrics.items()]
    return ", ".join(parts)


def build_risk_explainability_summary(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
) -> List[Dict[str, Any]]:
    """Return structured Phase 7 RiskAssessment explainability summaries."""
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    comp = bundle.comparison
    eval_map = {
        "candidate": ("Candidate LKA", comp.candidate),
        "baseline": ("Baseline LKA", comp.baseline),
    }

    summaries: List[Dict[str, Any]] = []
    for role, label in _selected_roles(mode):
        _, ctrl_eval = eval_map[role]
        assessment: Optional[RiskAssessment] = ctrl_eval.risk_assessment
        insight = explain_risk_assessment(assessment)
        if assessment is None or insight is None:
            summaries.append(
                {
                    "role": role,
                    "controller": label,
                    "available": False,
                    "risk_score": None,
                    "oracle_outcome": ctrl_eval.safety_decision.outcome.value,
                    "dominant_factor": None,
                    "dominant_factor_name": None,
                    "dominant_contribution": None,
                    "factors": [],
                    "failure_reason": ctrl_eval.failure_reason or ctrl_eval.safety_decision.primary_reason,
                }
            )
            continue

        factor_objects: Dict[str, FactorBreakdown] = {
            "S": assessment.severity,
            "L": assessment.likelihood,
            "E": assessment.exposure,
            "P": assessment.propagation,
        }
        factor_rows = []
        for f_key in _FACTOR_ORDER:
            fb = factor_objects[f_key]
            factor_rows.append(
                {
                    "factor": f_key,
                    "name": fb.name,
                    "weight": fb.weight,
                    "score": fb.score,
                    "weighted_contribution": fb.weighted_contribution,
                    "is_dominant": f_key == insight.dominant_factor,
                    "rationale": fb.rationale,
                    "raw_metrics": dict(fb.raw_metrics),
                    "raw_metrics_text": _format_raw_metrics(fb),
                }
            )

        summaries.append(
            {
                "role": role,
                "controller": label,
                "available": True,
                "risk_score": insight.risk_score,
                "oracle_outcome": ctrl_eval.safety_decision.outcome.value,
                "formula": assessment.formula,
                "dominant_factor": insight.dominant_factor,
                "dominant_factor_name": insight.dominant_factor_name,
                "dominant_contribution": insight.dominant_contribution,
                "dominant_rationale": insight.rationale,
                "factors": factor_rows,
            }
        )
    return summaries


def extract_risk_breakdown_frame(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
) -> pd.DataFrame:
    """Build tidy DataFrame of S, L, E, P weighted contributions for Altair."""
    summaries = build_risk_explainability_summary(bundle, controller_mode)
    rows: List[Dict[str, Any]] = []
    for item in summaries:
        if not item["available"]:
            continue
        for f_row in item["factors"]:
            rows.append(
                {
                    "controller": item["controller"],
                    "role": item["role"],
                    "oracle_outcome": item["oracle_outcome"],
                    "total_risk_score": item["risk_score"],
                    "factor": f_row["factor"],
                    "factor_label": f"{f_row['factor']} — {f_row['name']} (w={f_row['weight']:.2f})",
                    "factor_name": f_row["name"],
                    "weight": f_row["weight"],
                    "score": f_row["score"],
                    "weighted_contribution": f_row["weighted_contribution"],
                    "is_dominant": f_row["is_dominant"],
                    "dominant_tag": "Top Contributor" if f_row["is_dominant"] else "",
                    "rationale": f_row["rationale"],
                    "raw_metrics_text": f_row["raw_metrics_text"],
                }
            )

    if not rows:
        return pd.DataFrame(
            columns=[
                "controller",
                "role",
                "oracle_outcome",
                "total_risk_score",
                "factor",
                "factor_label",
                "factor_name",
                "weight",
                "score",
                "weighted_contribution",
                "is_dominant",
                "dominant_tag",
                "rationale",
                "raw_metrics_text",
            ]
        )
    return pd.DataFrame(rows)


def _fault_shading_layer(fault_df: pd.DataFrame) -> Optional[alt.Chart]:
    if fault_df.empty:
        return None
    return (
        alt.Chart(fault_df)
        .mark_rect(color=PALETTE.status_review, opacity=0.14)
        .encode(
            x=alt.X("start_s:Q"),
            x2=alt.X2("end_s:Q"),
            tooltip=[
                alt.Tooltip("source:N", title="Fault Source"),
                alt.Tooltip("start_s:Q", title="Fault Start (s)", format=".2f"),
                alt.Tooltip("end_s:Q", title="Fault End (s)", format=".2f"),
            ],
        )
    )


def build_lateral_error_chart(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    include_observed: bool = True,
    height: int = 360,
) -> alt.TopLevelMixin:
    """Chart 1: Lateral error (m) over time with lane/off-road boundaries."""
    if not isinstance(sim_config, SimulationConfig):
        raise TypeError(f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}")
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    df = extract_lateral_error_frame(bundle, mode, include_observed=include_observed)
    if df.empty or df["lateral_error_m"].dropna().empty:
        return _empty_chart(
            "Lateral Error & Safety Envelope",
            "No valid lateral error telemetry available.",
            height=height,
        )

    half_lane = bundle.scenario.lane_width / 2.0
    offroad_limit = half_lane + sim_config.offroad_margin_m

    series_domain = []
    series_colors = []
    series_dashes = []
    for role, label in _selected_roles(mode):
        color = _CONTROLLER_COLORS[label]
        series_domain.append(f"{label} (Physical)")
        series_colors.append(color)
        series_dashes.append([1, 0] if role == "candidate" else [6, 3])
        obs_name = f"{label} (Sensor Obs)"
        if obs_name in set(df["series"]):
            series_domain.append(obs_name)
            series_colors.append(PALETTE.status_review if role == "candidate" else PALETTE.text_secondary)
            series_dashes.append([2, 3])

    max_abs = float(df["lateral_error_m"].abs().max())
    y_bound = max(offroad_limit * 1.15, max_abs * 1.1)

    lines = (
        alt.Chart(df)
        .mark_line(strokeWidth=2.4)
        .encode(
            x=alt.X("time_s:Q", title="Time (s)"),
            y=alt.Y(
                "lateral_error_m:Q",
                title="Lateral Error (m, +left / -right)",
                scale=alt.Scale(domain=[-y_bound, y_bound]),
            ),
            color=alt.Color(
                "series:N",
                title="Series",
                scale=alt.Scale(domain=series_domain, range=series_colors),
            ),
            strokeDash=alt.StrokeDash(
                "series:N",
                legend=None,
                scale=alt.Scale(domain=series_domain, range=series_dashes),
            ),
            tooltip=[
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("time_s:Q", title="Time (s)", format=".2f"),
                alt.Tooltip("lateral_error_m:Q", title="Lateral Error (m)", format=".4f"),
                alt.Tooltip("sensor_valid:N", title="Sensor Valid"),
                alt.Tooltip("fault_active:N", title="Fault Active"),
            ],
        )
    )

    ref_df = pd.DataFrame(
        [
            {"y": 0.0, "label": "Lane Centre (0 m)", "color": PALETTE.border},
            {"y": half_lane, "label": f"Left Edge (+{half_lane:.2f} m)", "color": PALETTE.road_marking},
            {"y": -half_lane, "label": f"Right Edge (-{half_lane:.2f} m)", "color": PALETTE.road_marking},
            {"y": offroad_limit, "label": f"Off-road (+{offroad_limit:.2f} m)", "color": PALETTE.status_block},
            {"y": -offroad_limit, "label": f"Off-road (-{offroad_limit:.2f} m)", "color": PALETTE.status_block},
        ]
    )
    ref_rules = (
        alt.Chart(ref_df)
        .mark_rule(strokeDash=[4, 4], strokeWidth=1.1, opacity=0.75)
        .encode(
            y="y:Q",
            color=alt.Color("color:N", scale=None),
            tooltip=[alt.Tooltip("label:N", title="Boundary")],
        )
    )

    layers = []
    fault_layer = _fault_shading_layer(extract_fault_windows(bundle, mode))
    if fault_layer is not None:
        layers.append(fault_layer)
    layers.extend([ref_rules, lines])

    chart = alt.layer(*layers).properties(
        title=f"Lateral Error & Safety Envelope ({bundle.scenario.scenario_id})",
        height=height,
    )
    return _apply_theme(chart)


def build_steering_heading_chart(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    panel_height: int = 220,
) -> alt.TopLevelMixin:
    """Chart 2: Steering command (rad) and heading error (rad) on aligned panels."""
    if not isinstance(sim_config, SimulationConfig):
        raise TypeError(f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}")
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    df = extract_steering_heading_frame(bundle, mode)
    if df.empty:
        return _empty_chart(
            "Steering & Heading Response",
            "No valid steering or heading telemetry available.",
            height=panel_height * 2,
        )

    roles = _selected_roles(mode)
    ctrl_domain = [label for _, label in roles]
    ctrl_colors = [_CONTROLLER_COLORS[label] for label in ctrl_domain]
    ctrl_dashes = [[1, 0] if role == "candidate" else [6, 3] for role, _ in roles]
    fault_layer = _fault_shading_layer(extract_fault_windows(bundle, mode))

    max_steer = float(sim_config.max_steering_angle_rad)
    steer_ref = pd.DataFrame(
        [
            {"y": max_steer, "label": f"+Max Steer (+{max_steer:.2f} rad)"},
            {"y": -max_steer, "label": f"-Max Steer (-{max_steer:.2f} rad)"},
        ]
    )
    steer_rules = (
        alt.Chart(steer_ref)
        .mark_rule(color=PALETTE.status_block, strokeDash=[4, 4], strokeWidth=1.0, opacity=0.7)
        .encode(y="y:Q", tooltip=[alt.Tooltip("label:N", title="Actuator Limit")])
    )
    steer_lines = (
        alt.Chart(df)
        .mark_line(strokeWidth=2.3)
        .encode(
            x=alt.X("time_s:Q", title=""),
            y=alt.Y(
                "steering_angle_rad:Q",
                title="Steering (rad, +left)",
                scale=alt.Scale(domain=[-max_steer * 1.12, max_steer * 1.12]),
            ),
            color=alt.Color(
                "controller:N",
                title="Controller",
                scale=alt.Scale(domain=ctrl_domain, range=ctrl_colors),
            ),
            strokeDash=alt.StrokeDash(
                "controller:N",
                legend=None,
                scale=alt.Scale(domain=ctrl_domain, range=ctrl_dashes),
            ),
            tooltip=[
                alt.Tooltip("controller:N", title="Controller"),
                alt.Tooltip("time_s:Q", title="Time (s)", format=".2f"),
                alt.Tooltip("steering_angle_rad:Q", title="Steering (rad)", format=".4f"),
                alt.Tooltip("sensor_valid:N", title="Sensor Valid"),
            ],
        )
    )
    steer_layers = ([fault_layer] if fault_layer is not None else []) + [steer_rules, steer_lines]
    steer_panel = alt.layer(*steer_layers).properties(
        title="Steering Command (rad)",
        height=panel_height,
    )

    head_zero = alt.Chart(pd.DataFrame({"y": [0.0]})).mark_rule(
        color=PALETTE.border, strokeDash=[3, 3]
    ).encode(y="y:Q")
    head_lines = (
        alt.Chart(df)
        .mark_line(strokeWidth=2.3)
        .encode(
            x=alt.X("time_s:Q", title="Time (s)"),
            y=alt.Y("heading_error_rad:Q", title="Heading Error (rad)"),
            color=alt.Color(
                "controller:N",
                legend=None,
                scale=alt.Scale(domain=ctrl_domain, range=ctrl_colors),
            ),
            strokeDash=alt.StrokeDash(
                "controller:N",
                legend=None,
                scale=alt.Scale(domain=ctrl_domain, range=ctrl_dashes),
            ),
            tooltip=[
                alt.Tooltip("controller:N", title="Controller"),
                alt.Tooltip("time_s:Q", title="Time (s)", format=".2f"),
                alt.Tooltip("heading_error_rad:Q", title="Heading Error (rad)", format=".4f"),
                alt.Tooltip("fault_active:N", title="Fault Active"),
            ],
        )
    )
    head_layers = ([fault_layer] if fault_layer is not None else []) + [head_zero, head_lines]
    head_panel = alt.layer(*head_layers).properties(
        title="Heading Error (rad)",
        height=panel_height,
    )

    combined = alt.vconcat(steer_panel, head_panel, spacing=12)
    return _apply_theme(combined)


def build_risk_breakdown_chart(
    bundle: ScenarioExecutionBundle,
    controller_mode: str = "compare",
    *,
    height_top: int = 150,
    height_bottom: int = 250,
) -> alt.TopLevelMixin:
    """Chart 3: Master risk score R stacked by S/L/E/P plus dominant factor view."""
    mode = _validate_bundle_and_mode(bundle, controller_mode)
    df = extract_risk_breakdown_frame(bundle, mode)
    if df.empty:
        return _empty_chart(
            "Risk Score & Factor Breakdown",
            "Risk assessment unavailable (insufficient or errored run).",
            height=height_top + height_bottom,
        )

    factor_domain = list(_FACTOR_ORDER)
    factor_range = [_FACTOR_COLORS[k] for k in factor_domain]

    oracle_df = pd.DataFrame(
        [
            {"x": 25.0, "label": "Oracle Review (R = 25)", "color": PALETTE.status_review},
            {"x": 60.0, "label": "Oracle Block (R = 60)", "color": PALETTE.status_block},
        ]
    )
    oracle_rules = (
        alt.Chart(oracle_df)
        .mark_rule(strokeDash=[4, 4], strokeWidth=1.4)
        .encode(
            x="x:Q",
            color=alt.Color("color:N", scale=None),
            tooltip=[alt.Tooltip("label:N", title="Safety Oracle Gate")],
        )
    )

    stacked_bars = (
        alt.Chart(df)
        .mark_bar(size=30)
        .encode(
            x=alt.X(
                "sum(weighted_contribution):Q",
                title="Risk Score R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)",
                scale=alt.Scale(domain=[0, 100]),
            ),
            y=alt.Y("controller:N", title=""),
            color=alt.Color(
                "factor:N",
                title="Factor",
                scale=alt.Scale(domain=factor_domain, range=factor_range),
            ),
            order=alt.Order("factor:N", sort="ascending"),
            tooltip=[
                alt.Tooltip("controller:N", title="Controller"),
                alt.Tooltip("total_risk_score:Q", title="Total R", format=".2f"),
                alt.Tooltip("factor_label:N", title="Factor"),
                alt.Tooltip("score:Q", title="Normalized [0..1]", format=".3f"),
                alt.Tooltip("weighted_contribution:Q", title="Contribution (pts)", format=".2f"),
                alt.Tooltip("dominant_tag:N", title="Status"),
            ],
        )
    )

    total_labels = (
        alt.Chart(df)
        .transform_aggregate(
            total_r="sum(weighted_contribution)",
            groupby=["controller"],
        )
        .mark_text(align="left", dx=8, color=PALETTE.text_primary, fontSize=12, font="monospace")
        .encode(
            x="total_r:Q",
            y="controller:N",
            text=alt.Text("total_r:Q", format=".2f"),
        )
    )

    top_panel = alt.layer(stacked_bars, oracle_rules, total_labels).properties(
        title="Total Risk Score R (0–100) & Oracle Thresholds",
        height=height_top,
    )

    # Bottom panel: per-factor weighted contributions highlighting the dominant contributor
    factor_bars = (
        alt.Chart(df)
        .mark_bar(cornerRadiusEnd=3)
        .encode(
            x=alt.X("weighted_contribution:Q", title="Weighted Contribution to R (points)"),
            y=alt.Y("factor_label:N", title="", sort=None),
            yOffset=alt.YOffset("controller:N"),
            color=alt.Color(
                "controller:N",
                title="Controller",
                scale=alt.Scale(
                    domain=[label for _, label in _selected_roles(mode)],
                    range=[_CONTROLLER_COLORS[label] for _, label in _selected_roles(mode)],
                ),
            ),
            stroke=alt.condition(
                alt.datum.is_dominant,
                alt.value(PALETTE.text_primary),
                alt.value("transparent"),
            ),
            strokeWidth=alt.condition(alt.datum.is_dominant, alt.value(1.8), alt.value(0.0)),
            opacity=alt.condition(alt.datum.is_dominant, alt.value(1.0), alt.value(0.75)),
            tooltip=[
                alt.Tooltip("controller:N", title="Controller"),
                alt.Tooltip("factor_label:N", title="Factor"),
                alt.Tooltip("weighted_contribution:Q", title="Points to R", format=".2f"),
                alt.Tooltip("score:Q", title="Normalized Score", format=".3f"),
                alt.Tooltip("dominant_tag:N", title="Dominant"),
                alt.Tooltip("rationale:N", title="Rationale"),
                alt.Tooltip("raw_metrics_text:N", title="Raw Metrics"),
            ],
        )
        .properties(
            title="Factor Contributions (Outlined = Dominant Contributor)",
            height=height_bottom,
        )
    )

    combined = alt.vconcat(top_panel, factor_bars, spacing=12)
    return _apply_theme(combined)
