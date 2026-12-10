"""Configuration and illustrative prototype thresholds for Phase 8 Safety Oracle.

IMPORTANT: All thresholds and gating rules defined in :class:`SafetyOracleConfig`
are ILLUSTRATIVE PROTOTYPE DEFAULTS for TrustDrive's simplified 2D simulation.
They are NOT automotive safety standards and do not constitute certification.
"""

from dataclasses import dataclass
from typing import Any, Tuple

from analysis.risk_config import (
    require_finite_number,
    require_non_negative_number,
    require_unit_interval,
)


def _require_bool(name: str, value: Any) -> bool:
    """Validate that ``value`` is strictly a boolean."""
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def _require_risk_score_threshold(name: str, value: Any) -> float:
    """Validate that a risk-score threshold lies in [0.0, 100.0]."""
    numeric = require_finite_number(name, value)
    if not 0.0 <= numeric <= 100.0:
        raise ValueError(f"{name} must be in [0.0, 100.0], got {numeric}")
    return 0.0 if numeric == 0.0 else numeric


@dataclass(frozen=True)
class SafetyOracleConfig:
    """Configurable decision thresholds and gating rules for the Safety Oracle.

    All thresholds use half-open comparison semantics:
    * Risk score ``R``: ``R < pass_max_risk_score`` (pass band),
      ``pass_max_risk_score <= R < block_min_risk_score`` (review band),
      ``R >= block_min_risk_score`` (block band).
    * Individual risk factors ``S``, ``L``, ``P``: ``< review_min_*`` (pass),
      ``review_min_* <= score < block_min_*`` (review), ``>= block_min_*`` (block).
    * Lane departure fraction: ``<= max_pass_departure_fraction`` (pass),
      ``> max_pass_departure_fraction`` and ``< block_min_departure_fraction`` (review),
      ``>= block_min_departure_fraction`` (block).

    Attributes:
        pass_max_risk_score: Exclusive upper bound on ``R`` for unconditional pass.
        block_min_risk_score: Inclusive lower bound on ``R`` that blocks release.
        review_min_severity: Inclusive lower bound on Severity ``S`` for review.
        block_min_severity: Inclusive lower bound on Severity ``S`` that blocks release.
        review_min_likelihood: Inclusive lower bound on Likelihood ``L`` for review.
        block_min_likelihood: Inclusive lower bound on Likelihood ``L`` that blocks release.
        review_min_propagation: Inclusive lower bound on Propagation ``P`` for review.
        block_min_propagation: Inclusive lower bound on Propagation ``P`` that blocks release.
        max_pass_departure_fraction: Maximum lane-departure time fraction allowed for pass.
        block_min_departure_fraction: Inclusive lane-departure time fraction that blocks release.
        block_on_terminated_early: Whether ``SimulationStatus.TERMINATED_EARLY`` blocks release.
        min_samples: Minimum telemetry sample count required in ``TelemetrySummary``.
        min_pass_duration_s: Minimum simulated duration (s) required for unconditional pass
            on completed runs.
        require_curvature_available_for_pass: Whether unmeasured curvature fallback
            (``curvature_available == 0.0``) prevents unconditional pass.
        require_scenario_config_for_pass: Whether ``used_scenario_config=False`` prevents
            unconditional pass.
    """

    pass_max_risk_score: float = 25.0
    block_min_risk_score: float = 60.0

    review_min_severity: float = 0.35
    block_min_severity: float = 0.70

    review_min_likelihood: float = 0.25
    block_min_likelihood: float = 0.60

    review_min_propagation: float = 0.25
    block_min_propagation: float = 0.60

    max_pass_departure_fraction: float = 0.0
    block_min_departure_fraction: float = 0.10

    block_on_terminated_early: bool = True

    min_samples: int = 2
    min_pass_duration_s: float = 1.0
    require_curvature_available_for_pass: bool = True
    require_scenario_config_for_pass: bool = False

    def __post_init__(self) -> None:
        pass_max_r = _require_risk_score_threshold(
            "pass_max_risk_score", self.pass_max_risk_score
        )
        block_min_r = _require_risk_score_threshold(
            "block_min_risk_score", self.block_min_risk_score
        )
        if pass_max_r >= block_min_r:
            raise ValueError(
                f"pass_max_risk_score ({pass_max_r}) must be < block_min_risk_score ({block_min_r})"
            )

        rev_s = require_unit_interval("review_min_severity", self.review_min_severity)
        blk_s = require_unit_interval("block_min_severity", self.block_min_severity)
        if rev_s >= blk_s:
            raise ValueError(
                f"review_min_severity ({rev_s}) must be < block_min_severity ({blk_s})"
            )

        rev_l = require_unit_interval("review_min_likelihood", self.review_min_likelihood)
        blk_l = require_unit_interval("block_min_likelihood", self.block_min_likelihood)
        if rev_l >= blk_l:
            raise ValueError(
                f"review_min_likelihood ({rev_l}) must be < block_min_likelihood ({blk_l})"
            )

        rev_p = require_unit_interval("review_min_propagation", self.review_min_propagation)
        blk_p = require_unit_interval("block_min_propagation", self.block_min_propagation)
        if rev_p >= blk_p:
            raise ValueError(
                f"review_min_propagation ({rev_p}) must be < block_min_propagation ({blk_p})"
            )

        pass_dep = require_unit_interval(
            "max_pass_departure_fraction", self.max_pass_departure_fraction
        )
        blk_dep = require_unit_interval(
            "block_min_departure_fraction", self.block_min_departure_fraction
        )
        if pass_dep >= blk_dep:
            raise ValueError(
                f"max_pass_departure_fraction ({pass_dep}) must be < "
                f"block_min_departure_fraction ({blk_dep})"
            )

        block_early = _require_bool(
            "block_on_terminated_early", self.block_on_terminated_early
        )

        if isinstance(self.min_samples, bool) or not isinstance(self.min_samples, int):
            raise TypeError(
                f"min_samples must be an int, got {type(self.min_samples).__name__}"
            )
        if self.min_samples < 2:
            raise ValueError(f"min_samples must be >= 2, got {self.min_samples}")

        min_dur = require_non_negative_number(
            "min_pass_duration_s", self.min_pass_duration_s
        )
        req_curv = _require_bool(
            "require_curvature_available_for_pass",
            self.require_curvature_available_for_pass,
        )
        req_sc = _require_bool(
            "require_scenario_config_for_pass",
            self.require_scenario_config_for_pass,
        )

        object.__setattr__(self, "pass_max_risk_score", pass_max_r)
        object.__setattr__(self, "block_min_risk_score", block_min_r)
        object.__setattr__(self, "review_min_severity", rev_s)
        object.__setattr__(self, "block_min_severity", blk_s)
        object.__setattr__(self, "review_min_likelihood", rev_l)
        object.__setattr__(self, "block_min_likelihood", blk_l)
        object.__setattr__(self, "review_min_propagation", rev_p)
        object.__setattr__(self, "block_min_propagation", blk_p)
        object.__setattr__(self, "max_pass_departure_fraction", pass_dep)
        object.__setattr__(self, "block_min_departure_fraction", blk_dep)
        object.__setattr__(self, "block_on_terminated_early", block_early)
        object.__setattr__(self, "min_pass_duration_s", min_dur)
        object.__setattr__(self, "require_curvature_available_for_pass", req_curv)
        object.__setattr__(self, "require_scenario_config_for_pass", req_sc)

    def prototype_assumptions(self) -> Tuple[str, ...]:
        """Return explicit descriptions of illustrative Safety Oracle rules."""
        return (
            "Safety Oracle thresholds and gating rules are illustrative prototype defaults, "
            "not validated automotive safety limits or certification criteria.",
            (
                f"Master risk gates: PASS when R < {self.pass_max_risk_score:.1f}, "
                f"REVIEW_REQUIRED when {self.pass_max_risk_score:.1f} <= R < {self.block_min_risk_score:.1f}, "
                f"BLOCK_RELEASE when R >= {self.block_min_risk_score:.1f}."
            ),
            (
                f"Factor gates: S review>={self.review_min_severity:.2f}/block>={self.block_min_severity:.2f}, "
                f"L review>={self.review_min_likelihood:.2f}/block>={self.block_min_likelihood:.2f}, "
                f"P review>={self.review_min_propagation:.2f}/block>={self.block_min_propagation:.2f}; "
                "Exposure E is not gated independently so scenario difficulty alone does not fail clean tracking."
            ),
            (
                f"Departure and completeness gates: lane departure > {self.max_pass_departure_fraction:.2f} "
                f"(review) or >= {self.block_min_departure_fraction:.2f} (block); "
                f"block_on_terminated_early={self.block_on_terminated_early}; "
                f"min_pass_duration_s={self.min_pass_duration_s:.2f} s; "
                f"require_curvature_available_for_pass={self.require_curvature_available_for_pass}."
            ),
        )


DEFAULT_ORACLE_CONFIG = SafetyOracleConfig()
