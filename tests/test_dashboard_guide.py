"""Tests for Phase 11 Task 6 usability enhancements (guide, explanations, chart sizing)."""

import pytest
from streamlit.testing.v1 import AppTest

from dashboard import charts, guide, service
from scenarios.presets import PRESET_IDS, get_preset
from tests.test_app import APP_PATH


def test_scenario_guides_match_exact_preset_definitions():
    guides = guide.get_scenario_guides()
    assert tuple(g.scenario_id for g in guides) == PRESET_IDS

    for entry in guides:
        preset = get_preset(entry.scenario_id)
        assert entry.speed_mps == pytest.approx(preset.speed)
        assert entry.lane_width_m == pytest.approx(preset.lane_width)
        assert f"{preset.initial_lateral_position:+.2f} m" in entry.initial_state_summary
        assert f"{preset.initial_heading:+.2f} rad" in entry.initial_state_summary
        if preset.road_type == "straight":
            assert "Straight" in entry.road_geometry
        else:
            assert f"{preset.curvature:+.4f} 1/m" in entry.road_geometry


def test_fault_guides_match_fault_configs():
    guides = guide.get_fault_guides()
    assert tuple(g.profile_id for g in guides) == service.FAULT_PROFILE_IDS
    by_id = {g.profile_id: g for g in guides}

    assert "9 TELEMETRY_COLUMNS" in by_id["none"].telemetry_indicators
    assert "+0.35 m" in by_id["sensor_bias"].mechanism
    assert "fill_mode='nan'" in by_id["missing_data"].mechanism
    assert "0.10 s" in by_id["signal_delay"].mechanism
    assert "5 steps" in by_id["signal_delay"].mechanism


@pytest.mark.parametrize("scenario_id", PRESET_IDS)
def test_dynamic_explanation_across_all_scenarios_s1_to_s6(scenario_id):
    bundle = service.execute_scenario_bundle(scenario_id, "none")
    exp = guide.build_simulation_explanation(bundle, controller_mode="compare")

    assert scenario_id in exp.scenario_summary
    assert "Design expectation" in exp.expected_behavior
    assert "telemetry:" in exp.observed_behavior
    assert bundle.comparison.winner.value in exp.comparison_summary
    assert bundle.comparison.candidate.safety_decision.outcome.value in exp.oracle_summary
    assert "has not been evaluated" in exp.release_summary


@pytest.mark.parametrize("fault_profile_id", service.FAULT_PROFILE_IDS)
def test_dynamic_explanation_across_all_fault_profiles_with_suite(fault_profile_id):
    bundle = service.execute_scenario_bundle("S4", fault_profile_id)
    suite = service.evaluate_suite(fault_profile_id, use_cache=False)
    exp = guide.build_simulation_explanation(
        bundle,
        controller_mode="compare",
        suite_bundle=suite,
    )

    assert service.FAULT_PROFILE_LABELS[fault_profile_id] in exp.fault_summary
    assert suite.release_decision.outcome.value in exp.release_summary
    assert bundle.comparison.candidate.safety_decision.outcome.value in exp.oracle_summary


def test_improved_chart_dimensions_and_typography():
    bundle = service.execute_scenario_bundle("S4", "sensor_bias")
    for mode in service.CONTROLLER_DISPLAY_MODES:
        c1 = charts.build_lateral_error_chart(bundle, mode)
        c2 = charts.build_steering_heading_chart(bundle, mode)
        c3 = charts.build_risk_breakdown_chart(bundle, mode)

        d1 = c1.to_dict()
        d2 = c2.to_dict()
        d3 = c3.to_dict()

        assert d1["height"] >= 340
        assert d2["vconcat"][0]["height"] >= 200
        assert d2["vconcat"][1]["height"] >= 200
        assert d3["vconcat"][0]["height"] >= 140
        assert d3["vconcat"][1]["height"] >= 230
        assert d1["config"]["axis"]["labelFontSize"] >= 12
        assert d1["config"]["title"]["fontSize"] >= 15


def test_app_renders_explanation_and_guide_sections_cleanly():
    at = AppTest.from_file(APP_PATH, default_timeout=25)
    at.run()

    assert not at.exception
    md_text = "\n".join(m.value for m in at.markdown)
    assert "#### Simulation Explanation" in md_text
    assert "1. Scenario & Fault Overview" in md_text
    assert "2. Design Expectation" in md_text
    assert "3. Observed Simulation Results" in md_text
    assert "4. Baseline vs Candidate Comparison" in md_text
    assert "5. Safety Oracle Decision" in md_text
    assert "6. Suite Release Gate Decision" in md_text
    assert "Scenario & Fault Guide" in md_text
    assert "Analytical Telemetry & Risk Charts" in md_text

    # Mathematical Model expander exists and renders verified LaTeX equations.
    math_expanders = [e for e in at.expander if "Mathematical Model" in e.label]
    assert len(math_expanders) == 1
    assert len(at.get("latex")) == 6

    # Evaluate Suite Release Gate, then return to Scenario Lab and verify Release summary populates.
    at.sidebar.radio[0].set_value("Suite Release Gate").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Scenario Lab & 3D Replay").run()
    assert not at.exception
    md_after = "\n".join(m.value for m in at.markdown)
    assert "Suite Release Decision" in md_after
