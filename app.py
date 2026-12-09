"""TrustDrive dashboard entry point (Streamlit).

Run from the TrustDrive folder with:
    streamlit run app.py

Phase 1 only shows the project foundation (settings and data structures).
Simulation, validation and reporting pages arrive in later phases. Business
logic stays in the other packages; this file only displays things.
"""

import dataclasses

import streamlit as st

from utils.config import DEFAULT_CONFIG
from utils.data_models import ScenarioConfig

st.set_page_config(page_title="TrustDrive", page_icon="🚗", layout="centered")

st.title("TrustDrive")
st.caption("Risk-based virtual validation of software-defined vehicles "
           "(proof of concept, simplified 2D simulation, synthetic scenarios)")

st.info("Phase 1 – project foundation. The simulator, controller, fault "
        "injection and validation features are not implemented yet.")

st.subheader("Default simulation settings (illustrative)")
st.json(dataclasses.asdict(DEFAULT_CONFIG))
st.caption("Units: metres, seconds, m/s, radians.")

st.subheader("Example scenario structure")
example = ScenarioConfig(
    scenario_id="example_001",
    road_type="straight",
    speed=DEFAULT_CONFIG.default_speed_mps,
    lane_width=DEFAULT_CONFIG.lane_width_m,
)
st.json(example.to_dict())
