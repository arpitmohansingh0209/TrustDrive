"""Configuration and validation helpers for Phase 9 controller comparison.

IMPORTANT: Tie tolerances and trade-off thresholds in :class:`ComparisonConfig`
are illustrative prototype settings for TrustDrive's 2D LKA comparison. They do
not represent automotive certification criteria or Phase 10 release gates.
"""

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any, Optional, Union

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
COMPARISON_SCHEMA_VERSION: int = 1


def require_bool(name: str, value: Any) -> bool:
    """Validate that ``value`` is strictly a boolean."""
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def require_non_empty_str(name: str, value: Any) -> str:
    """Validate that ``value`` is a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def require_finite_number(name: str, value: Any) -> float:
    """Validate that ``value`` is a finite real number (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return 0.0 if numeric == 0.0 else numeric


def require_non_negative_number(name: str, value: Any) -> float:
    """Validate that ``value`` is a non-negative finite number."""
    numeric = require_finite_number(name, value)
    if numeric < 0.0:
        raise ValueError(f"{name} must be >= 0, got {numeric}")
    return numeric


def require_optional_finite(name: str, value: Any) -> Optional[float]:
    """Validate an optional finite number (``None`` allowed)."""
    if value is None:
        return None
    return require_finite_number(name, value)


def require_optional_non_negative(name: str, value: Any) -> Optional[float]:
    """Validate an optional non-negative finite number (``None`` allowed)."""
    if value is None:
        return None
    return require_non_negative_number(name, value)


def require_unit_interval(name: str, value: Any) -> float:
    """Validate that ``value`` lies in ``[0.0, 1.0]``."""
    numeric = require_finite_number(name, value)
    if not 0.0 <= numeric <= 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {numeric}")
    return numeric


def require_optional_unit_interval(name: str, value: Any) -> Optional[float]:
    """Validate an optional float in ``[0.0, 1.0]`` (``None`` allowed)."""
    if value is None:
        return None
    return require_unit_interval(name, value)


def default_comparisons_dir() -> Path:
    """Return ``TrustDrive/data/comparisons``."""
    return _PROJECT_ROOT / "data" / "comparisons"


def _safe_name(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text)).strip("_")
    return cleaned or "unnamed"


def default_comparison_path(
    name: str,
    comparisons_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Return default JSON output path under ``data/comparisons/``."""
    cleaned = require_non_empty_str("name", name)
    folder = Path(comparisons_dir) if comparisons_dir is not None else default_comparisons_dir()
    return folder / f"{_safe_name(cleaned)}.json"


@dataclass(frozen=True)
class ComparisonConfig:
    """Configurable tolerances and guards for Baseline vs Candidate comparison.

    Attributes:
        risk_tie_tolerance: Absolute risk-score band (pts out of 100) within
            which two runs are treated as tied on ``R`` before tie-breaking.
        lateral_tie_tolerance_m: Absolute lateral-error tie tolerance (m).
        heading_tie_tolerance_rad: Absolute heading-error tie tolerance (rad).
        steering_rate_tie_tolerance_rps: Absolute RMS steering-rate tie
            tolerance (rad/s).
        fraction_tie_tolerance: Tie tolerance for normalized ``[0, 1]`` fractions
            (lane departure, warning zone, steering saturation, completion).
        tradeoff_rel_threshold: Minimum relative difference (e.g. ``0.05`` = 5%)
            above which a non-negligible regression/advantage is flagged as a
            trade-off (in addition to exceeding the metric's absolute tolerance).
        fail_closed_oracle: Whether unscorable runs (e.g., ``ERROR`` status)
            produce fail-closed ``BLOCK_RELEASE`` decisions (``True``) or
            raise Phase 7/8 exceptions (``False``).
        require_identical_conditions: Whether ``ControllerComparator`` enforces
            matching scenario geometry, fault-column presence, initial state,
            timestep, and equal completion duration (or matching controller
            limits in ``ComparisonRunner``).
    """

    risk_tie_tolerance: float = 0.5
    lateral_tie_tolerance_m: float = 0.005
    heading_tie_tolerance_rad: float = 0.001
    steering_rate_tie_tolerance_rps: float = 0.01
    fraction_tie_tolerance: float = 1e-4
    tradeoff_rel_threshold: float = 0.05
    fail_closed_oracle: bool = True
    require_identical_conditions: bool = True

    def __post_init__(self) -> None:
        risk_tol = require_non_negative_number("risk_tie_tolerance", self.risk_tie_tolerance)
        if risk_tol > 100.0:
            raise ValueError(f"risk_tie_tolerance must be <= 100.0, got {risk_tol}")
        lat_tol = require_non_negative_number(
            "lateral_tie_tolerance_m", self.lateral_tie_tolerance_m
        )
        head_tol = require_non_negative_number(
            "heading_tie_tolerance_rad", self.heading_tie_tolerance_rad
        )
        steer_tol = require_non_negative_number(
            "steering_rate_tie_tolerance_rps", self.steering_rate_tie_tolerance_rps
        )
        frac_tol = require_unit_interval(
            "fraction_tie_tolerance", self.fraction_tie_tolerance
        )
        rel_thresh = require_non_negative_number(
            "tradeoff_rel_threshold", self.tradeoff_rel_threshold
        )
        fail_closed = require_bool("fail_closed_oracle", self.fail_closed_oracle)
        strict_cond = require_bool(
            "require_identical_conditions", self.require_identical_conditions
        )

        object.__setattr__(self, "risk_tie_tolerance", risk_tol)
        object.__setattr__(self, "lateral_tie_tolerance_m", lat_tol)
        object.__setattr__(self, "heading_tie_tolerance_rad", head_tol)
        object.__setattr__(self, "steering_rate_tie_tolerance_rps", steer_tol)
        object.__setattr__(self, "fraction_tie_tolerance", frac_tol)
        object.__setattr__(self, "tradeoff_rel_threshold", rel_thresh)
        object.__setattr__(self, "fail_closed_oracle", fail_closed)
        object.__setattr__(self, "require_identical_conditions", strict_cond)

    def prototype_assumptions(self) -> tuple[str, ...]:
        """Return explicit descriptions of illustrative comparison assumptions."""
        return (
            "Phase 9 comparison tolerances and trade-off thresholds are illustrative prototype settings.",
            (
                "Relative controller performance (winner/tie/inconclusive) is evaluated separately from "
                "absolute Phase 8 Safety Oracle outcomes (PASS / REVIEW_REQUIRED / BLOCK_RELEASE)."
            ),
            (
                "Phase 9 performs pairwise controller comparison only and does not apply Phase 10 "
                "suite-level release gates or final release recommendations."
            ),
            (
                f"Tie tolerances: risk={self.risk_tie_tolerance:.3f} pts, "
                f"lateral={self.lateral_tie_tolerance_m:.4f} m, "
                f"heading={self.heading_tie_tolerance_rad:.4f} rad, "
                f"steering_rate={self.steering_rate_tie_tolerance_rps:.4f} rad/s; "
                f"tradeoff_rel_threshold={self.tradeoff_rel_threshold:.2%}."
            ),
        )


DEFAULT_COMPARISON_CONFIG = ComparisonConfig()
