"""Tests for Phase 11 Task 3 (offline telemetry-driven 3D viewport and geometry)."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from dashboard import scene_3d, service
from utils.data_models import SimulationResult, SimulationStatus


def _max_point_to_polyline_dist(points_xz, polyline_xz) -> float:
    pts = np.asarray(points_xz, dtype=float)
    cl = np.asarray(polyline_xz, dtype=float)
    dists = np.min(np.linalg.norm(pts[:, None, :] - cl[None, :, :], axis=2), axis=1)
    return float(np.max(dists))


def test_coordinate_mapping_conventions():
    # +x forward -> +X, +y left -> -Z, height -> +Y
    assert scene_3d.world_to_threejs(12.5, 3.0, 0.5) == (12.5, 0.5, -3.0)
    assert scene_3d.world_to_threejs(10.0, -2.5) == (10.0, 0.0, 2.5)
    assert scene_3d.world_heading_to_threejs_yaw(0.25) == 0.25


def test_s1_straight_road_geometry_and_payload():
    bundle = service.execute_scenario_bundle("S1", "none")
    payload = scene_3d.build_scene_3d_payload(bundle, initial_mode="compare")
    road = payload["road"]

    assert road["is_straight"] is True
    assert road["is_closed_loop"] is False
    assert road["curvature_1pm"] == 0.0
    assert road["lane_width_m"] == pytest.approx(3.5)
    assert all(pt[1] == pytest.approx(0.0) for pt in road["centreline_xz"])
    assert all(pt[1] == pytest.approx(-1.75) for pt in road["left_edge_xz"])
    assert all(pt[1] == pytest.approx(1.75) for pt in road["right_edge_xz"])

    cand = payload["candidate"]
    base = payload["baseline"]
    assert cand["sample_count"] == 1501
    assert base["sample_count"] == 1501
    assert cand["duration_s"] == pytest.approx(30.0)
    assert _max_point_to_polyline_dist(
        list(zip(cand["x"], cand["z"])), road["centreline_xz"]
    ) <= 1.0


def test_s4_positive_curvature_and_multi_circumference_alignment():
    bundle = service.execute_scenario_bundle("S4", "none")
    payload = scene_3d.build_scene_3d_payload(bundle)
    road = payload["road"]
    cand = payload["candidate"]
    base = payload["baseline"]

    circumference = 2.0 * math.pi * 100.0
    assert road["is_straight"] is False
    assert road["curvature_1pm"] == pytest.approx(0.010)
    assert road["circumference_m"] == pytest.approx(circumference)
    # S4 travels ~666.5 m > 628.32 m: arc_end_m is not truncated at 2*pi*R.
    assert road["traveled_arc_m"] > circumference
    assert road["arc_end_m"] > circumference
    assert road["is_closed_loop"] is True

    # Positive curvature (+k) turns LEFT (+y_world -> -Z in Three.js).
    assert min(cand["z"]) < -150.0
    assert max(cand["z"]) < 1.0

    # Every recorded point along the >1-lap trajectory remains aligned with the road.
    assert _max_point_to_polyline_dist(
        list(zip(cand["x"], cand["z"])), road["centreline_xz"]
    ) < 1.1
    assert _max_point_to_polyline_dist(
        list(zip(base["x"], base["z"])), road["centreline_xz"]
    ) < 1.1


def test_s6_negative_curvature_right_turn_geometry():
    bundle = service.execute_scenario_bundle("S6", "none")
    payload = scene_3d.build_scene_3d_payload(bundle)
    road = payload["road"]
    cand = payload["candidate"]

    assert road["is_straight"] is False
    assert road["curvature_1pm"] == pytest.approx(-0.010)
    assert road["is_closed_loop"] is False

    # Negative curvature (-k) turns RIGHT (-y_world -> +Z in Three.js).
    assert max(cand["z"]) > 150.0
    assert min(cand["z"]) > -1.0
    assert _max_point_to_polyline_dist(
        list(zip(cand["x"], cand["z"])), road["centreline_xz"]
    ) < 1.2


def test_early_termination_and_nan_inf_sanitization():
    bundle = service.execute_scenario_bundle("S4", "missing_data")
    payload = scene_3d.build_scene_3d_payload(bundle)
    cand = payload["candidate"]

    assert cand["terminated_early"] is True
    assert cand["simulation_status"] == SimulationStatus.TERMINATED_EARLY.value
    assert cand["duration_s"] < 30.0
    assert cand["terminal_xz"] == [cand["x"][-1], cand["z"][-1]]
    assert payload["fault_meta"]["profile_id"] == "missing_data"
    assert "missing_data" in payload["fault_meta"]["fault_types"]

    # NaN in MissingDataFault observed lateral error becomes None in payload and null in JSON.
    assert any(val is None for val in cand["obs_lat"])
    assert all(val is not None for val in cand["true_lat"])

    html_doc = scene_3d.render_viewport_3d_html(bundle, initial_mode="compare")
    data_line = html_doc.split("const DATA = ", 1)[1].splitlines()[0].rstrip(";")
    assert "NaN" not in data_line
    assert "Infinity" not in data_line
    parsed_in_html = json.loads(data_line)
    assert parsed_in_html["scenario"]["scenario_id"] == "S4"
    # Completely offline: no external CDN script references.
    assert "cdn.jsdelivr.net" not in html_doc
    assert "unpkg.com" not in html_doc
    assert "<script src=" not in html_doc


def test_missing_columns_and_error_telemetry_handled_gracefully():
    base_bundle = service.execute_scenario_bundle("S1", "none")

    # Simulate an ERROR result with minimal/incomplete DataFrame and non-finite entries.
    broken_df = pd.DataFrame(
        {
            "time_s": [0.0, float("inf")],
            "x_m": [0.0, float("nan")],
            "y_m": [0.0, 1.0],
        }
    )
    err_result = SimulationResult(
        scenario_id="S1",
        controller_name="candidate_lka",
        telemetry=broken_df,
        simulation_status=SimulationStatus.ERROR,
    )
    err_bundle = service.ScenarioExecutionBundle(
        scenario=base_bundle.scenario,
        fault_profile_id="none",
        fault_config=None,
        baseline_result=base_bundle.baseline_result,
        candidate_result=err_result,
        comparison=base_bundle.comparison,
        candidate_error="ValueError: non-finite steering",
    )

    payload = scene_3d.build_scene_3d_payload(err_bundle)
    cand = payload["candidate"]
    assert cand["is_error"] is True
    assert cand["error_reason"] == "ValueError: non-finite steering"
    assert cand["t"][1] is None
    assert cand["x"][1] is None
    # Missing columns default cleanly without raising.
    assert cand["steer"] == [None, None]
    assert cand["valid"] == [True, True]
    assert cand["fault"] == [False, False]

    serialized = service.strict_json_dumps(payload, sanitize_non_finite=True)
    parsed = json.loads(serialized)
    assert parsed["candidate"]["is_error"] is True
