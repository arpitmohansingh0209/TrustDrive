"""Configuration and validation helpers for Phase 10 batch release gates.

IMPORTANT: Phase 10 regression tolerances and coverage defaults are illustrative
prototype settings for TrustDrive's 2D LKA validation proof of concept. They
are NOT automotive safety standards or certification criteria, and can be
calibrated later from empirical simulation suites.
"""

from dataclasses import dataclass
import math
from pathlib import Path
import re
from typing import Any, Optional, Union

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
RELEASE_SCHEMA_VERSION: int = 1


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


def require_unit_interval(name: str, value: Any) -> float:
    """Validate that ``value`` lies in ``[0.0, 1.0]``."""
    numeric = require_finite_number(name, value)
    if not 0.0 <= numeric <= 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {numeric}")
    return numeric


def require_non_negative_int(name: str, value: Any) -> int:
    """Validate that ``value`` is a non-negative int (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value}")
    return value


def require_positive_int(name: str, value: Any) -> int:
    """Validate that ``value`` is a strictly positive int (excluding bool)."""
    val = require_non_negative_int(name, value)
    if val <= 0:
        raise ValueError(f"{name} must be > 0, got {val}")
    return val


def default_releases_dir() -> Path:
    """Return ``TrustDrive/data/releases``."""
    return _PROJECT_ROOT / "data" / "releases"


def _safe_name(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text)).strip("_")
    return cleaned or "unnamed"


def default_release_path(
    name: str,
    releases_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Return default JSON output path under ``data/releases/``."""
    cleaned = require_non_empty_str("name", name)
    folder = Path(releases_dir) if releases_dir is not None else default_releases_dir()
    return folder / f"{_safe_name(cleaned)}.json"


def _validate_review_block_pair(
    label: str,
    review_val: float,
    block_val: float,
    *,
    unit_interval: bool = False,
) -> tuple[float, float]:
    check = require_unit_interval if unit_interval else require_non_negative_number
    rev = check(f"{label}_review", review_val)
    blk = check(f"{label}_block", block_val)
    if rev >= blk:
        raise ValueError(f"{label} review threshold ({rev}) must be < block threshold ({blk})")
    return rev, blk


@dataclass(frozen=True)
class ReleaseGateConfig:
    """Configurable prototype thresholds for Phase 10 batch release gates.

    Absolute candidate safety gates first reuse Phase 8 ``SafetyOracleConfig``
    decisions and enforce candidate completeness, non-error status, and full
    completion. Relative regression thresholds flag meaningful Candidate
    degradations versus Baseline even when aggregate risk improves.

    Attributes:
        min_valid_scenarios: Minimum number of valid scenarios required for a
            non-blocking release evaluation (>= 1).
        min_coverage_ratio: Minimum fraction of expected scenarios with valid
            paired comparisons required for ``PASS`` (in ``[0, 1]``).
        block_below_coverage_ratio: Valid scenario coverage fraction below which
            release is blocked (``BLOCK_RELEASE``) due to insufficient evidence.
        block_on_missing_mandatory_scenarios: Whether missing expected mandatory
            scenarios trigger ``BLOCK_RELEASE`` (``True``) or ``REVIEW_REQUIRED``.
        block_on_duplicate_scenarios: Whether duplicate ``scenario_id`` entries
            in a batch trigger ``BLOCK_RELEASE`` (``True``) or ``REVIEW_REQUIRED``.
        require_baseline_evidence_for_pass: Whether an invalid/``ERROR`` Baseline
            run blocks unconditional ``PASS`` (triggers ``REVIEW_REQUIRED`` because
            regression evidence is inconclusive).
        require_exposure_invariance: Whether unequal ``Exposure E`` across
            comparable paired runs triggers ``REVIEW_REQUIRED``.
        max_risk_regression_review_pts: Positive ``R`` increase (pts out of 100)
            beyond which ``REVIEW_REQUIRED`` is triggered. Matches Phase 9
            ``risk_tie_tolerance = 0.5``.
        max_risk_regression_block_pts: Positive ``R`` increase triggering
            ``BLOCK_RELEASE``.
        max_factor_regression_review: Positive normalized factor (``S``, ``L``,
            ``P``) increase triggering ``REVIEW_REQUIRED``.
        max_factor_regression_block: Positive normalized factor increase
            triggering ``BLOCK_RELEASE``.
        max_lateral_regression_review_m: Lateral error increase or margin drop
            (m) triggering ``REVIEW_REQUIRED`` (applies to RMS, peak, final,
            post-fault lateral error, and lane/offroad margin drops).
        max_lateral_regression_block_m: Lateral regression (m) triggering
            ``BLOCK_RELEASE``.
        max_heading_regression_review_rad: Heading error increase (rad)
            triggering ``REVIEW_REQUIRED``.
        max_heading_regression_block_rad: Heading error increase (rad)
            triggering ``BLOCK_RELEASE``.
        max_steering_rate_regression_review_rps: RMS steering rate increase
            (rad/s) triggering ``REVIEW_REQUIRED``.
        max_steering_rate_regression_block_rps: RMS steering rate increase
            (rad/s) triggering ``BLOCK_RELEASE``.
        max_departure_regression_review: Lane-departure fraction increase
            triggering ``REVIEW_REQUIRED``.
        max_departure_regression_block: Lane-departure fraction increase
            triggering ``BLOCK_RELEASE``.
        max_saturation_regression_review: Steering-saturation fraction increase
            triggering ``REVIEW_REQUIRED``.
        max_saturation_regression_block: Steering-saturation fraction increase
            triggering ``BLOCK_RELEASE``.
        max_completion_regression_review: Completion-fraction drop (``base -
            cand``) triggering ``REVIEW_REQUIRED``.
        max_completion_regression_block: Completion-fraction drop triggering
            ``BLOCK_RELEASE``.
        exposure_invariance_tolerance: Tolerance on ``|factor_deltas['E']|``
            when ``exposure_comparable=True``.
    """

    # Scenario coverage & evidence sufficiency
    min_valid_scenarios: int = 1
    min_coverage_ratio: float = 1.0
    block_below_coverage_ratio: float = 0.5
    block_on_missing_mandatory_scenarios: bool = True
    block_on_duplicate_scenarios: bool = True
    require_baseline_evidence_for_pass: bool = True
    require_exposure_invariance: bool = True

    # Relative regression thresholds (Candidate vs Baseline)
    max_risk_regression_review_pts: float = 0.5
    max_risk_regression_block_pts: float = 5.0
    max_factor_regression_review: float = 0.02
    max_factor_regression_block: float = 0.10
    max_lateral_regression_review_m: float = 0.05
    max_lateral_regression_block_m: float = 0.25
    max_heading_regression_review_rad: float = 0.01
    max_heading_regression_block_rad: float = 0.05
    max_steering_rate_regression_review_rps: float = 0.02
    max_steering_rate_regression_block_rps: float = 0.10
    max_departure_regression_review: float = 0.01
    max_departure_regression_block: float = 0.05
    max_saturation_regression_review: float = 0.02
    max_saturation_regression_block: float = 0.10
    max_completion_regression_review: float = 0.01
    max_completion_regression_block: float = 0.10
    exposure_invariance_tolerance: float = 1e-6

    def __post_init__(self) -> None:
        min_valid = require_positive_int("min_valid_scenarios", self.min_valid_scenarios)
        min_cov = require_unit_interval("min_coverage_ratio", self.min_coverage_ratio)
        if min_cov == 0.0:
            raise ValueError("min_coverage_ratio must be > 0.0")
        blk_cov = require_unit_interval(
            "block_below_coverage_ratio", self.block_below_coverage_ratio
        )
        if blk_cov >= min_cov:
            raise ValueError(
                f"block_below_coverage_ratio ({blk_cov}) must be < min_coverage_ratio ({min_cov})"
            )

        blk_miss = require_bool(
            "block_on_missing_mandatory_scenarios",
            self.block_on_missing_mandatory_scenarios,
        )
        blk_dup = require_bool(
            "block_on_duplicate_scenarios", self.block_on_duplicate_scenarios
        )
        req_base = require_bool(
            "require_baseline_evidence_for_pass", self.require_baseline_evidence_for_pass
        )
        req_exp = require_bool(
            "require_exposure_invariance", self.require_exposure_invariance
        )

        r_rev, r_blk = _validate_review_block_pair(
            "max_risk_regression",
            self.max_risk_regression_review_pts,
            self.max_risk_regression_block_pts,
        )
        if r_blk > 100.0:
            raise ValueError(f"max_risk_regression_block_pts must be <= 100.0, got {r_blk}")

        f_rev, f_blk = _validate_review_block_pair(
            "max_factor_regression",
            self.max_factor_regression_review,
            self.max_factor_regression_block,
            unit_interval=True,
        )
        lat_rev, lat_blk = _validate_review_block_pair(
            "max_lateral_regression_m",
            self.max_lateral_regression_review_m,
            self.max_lateral_regression_block_m,
        )
        head_rev, head_blk = _validate_review_block_pair(
            "max_heading_regression_rad",
            self.max_heading_regression_review_rad,
            self.max_heading_regression_block_rad,
        )
        steer_rev, steer_blk = _validate_review_block_pair(
            "max_steering_rate_regression_rps",
            self.max_steering_rate_regression_review_rps,
            self.max_steering_rate_regression_block_rps,
        )
        dep_rev, dep_blk = _validate_review_block_pair(
            "max_departure_regression",
            self.max_departure_regression_review,
            self.max_departure_regression_block,
            unit_interval=True,
        )
        sat_rev, sat_blk = _validate_review_block_pair(
            "max_saturation_regression",
            self.max_saturation_regression_review,
            self.max_saturation_regression_block,
            unit_interval=True,
        )
        comp_rev, comp_blk = _validate_review_block_pair(
            "max_completion_regression",
            self.max_completion_regression_review,
            self.max_completion_regression_block,
            unit_interval=True,
        )
        exp_tol = require_non_negative_number(
            "exposure_invariance_tolerance", self.exposure_invariance_tolerance
        )

        object.__setattr__(self, "min_valid_scenarios", min_valid)
        object.__setattr__(self, "min_coverage_ratio", min_cov)
        object.__setattr__(self, "block_below_coverage_ratio", blk_cov)
        object.__setattr__(self, "block_on_missing_mandatory_scenarios", blk_miss)
        object.__setattr__(self, "block_on_duplicate_scenarios", blk_dup)
        object.__setattr__(self, "require_baseline_evidence_for_pass", req_base)
        object.__setattr__(self, "require_exposure_invariance", req_exp)
        object.__setattr__(self, "max_risk_regression_review_pts", r_rev)
        object.__setattr__(self, "max_risk_regression_block_pts", r_blk)
        object.__setattr__(self, "max_factor_regression_review", f_rev)
        object.__setattr__(self, "max_factor_regression_block", f_blk)
        object.__setattr__(self, "max_lateral_regression_review_m", lat_rev)
        object.__setattr__(self, "max_lateral_regression_block_m", lat_blk)
        object.__setattr__(self, "max_heading_regression_review_rad", head_rev)
        object.__setattr__(self, "max_heading_regression_block_rad", head_blk)
        object.__setattr__(self, "max_steering_rate_regression_review_rps", steer_rev)
        object.__setattr__(self, "max_steering_rate_regression_block_rps", steer_blk)
        object.__setattr__(self, "max_departure_regression_review", dep_rev)
        object.__setattr__(self, "max_departure_regression_block", dep_blk)
        object.__setattr__(self, "max_saturation_regression_review", sat_rev)
        object.__setattr__(self, "max_saturation_regression_block", sat_blk)
        object.__setattr__(self, "max_completion_regression_review", comp_rev)
        object.__setattr__(self, "max_completion_regression_block", comp_blk)
        object.__setattr__(self, "exposure_invariance_tolerance", exp_tol)

    def prototype_assumptions(self) -> tuple[str, ...]:
        """Return explicit descriptions of Phase 10 illustrative release defaults."""
        return (
            "Phase 10 release gate thresholds are illustrative prototype settings, not automotive certification criteria.",
            (
                "Absolute candidate safety gates reuse Phase 8 SafetyOracle decisions and require valid, "
                "completed, non-errored candidate telemetry regardless of baseline comparison wins."
            ),
            (
                f"Regression gates (Candidate vs Baseline): risk={self.max_risk_regression_review_pts:.2f}/{self.max_risk_regression_block_pts:.2f} pts, "
                f"factors={self.max_factor_regression_review:.3f}/{self.max_factor_regression_block:.3f}, "
                f"lateral={self.max_lateral_regression_review_m:.3f}/{self.max_lateral_regression_block_m:.3f} m, "
                f"heading={self.max_heading_regression_review_rad:.3f}/{self.max_heading_regression_block_rad:.3f} rad, "
                f"steering_rate={self.max_steering_rate_regression_review_rps:.3f}/{self.max_steering_rate_regression_block_rps:.3f} rad/s (review/block)."
            ),
            (
                f"Coverage gates: min_valid_scenarios={self.min_valid_scenarios}, "
                f"min_coverage_ratio={self.min_coverage_ratio:.2f}, "
                f"block_below_coverage_ratio={self.block_below_coverage_ratio:.2f}."
            ),
        )


DEFAULT_RELEASE_CONFIG = ReleaseGateConfig()
