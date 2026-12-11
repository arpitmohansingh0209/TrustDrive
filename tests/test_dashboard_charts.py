"""Tests for Phase 11 Task 4 (analytical Altair charts and risk explainability)."""

import altair as alt
import pandas as pd
import pytest

from dashboard import charts, service
from utils.data_models import SimulationResult, SimulationStatus


def test_lateral_error_extraction_preserves_original_and_distinguishes_controllers():
    bundle = service.execute_scenario_bundle("S4", "none")
    base_copy = bundle.baseline_result.telemetry.copy(deep=True)
    cand_copy = bundle.candidate_result.telemetry.copy(deep=True)

    # Compare mode produces both Candidate and Baseline series.
    df_cmp = charts.extract_lateral_error_frame(bundle, "compare")
    assert set(df_cmp["controller"]) == {"Candidate LKA", "Baseline LKA"}
    assert set(df_cmp["series"]) == {"Candidate LKA (Physical)", "Baseline LKA (Physical)"}

    # Lateral error must match lateral_error_m, NOT world y_m (which reaches ~200 m on S4).
    assert df_cmp["lateral_error_m"].abs().max() < 1.0

    # Single-controller modes isolate only the requested controller.
    df_cand = charts.extract_lateral_error_frame(bundle, "candidate")
    assert set(df_cand["controller"]) == {"Candidate LKA"}
    df_base = charts.extract_lateral_error_frame(bundle, "baseline")
    assert set(df_base["controller"]) == {"Baseline LKA"}

    # Original telemetry DataFrames are never mutated.
    pd.testing.assert_frame_equal(bundle.baseline_result.telemetry, base_copy)
    pd.testing.assert_frame_equal(bundle.candidate_result.telemetry, cand_copy)


def test_faulted_missing_data_early_termination_preserves_nan_not_zero():
    bundle = service.execute_scenario_bundle("S4", "missing_data")
    df_lat = charts.extract_lateral_error_frame(bundle, "compare", include_observed=True)

    assert "Candidate LKA (Sensor Obs)" in set(df_lat["series"])
    obs_rows = df_lat[df_lat["series"] == "Candidate LKA (Sensor Obs)"]
    # Missing data NaN samples remain NaN (never silently replaced with 0.0).
    assert obs_rows["lateral_error_m"].isna().any()
    assert not (obs_rows.loc[obs_rows["sensor_valid"] == False, "lateral_error_m"] == 0.0).any()

    # Early-termination duration (< 30 s) and fault window are captured.
    assert df_lat["time_s"].max() < 30.0
    windows = charts.extract_fault_windows(bundle, "candidate")
    assert len(windows) == 1
    assert windows.iloc[0]["start_s"] == pytest.approx(2.0)

    # Chart serialization produces valid Altair JSON without NaN/Infinity tokens.
    chart_lat = charts.build_lateral_error_chart(bundle, "compare")
    assert isinstance(chart_lat, alt.TopLevelMixin)
    lat_json = chart_lat.to_json()
    assert "NaN" not in lat_json
    assert "Infinity" not in lat_json

    chart_sh = charts.build_steering_heading_chart(bundle, "compare")
    assert isinstance(chart_sh, alt.VConcatChart)
    sh_json = chart_sh.to_json()
    assert "NaN" not in sh_json


@pytest.mark.parametrize("mode", ["candidate", "baseline", "compare"])
def test_chart_creation_across_all_display_modes(mode):
    bundle = service.execute_scenario_bundle("S3", "sensor_bias")

    c1 = charts.build_lateral_error_chart(bundle, mode)
    c2 = charts.build_steering_heading_chart(bundle, mode)
    c3 = charts.build_risk_breakdown_chart(bundle, mode)

    for chart in (c1, c2, c3):
        assert isinstance(chart, alt.TopLevelMixin)
        spec = chart.to_dict()
        assert "config" in spec
        assert spec["config"]["background"] == "#16191D"


def test_risk_explainability_weights_sum_and_dominant_factor():
    # Clean S4: Exposure E is dominant for Candidate (low tracking error on demanding curve).
    clean_s4 = service.execute_scenario_bundle("S4", "none")
    clean_summaries = charts.build_risk_explainability_summary(clean_s4, "candidate")
    assert len(clean_summaries) == 1
    item = clean_summaries[0]
    assert item["available"] is True
    assert [f["weight"] for f in item["factors"]] == pytest.approx([0.40, 0.25, 0.15, 0.20])
    assert sum(f["weighted_contribution"] for f in item["factors"]) == pytest.approx(
        item["risk_score"]
    )
    assert item["dominant_factor"] == "E"
    assert sum(1 for f in item["factors"] if f["is_dominant"]) == 1

    # Faulted S4 (missing_data): Severity S dominates due to off-road termination.
    fault_s4 = service.execute_scenario_bundle("S4", "missing_data")
    df_risk = charts.extract_risk_breakdown_frame(fault_s4, "candidate")
    assert df_risk["weighted_contribution"].sum() == pytest.approx(
        fault_s4.comparison.candidate.risk_assessment.risk_score
    )
    dom_rows = df_risk[df_risk["is_dominant"]]
    assert len(dom_rows) == 1
    assert dom_rows.iloc[0]["factor"] == "S"
    assert dom_rows.iloc[0]["rationale"] == fault_s4.comparison.candidate.risk_assessment.severity.rationale
    assert "offroad_limit_m" in dom_rows.iloc[0]["raw_metrics_text"]


def test_empty_and_invalid_inputs():
    bundle = service.execute_scenario_bundle("S1", "none")

    with pytest.raises(TypeError):
        charts.build_lateral_error_chart("not_a_bundle")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        charts.build_steering_heading_chart(bundle, "unknown_mode")
    with pytest.raises(TypeError):
        charts.build_lateral_error_chart(bundle, sim_config="bad")  # type: ignore[arg-type]

    # Empty/ERROR telemetry renders graceful fallback charts rather than crashing.
    empty_res = SimulationResult(
        scenario_id="S1",
        controller_name="candidate_lka",
        telemetry=pd.DataFrame(columns=["time_s", "lateral_error_m"]),
        simulation_status=SimulationStatus.ERROR,
    )
    err_bundle = service.ScenarioExecutionBundle(
        scenario=bundle.scenario,
        fault_profile_id="none",
        fault_config=None,
        baseline_result=empty_res,
        candidate_result=empty_res,
        comparison=bundle.comparison,
        candidate_error="ValueError: failed",
    )
    c1 = charts.build_lateral_error_chart(err_bundle, "candidate")
    c2 = charts.build_steering_heading_chart(err_bundle, "candidate")
    assert isinstance(c1, alt.Chart)
    assert isinstance(c2, alt.Chart)
    assert "No valid" in c1.to_json()
    assert "No valid" in c2.to_json()
