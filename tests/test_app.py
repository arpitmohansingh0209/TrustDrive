"""Integration smoke tests for app.py and dashboard/views.py using Streamlit AppTest."""

from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

from dashboard import service, views

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_boots_default_scenario_lab_s4():
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()

    assert not at.exception
    assert at.session_state["active_view"] == views.VIEW_SCENARIO_LAB
    assert at.session_state["executed_scenario_id"] == "S4"
    assert at.session_state["executed_fault_profile_id"] == "none"

    # Sidebar controls exist with expected options.
    assert list(at.sidebar.radio[0].options) == list(views.VIEW_OPTIONS)
    assert len(at.sidebar.selectbox[0].options) == len(service.SUPPORTED_SCENARIO_IDS)
    assert at.sidebar.selectbox[0].options[3].startswith("S4")
    assert list(at.sidebar.radio[1].options) == [
        service.CONTROLLER_DISPLAY_LABELS[m] for m in service.CONTROLLER_DISPLAY_MODES
    ]
    assert list(at.sidebar.selectbox[1].options) == [
        service.FAULT_PROFILE_LABELS[fid] for fid in service.FAULT_PROFILE_IDS
    ]

    # Top KPI strip (3 st.metric) + Observed Simulation Results KPIs (6 st.metric).
    assert len(at.metric) == 9
    assert len(at.error) == 0
    assert any("S4" in m.value for m in at.markdown)
    assert any("PASS" in m.value for m in at.markdown)


def test_pending_selection_banner_prevents_silent_stale_results():
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()

    # Change scenario without clicking Run Simulation.
    at.sidebar.selectbox[0].set_value("S6").run()
    assert not at.exception
    assert at.session_state["executed_scenario_id"] == "S4"
    assert any("Pending selection" in w.value for w in at.warning)

    # Click Run Simulation to execute S6.
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.session_state["executed_scenario_id"] == "S6"
    assert len(at.warning) == 0


def test_controller_display_switch_and_fault_profiles():
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()

    # Switch display mode to baseline without clicking Run Simulation.
    at.sidebar.radio[1].set_value("baseline").run()
    assert not at.exception
    assert len(at.warning) == 0

    # Run Missing Data on S4 -> triggers early termination & BLOCK_RELEASE.
    at.sidebar.selectbox[1].set_value("missing_data").run()
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.session_state["executed_fault_profile_id"] == "missing_data"
    assert any("BLOCK RELEASE" in m.value for m in at.markdown)


@pytest.mark.parametrize(
    ("fault_profile_id", "expected_badge"),
    [
        ("none", "RELEASE GATE: PASS"),
        ("sensor_bias", "RELEASE GATE: REVIEW_REQUIRED"),
        ("missing_data", "RELEASE GATE: BLOCK_RELEASE"),
        ("signal_delay", "RELEASE GATE: PASS"),
    ],
)
def test_suite_release_gate_view_all_fault_profiles(fault_profile_id, expected_badge):
    at = AppTest.from_file(APP_PATH, default_timeout=25)
    at.run()

    at.sidebar.radio[0].set_value(views.VIEW_SUITE_RELEASE).run()
    at.sidebar.selectbox[1].set_value(fault_profile_id).run()
    at.sidebar.button[0].click().run()

    assert not at.exception
    assert at.session_state["active_view"] == views.VIEW_SUITE_RELEASE
    assert any(expected_badge in m.value for m in at.markdown)


def test_suite_drill_down_to_scenario_lab():
    at = AppTest.from_file(APP_PATH, default_timeout=25)
    at.run()

    at.sidebar.radio[0].set_value(views.VIEW_SUITE_RELEASE).run()
    assert not at.exception

    # Select S6 in drill-down box and click "Open in 3D Lab".
    at.selectbox[0].set_value("S6").run()
    at.button[0].click().run()

    assert not at.exception
    assert at.session_state["active_view"] == views.VIEW_SCENARIO_LAB
    assert at.session_state["executed_scenario_id"] == "S6"
