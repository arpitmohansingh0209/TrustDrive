"""TrustDrive Phase 11 dashboard package (UI theme and service integration).

This package is strictly an upper-level UI and orchestration layer over
Phases 1-10. Core simulation, controller, scenario, fault, analysis, validation,
comparison, and release packages never import ``dashboard`` or ``streamlit``.
"""

from dashboard.theme import (
    OUTCOME_COLORS,
    PALETTE,
    ProvingGroundPalette,
    base_css,
    outcome_badge_html,
    outcome_color,
)

__all__ = [
    "OUTCOME_COLORS",
    "PALETTE",
    "ProvingGroundPalette",
    "base_css",
    "outcome_badge_html",
    "outcome_color",
]
