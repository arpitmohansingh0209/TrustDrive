"""TrustDrive interactive validation dashboard (Phase 11).

Run from the TrustDrive folder with:
    streamlit run app.py

This file is a thin UI shell over ``dashboard/`` and Phase 1-10 packages.
All simulation, risk, Safety Oracle, comparison, and release-gate logic
remains strictly inside the core packages.
"""

from typing import Optional

import streamlit as st

from dashboard import service, theme, views
from scenarios.presets import PRESET_NAMES
from utils.config import DEFAULT_CONFIG


def _init_state() -> None:
    defaults = {
        "active_view": views.VIEW_SCENARIO_LAB,
        "sidebar_scenario_id": service.DEFAULT_SCENARIO_ID,
        "sidebar_controller_mode": "compare",
        "sidebar_fault_profile_id": "none",
        "executed_scenario_id": service.DEFAULT_SCENARIO_ID,
        "executed_fault_profile_id": "none",
        "suite_cache_fault_id": None,
        "suite_bundle": None,
        "pending_inspect_scenario": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val

    # Apply any drill-down request before instantiating sidebar widgets.
    pending_sc: Optional[str] = st.session_state.get("pending_inspect_scenario")
    if pending_sc is not None:
        st.session_state["pending_inspect_scenario"] = None
        st.session_state["sidebar_scenario_id"] = pending_sc
        st.session_state["executed_scenario_id"] = pending_sc
        st.session_state["active_view"] = views.VIEW_SCENARIO_LAB


def _request_scenario_inspect(scenario_id: str) -> None:
    st.session_state["pending_inspect_scenario"] = service.validate_scenario_id(scenario_id)


def main() -> None:
    st.set_page_config(
        page_title="TrustDrive | LKA Validation",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(theme.base_css(), unsafe_allow_html=True)
    _init_state()

    with st.sidebar:
        st.markdown("## TrustDrive")
        st.caption("Risk-Based SIL Validation · LKA Prototype")
        st.divider()

        active_view = st.radio(
            "Workspace",
            options=list(views.VIEW_OPTIONS),
            key="active_view",
        )

        st.divider()
        scenario_options = list(service.SUPPORTED_SCENARIO_IDS)
        selected_scenario = st.selectbox(
            "Scenario (S1–S6)",
            options=scenario_options,
            format_func=lambda sid: f"{sid} — {PRESET_NAMES.get(sid, sid)}",
            key="sidebar_scenario_id",
        )

        controller_mode = st.radio(
            "Controller Display",
            options=list(service.CONTROLLER_DISPLAY_MODES),
            format_func=lambda m: service.CONTROLLER_DISPLAY_LABELS[m],
            key="sidebar_controller_mode",
        )

        fault_profile = st.selectbox(
            "Fault Profile",
            options=list(service.FAULT_PROFILE_IDS),
            format_func=lambda fid: service.FAULT_PROFILE_LABELS[fid],
            key="sidebar_fault_profile_id",
        )

        run_clicked = st.button(
            "Run Simulation",
            type="primary",
            width="stretch",
            key="btn_run_simulation",
        )

        st.divider()
        st.caption(
            "Simplified 2D SIL proof of concept with illustrative prototype thresholds "
            "(not certified automotive validation)."
        )

    if run_clicked:
        st.session_state["executed_scenario_id"] = selected_scenario
        st.session_state["executed_fault_profile_id"] = fault_profile
        if st.session_state.get("suite_cache_fault_id") != fault_profile:
            st.session_state["suite_bundle"] = None
            st.session_state["suite_cache_fault_id"] = None

    exec_scenario = st.session_state["executed_scenario_id"]
    exec_fault = st.session_state["executed_fault_profile_id"]

    # Header bar
    st.markdown(
        f"<div style='display:flex;justify-content:space-between;align-items:baseline;"
        f"border-bottom:1px solid {theme.PALETTE.border};padding-bottom:0.5rem;margin-bottom:0.9rem;'>"
        f"<span style='font-size:1.35rem;font-weight:700;color:{theme.PALETTE.text_primary};'>"
        f"TrustDrive Validation Console</span>"
        f"<span style='font-size:0.82rem;color:{theme.PALETTE.text_secondary};font-family:monospace;'>"
        f"Active Run: {exec_scenario} · Fault: {service.FAULT_PROFILE_LABELS[exec_fault]}"
        f"</span></div>",
        unsafe_allow_html=True,
    )

    try:
        if active_view == views.VIEW_SCENARIO_LAB:
            if (selected_scenario, fault_profile) != (exec_scenario, exec_fault):
                st.warning(
                    f"Displayed results reflect **{exec_scenario}** "
                    f"({service.FAULT_PROFILE_LABELS[exec_fault]}). "
                    f"Pending selection: **{selected_scenario}** "
                    f"({service.FAULT_PROFILE_LABELS[fault_profile]}) — click **Run Simulation** to update."
                )
            with st.spinner(f"Executing {exec_scenario} ({service.FAULT_PROFILE_LABELS[exec_fault]})..."):
                bundle = service.get_scenario_bundle(
                    exec_scenario,
                    exec_fault,
                    sim_config=DEFAULT_CONFIG,
                )
            matching_suite = (
                st.session_state.get("suite_bundle")
                if st.session_state.get("suite_cache_fault_id") == exec_fault
                else None
            )
            views.render_scenario_lab(
                bundle,
                controller_mode,
                sim_config=DEFAULT_CONFIG,
                suite_bundle=matching_suite,
            )
        else:
            if fault_profile != exec_fault:
                st.warning(
                    f"Displayed suite gate reflects fault profile **{service.FAULT_PROFILE_LABELS[exec_fault]}**. "
                    f"Pending selection: **{service.FAULT_PROFILE_LABELS[fault_profile]}** — click **Run Simulation** to update."
                )
            suite_bundle = st.session_state.get("suite_bundle")
            if suite_bundle is None or st.session_state.get("suite_cache_fault_id") != exec_fault:
                with st.spinner(f"Evaluating S1–S6 suite ({service.FAULT_PROFILE_LABELS[exec_fault]})..."):
                    suite_bundle = service.evaluate_suite(
                        exec_fault,
                        sim_config=DEFAULT_CONFIG,
                        use_cache=True,
                    )
                st.session_state["suite_bundle"] = suite_bundle
                st.session_state["suite_cache_fault_id"] = exec_fault

            views.render_suite_release_gate(
                suite_bundle,
                on_inspect_scenario=_request_scenario_inspect,
            )
    except Exception as exc:  # pragma: no cover - defensive UI boundary
        st.error(f"Dashboard execution error: {exc}")


if __name__ == "__main__":
    main()
