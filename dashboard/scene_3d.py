"""Telemetry-driven 3D road geometry and WebGL payload builder (Phase 11 Task 3).

Converts TrustDrive ``ScenarioExecutionBundle`` telemetry and ``Road``
geometry into strict, offline-safe JSON payloads consumed by
``dashboard/assets/viewport_3d.html`` (using locally vendored Three.js r147).

Coordinate mapping (TrustDrive world -> Three.js Y-up):
    TrustDrive: +x forward, +y left, +heading counter-clockwise from +x.
    Three.js:   +X = x_m, +Y = height_m (up), +Z = -y_m, rotation.y = +heading_rad.
    This is a proper right-handed rotation (-90 deg about +X) preserving steering
    and curvature direction for both left (+k) and right (-k) turns.
"""

from functools import lru_cache
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
import streamlit.components.v1 as components

from dashboard.service import (
    ScenarioExecutionBundle,
    finite_or_none,
    strict_json_dumps,
    validate_controller_display_mode,
)
from dashboard.theme import PALETTE
from simulator.road import Road, wrap_angle
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import SimulationResult, SimulationStatus

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_THREE_JS_PATH = _ASSETS_DIR / "three.min.js"
_VIEWPORT_TEMPLATE_PATH = _ASSETS_DIR / "viewport_3d.html"

_ROAD_BEHIND_M = 25.0
_ROAD_AHEAD_M = 45.0
_DEFAULT_ROAD_SAMPLES = 260
_CLOSED_LOOP_SAMPLES = 360


def world_to_threejs(x_m: float, y_m: float, height_m: float = 0.0) -> Tuple[float, float, float]:
    """Map TrustDrive (x_m, y_m, height_m) into Three.js (X, Y_up, Z)."""
    return (float(x_m), float(height_m), -float(y_m))


def world_heading_to_threejs_yaw(heading_rad: float) -> float:
    """Map TrustDrive counter-clockwise yaw (rad) to Three.js rotation.y (rad)."""
    return float(heading_rad)


def _unwrapped_arc_bounds(road: Road, dfs: Iterable[pd.DataFrame]) -> Tuple[float, float]:
    """Return continuous (min_s_m, max_s_m) across one or more telemetry DataFrames."""
    min_s = 0.0
    max_s = 0.0
    initialized = False

    for df in dfs:
        if df.empty or "x_m" not in df.columns or "y_m" not in df.columns:
            continue
        xs = pd.to_numeric(df["x_m"], errors="coerce").to_numpy(dtype=float)
        ys = pd.to_numeric(df["y_m"], errors="coerce").to_numpy(dtype=float)
        valid_mask = np.isfinite(xs) & np.isfinite(ys)
        xs = xs[valid_mask]
        ys = ys[valid_mask]
        if len(xs) == 0:
            continue

        if road.is_straight:
            local_min = float(np.min(xs))
            local_max = float(np.max(xs))
        else:
            k = road.curvature_1pm
            s_prev_proj, _, _ = road.project(float(xs[0]), float(ys[0]))
            s_curr = s_prev_proj
            local_min = s_curr
            local_max = s_curr
            for idx in range(1, len(xs)):
                try:
                    s_proj, _, _ = road.project(float(xs[idx]), float(ys[idx]))
                except ValueError:
                    continue
                ds = float(wrap_angle(k * (s_proj - s_prev_proj))) / k
                s_curr += ds
                s_prev_proj = s_proj
                if s_curr < local_min:
                    local_min = s_curr
                if s_curr > local_max:
                    local_max = s_curr

        if not initialized:
            min_s, max_s = local_min, local_max
            initialized = True
        else:
            min_s = min(min_s, local_min)
            max_s = max(max_s, local_max)

    return min_s, max_s


def _offset_xy_at(road: Road, s_m: np.ndarray, signed_offset_m: float) -> Tuple[np.ndarray, np.ndarray]:
    """Compute world (x, y) shifted along the left normal by ``signed_offset_m``."""
    theta = road.tangent_angle_at(s_m)
    cx, cy = road.centreline_xy(s_m)
    return cx - signed_offset_m * np.sin(theta), cy + signed_offset_m * np.cos(theta)


def _pairs_to_xz(xs: np.ndarray, ys: np.ndarray) -> List[List[float]]:
    return [[round(float(x), 4), round(-float(y), 4)] for x, y in zip(xs, ys)]


def build_road_geometry(
    road: Road,
    dfs: Iterable[pd.DataFrame],
    *,
    offroad_margin_m: float = DEFAULT_CONFIG.offroad_margin_m,
) -> Dict[str, Any]:
    """Sample road centreline, lane boundaries, and off-road limits from ``Road``.

    For curved trajectories exceeding one full circumference (such as S4), the
    returned metadata records the full unwrapped ``arc_end_m`` while sampling a
    seamless closed loop over ``[0, 2*pi*R]`` so the 3D road covers 100% of the
    circular track with zero gaps and zero overlapping Z-fighting triangles.
    """
    min_s, max_s = _unwrapped_arc_bounds(road, dfs)
    arc_start = min_s - _ROAD_BEHIND_M
    arc_end = max_s + _ROAD_AHEAD_M

    circumference: Optional[float] = None
    is_closed_loop = False
    if not road.is_straight:
        circumference = 2.0 * math.pi * road.radius_m
        if (arc_end - arc_start) >= circumference:
            is_closed_loop = True
            s_samples = np.linspace(0.0, circumference, _CLOSED_LOOP_SAMPLES, endpoint=False)
        else:
            span = max(arc_end - arc_start, 10.0)
            num_samples = max(_DEFAULT_ROAD_SAMPLES, int(math.ceil(span / 2.0)))
            s_samples = np.linspace(arc_start, arc_end, num_samples)
    else:
        span = max(arc_end - arc_start, 10.0)
        num_samples = max(_DEFAULT_ROAD_SAMPLES, int(math.ceil(span / 2.0)))
        s_samples = np.linspace(arc_start, arc_end, num_samples)

    cx, cy = road.centreline_xy(s_samples)
    lx, ly = road.boundary_xy(s_samples, "left")
    rx, ry = road.boundary_xy(s_samples, "right")
    offroad_half = road.lane_width_m / 2.0 + offroad_margin_m
    lox, loy = _offset_xy_at(road, s_samples, offroad_half)
    rox, roy = _offset_xy_at(road, s_samples, -offroad_half)

    return {
        "lane_width_m": float(road.lane_width_m),
        "offroad_margin_m": float(offroad_margin_m),
        "offroad_half_width_m": float(offroad_half),
        "curvature_1pm": float(road.curvature_1pm),
        "is_straight": bool(road.is_straight),
        "radius_m": None if road.is_straight else float(road.radius_m),
        "circumference_m": circumference,
        "is_closed_loop": is_closed_loop,
        "arc_start_m": float(arc_start),
        "arc_end_m": float(arc_end),
        "traveled_arc_m": float(max(0.0, max_s - min_s)),
        "sample_count": int(len(s_samples)),
        "centreline_xz": _pairs_to_xz(cx, cy),
        "left_edge_xz": _pairs_to_xz(lx, ly),
        "right_edge_xz": _pairs_to_xz(rx, ry),
        "left_offroad_xz": _pairs_to_xz(lox, loy),
        "right_offroad_xz": _pairs_to_xz(rox, roy),
    }


def _safe_float_list(
    df: pd.DataFrame,
    col: str,
    fallback_col: Optional[str] = None,
    *,
    ndigits: int = 5,
) -> List[Optional[float]]:
    target = col if col in df.columns else fallback_col
    if target is None or target not in df.columns:
        return [None] * len(df)
    values: List[Optional[float]] = []
    for raw in df[target].tolist():
        try:
            cleaned = finite_or_none(float(raw))
        except (TypeError, ValueError):
            cleaned = None
        if cleaned is not None:
            cleaned = round(cleaned, ndigits)
        values.append(cleaned)
    return values


def _safe_bool_list(df: pd.DataFrame, col: str, default: bool) -> List[bool]:
    if col not in df.columns:
        return [default] * len(df)
    out: List[bool] = []
    for raw in df[col].tolist():
        if pd.isna(raw):
            out.append(default)
        else:
            out.append(bool(raw))
    return out


def _safe_str_list(df: pd.DataFrame, col: str) -> List[str]:
    if col not in df.columns:
        return [""] * len(df)
    out: List[str] = []
    for raw in df[col].tolist():
        if raw is None or (isinstance(raw, float) and math.isnan(raw)):
            out.append("")
        else:
            out.append(str(raw))
    return out


def _extract_trajectory_payload(
    result: SimulationResult,
    *,
    oracle_outcome: str,
    risk_score: Optional[float],
    error_reason: Optional[str],
) -> Dict[str, Any]:
    """Serialize one SimulationResult's telemetry into finite columnar arrays."""
    df = result.telemetry
    row_count = len(df)

    times = _safe_float_list(df, "time_s")
    xs = _safe_float_list(df, "x_m")
    ys = _safe_float_list(df, "y_m")
    # Three.js Z = -y_m.
    zs = [(-val if val is not None else None) for val in ys]
    headings = _safe_float_list(df, "heading_rad")
    speeds = _safe_float_list(df, "speed_mps")
    steerings = _safe_float_list(df, "steering_angle_rad")
    obs_lat = _safe_float_list(df, "lateral_error_m")
    obs_head = _safe_float_list(df, "heading_error_rad")
    true_lat = _safe_float_list(df, "true_lateral_error_m", fallback_col="lateral_error_m")
    true_head = _safe_float_list(df, "true_heading_error_rad", fallback_col="heading_error_rad")
    sensor_valid = _safe_bool_list(df, "sensor_valid", default=True)
    fault_active = _safe_bool_list(df, "fault_active", default=False)
    active_faults = _safe_str_list(df, "active_faults")

    # Find last valid spatial point for terminal/off-road marker.
    terminal_xz: Optional[List[float]] = None
    for idx in range(row_count - 1, -1, -1):
        if xs[idx] is not None and zs[idx] is not None:
            terminal_xz = [xs[idx], zs[idx]]
            break

    duration_s = 0.0
    for val in reversed(times):
        if val is not None:
            duration_s = float(val)
            break

    return {
        "controller_name": result.controller_name,
        "simulation_status": result.simulation_status.value,
        "terminated_early": result.simulation_status == SimulationStatus.TERMINATED_EARLY,
        "is_error": result.simulation_status == SimulationStatus.ERROR,
        "error_reason": error_reason,
        "oracle_outcome": oracle_outcome,
        "risk_score": finite_or_none(risk_score),
        "sample_count": row_count,
        "duration_s": duration_s,
        "terminal_xz": terminal_xz,
        "t": times,
        "x": xs,
        "z": zs,
        "y_world": ys,
        "h": headings,
        "v": speeds,
        "steer": steerings,
        "obs_lat": obs_lat,
        "obs_head": obs_head,
        "true_lat": true_lat,
        "true_head": true_head,
        "valid": sensor_valid,
        "fault": fault_active,
        "active_faults": active_faults,
    }


def build_scene_3d_payload(
    bundle: ScenarioExecutionBundle,
    *,
    initial_mode: str = "compare",
    sim_config: SimulationConfig = DEFAULT_CONFIG,
) -> Dict[str, Any]:
    """Build complete strict-JSON-ready 3D scene payload from ScenarioExecutionBundle."""
    if not isinstance(bundle, ScenarioExecutionBundle):
        raise TypeError(
            f"bundle must be a ScenarioExecutionBundle, got {type(bundle).__name__}"
        )
    if not isinstance(sim_config, SimulationConfig):
        raise TypeError(
            f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}"
        )
    mode = validate_controller_display_mode(initial_mode)

    scenario = bundle.scenario
    road = Road(lane_width_m=scenario.lane_width, curvature_1pm=scenario.curvature)
    road_geom = build_road_geometry(
        road,
        (bundle.baseline_result.telemetry, bundle.candidate_result.telemetry),
        offroad_margin_m=sim_config.offroad_margin_m,
    )

    comp = bundle.comparison
    baseline_traj = _extract_trajectory_payload(
        bundle.baseline_result,
        oracle_outcome=comp.baseline.safety_decision.outcome.value,
        risk_score=comp.baseline.metrics.risk_score,
        error_reason=bundle.baseline_error,
    )
    candidate_traj = _extract_trajectory_payload(
        bundle.candidate_result,
        oracle_outcome=comp.candidate.safety_decision.outcome.value,
        risk_score=comp.candidate.metrics.risk_score,
        error_reason=bundle.candidate_error,
    )

    max_duration_s = max(baseline_traj["duration_s"], candidate_traj["duration_s"], 0.0)
    fault_types = (
        [f.fault_type.value for f in bundle.fault_config.faults]
        if bundle.fault_config is not None
        else []
    )
    signal_delay_s: Optional[float] = None
    if bundle.fault_config is not None:
        for fault in bundle.fault_config.faults:
            delay_val = getattr(fault, "delay_s", None)
            if delay_val is not None:
                signal_delay_s = float(delay_val)
                break

    return {
        "scenario": {
            "scenario_id": scenario.scenario_id,
            "road_type": scenario.road_type,
            "speed_mps": float(scenario.speed),
            "lane_width_m": float(scenario.lane_width),
            "curvature_1pm": float(scenario.curvature),
        },
        "vehicle": {
            "wheelbase_m": float(sim_config.wheelbase_m),
            "width_m": 1.8,
            "front_overhang_m": 0.9,
            "rear_overhang_m": 0.9,
            "max_steering_angle_rad": float(sim_config.max_steering_angle_rad),
        },
        "fault_meta": {
            "profile_id": bundle.fault_profile_id,
            "fault_types": fault_types,
            "signal_delay_s": signal_delay_s,
        },
        "palette": {
            "background": PALETTE.background,
            "surface": PALETTE.surface,
            "elevated": PALETTE.elevated_surface,
            "border": PALETTE.border,
            "text": PALETTE.text_primary,
            "muted": PALETTE.text_secondary,
            "candidate": PALETTE.candidate_amber,
            "baseline": PALETTE.baseline_titanium,
            "pass": PALETTE.status_pass,
            "review": PALETTE.status_review,
            "block": PALETTE.status_block,
            "asphalt": PALETTE.road_asphalt,
            "marking": PALETTE.road_marking,
        },
        "initial_mode": mode,
        "max_duration_s": max_duration_s,
        "road": road_geom,
        "baseline": baseline_traj,
        "candidate": candidate_traj,
    }


@lru_cache(maxsize=2)
def _load_asset_text(path_str: str) -> str:
    return Path(path_str).read_text(encoding="utf-8")


def render_viewport_3d_html(
    bundle: ScenarioExecutionBundle,
    *,
    initial_mode: str = "compare",
    sim_config: SimulationConfig = DEFAULT_CONFIG,
) -> str:
    """Build self-contained, offline-capable HTML for the 3D simulation viewport."""
    if not _THREE_JS_PATH.exists():
        raise FileNotFoundError(
            f"Local Three.js bundle not found at {_THREE_JS_PATH}. "
            "Place pinned three.min.js under dashboard/assets/."
        )
    if not _VIEWPORT_TEMPLATE_PATH.exists():
        raise FileNotFoundError(
            f"3D viewport template not found at {_VIEWPORT_TEMPLATE_PATH}."
        )

    payload = build_scene_3d_payload(
        bundle,
        initial_mode=initial_mode,
        sim_config=sim_config,
    )
    json_str = strict_json_dumps(payload, sanitize_non_finite=True)
    three_js_src = _load_asset_text(str(_THREE_JS_PATH)).replace("</", "<\\/")
    template = _load_asset_text(str(_VIEWPORT_TEMPLATE_PATH))

    return (
        template.replace("/*__THREE_JS_INLINE__*/", three_js_src)
        .replace("__TRUSTDRIVE_SCENE_JSON__", json_str)
    )


def render_3d_viewport(
    bundle: ScenarioExecutionBundle,
    *,
    initial_mode: str = "compare",
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    height: int = 580,
) -> None:
    """Render the telemetry-driven 3D WebGL viewport inside Streamlit."""
    html_doc = render_viewport_3d_html(
        bundle,
        initial_mode=initial_mode,
        sim_config=sim_config,
    )
    components.html(html_doc, height=height, scrolling=False)
