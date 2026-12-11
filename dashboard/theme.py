"""Proving-Ground visual identity and styling helpers for TrustDrive Phase 11."""

from dataclasses import dataclass
import html
from typing import Any, Dict


@dataclass(frozen=True)
class ProvingGroundPalette:
    """High-contrast slate, motorsport-amber, and emerald automotive palette."""

    background: str = "#181C22"
    surface: str = "#222831"
    elevated_surface: str = "#2C3440"
    border: str = "#3D4756"
    text_primary: str = "#F5F7FA"
    text_secondary: str = "#B8C1CC"
    candidate_amber: str = "#FF9124"
    baseline_titanium: str = "#CBD5E1"
    status_pass: str = "#2ECC71"
    status_review: str = "#FACC15"
    status_block: str = "#F45B5B"
    road_asphalt: str = "#2D333B"
    road_marking: str = "#F3DFB0"


PALETTE = ProvingGroundPalette()

OUTCOME_COLORS: Dict[str, str] = {
    "PASS": PALETTE.status_pass,
    "REVIEW_REQUIRED": PALETTE.status_review,
    "BLOCK_RELEASE": PALETTE.status_block,
}

_OUTCOME_LABELS: Dict[str, str] = {
    "PASS": "PASS",
    "REVIEW_REQUIRED": "REVIEW REQUIRED",
    "BLOCK_RELEASE": "BLOCK RELEASE",
}


def _normalize_outcome_key(outcome: Any) -> str:
    raw = getattr(outcome, "value", outcome)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"outcome must be a non-empty string or Enum, got {outcome!r}")
    return raw.strip().upper()


def outcome_color(outcome: Any) -> str:
    """Return the semantic Proving-Ground hex color for PASS / REVIEW_REQUIRED / BLOCK_RELEASE."""
    key = _normalize_outcome_key(outcome)
    if key not in OUTCOME_COLORS:
        raise ValueError(
            f"Unsupported outcome {outcome!r}; expected one of {tuple(OUTCOME_COLORS)}"
        )
    return OUTCOME_COLORS[key]


def outcome_badge_html(outcome: Any, label: str = "") -> str:
    """Return minimal inline HTML badge for an Oracle or Release outcome."""
    key = _normalize_outcome_key(outcome)
    color = outcome_color(key)
    display_text = label.strip() if isinstance(label, str) and label.strip() else _OUTCOME_LABELS[key]
    safe_text = html.escape(display_text)
    return (
        f'<span style="display:inline-block;padding:0.2rem 0.6rem;'
        f'border-radius:4px;border:1px solid {color};'
        f'background-color:{PALETTE.elevated_surface};color:{color};'
        f'font-family:monospace;font-size:0.82rem;font-weight:600;'
        f'letter-spacing:0.04em;">{safe_text}</span>'
    )


def base_css() -> str:
    """Return restrained Proving-Ground CSS tokens for Streamlit layout elements."""
    return f"""
<style>
:root {{
    --td-bg: {PALETTE.background};
    --td-surface: {PALETTE.surface};
    --td-elevated: {PALETTE.elevated_surface};
    --td-border: {PALETTE.border};
    --td-text: {PALETTE.text_primary};
    --td-muted: {PALETTE.text_secondary};
    --td-amber: {PALETTE.candidate_amber};
    --td-titanium: {PALETTE.baseline_titanium};
    --td-pass: {PALETTE.status_pass};
    --td-review: {PALETTE.status_review};
    --td-block: {PALETTE.status_block};
}}
.stApp {{
    background-color: {PALETTE.background};
    color: {PALETTE.text_primary};
}}
[data-testid="stSidebar"] {{
    background-color: {PALETTE.surface};
    border-right: 1px solid {PALETTE.border};
}}
.td-card {{
    background-color: {PALETTE.surface};
    border: 1px solid {PALETTE.border};
    border-radius: 6px;
    padding: 0.85rem 1rem;
}}
[data-testid="stMetric"] {{
    background-color: {PALETTE.surface};
    border: 1px solid {PALETTE.border};
    border-radius: 6px;
    padding: 0.7rem 0.9rem;
}}
[data-testid="stMetricLabel"] {{
    color: {PALETTE.text_secondary};
}}
[data-testid="stMetricValue"] {{
    color: {PALETTE.text_primary};
    font-variant-numeric: tabular-nums;
}}
.td-metric-value {{
    font-variant-numeric: tabular-nums;
    font-family: monospace;
}}
</style>
""".strip()


def altair_theme_dict() -> Dict[str, Any]:
    """Return Vega-Lite / Altair theme dictionary aligned with the Proving-Ground palette."""
    return {
        "config": {
            "background": PALETTE.surface,
            "padding": {"left": 12, "right": 14, "top": 12, "bottom": 10},
            "view": {"stroke": PALETTE.border, "fill": PALETTE.surface},
            "axis": {
                "domainColor": PALETTE.border,
                "gridColor": PALETTE.border,
                "gridOpacity": 0.45,
                "labelColor": PALETTE.text_secondary,
                "titleColor": PALETTE.text_primary,
                "tickColor": PALETTE.border,
                "labelFontSize": 12,
                "titleFontSize": 13,
                "titlePadding": 10,
                "labelPadding": 6,
            },
            "legend": {
                "labelColor": PALETTE.text_primary,
                "titleColor": PALETTE.text_secondary,
                "labelFontSize": 12,
                "titleFontSize": 12,
                "symbolSize": 130,
                "padding": 6,
                "orient": "top",
            },
            "title": {
                "color": PALETTE.text_primary,
                "subtitleColor": PALETTE.text_secondary,
                "fontSize": 15,
                "subtitleFontSize": 12,
                "offset": 10,
                "anchor": "start",
            },
        }
    }
