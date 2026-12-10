"""Configuration, weights, and prototype assumptions for the Phase 7 Risk Engine.

Master formula (fixed):
    R = 100 * (0.40 * S + 0.25 * L + 0.15 * E + 0.20 * P)

where S (Severity), L (Likelihood), E (Exposure), and P (Propagation) are each
normalized deterministically into [0.0, 1.0] before applying the fixed weights.

IMPORTANT: All thresholds, reference scales, and sub-factor weights defined in
:class:`RiskEngineConfig` are ILLUSTRATIVE PROTOTYPE ASSUMPTIONS for the
TrustDrive proof of concept. They are NOT automotive safety standards.
"""

from dataclasses import dataclass
import math
from typing import Any, Tuple

# Master formula weights (immutable constants; sum == 1.0).
WEIGHT_SEVERITY: float = 0.40
WEIGHT_LIKELIHOOD: float = 0.25
WEIGHT_EXPOSURE: float = 0.15
WEIGHT_PROPAGATION: float = 0.20
RISK_SCORE_SCALE: float = 100.0
MASTER_FORMULA_STR: str = "R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)"

# Standard telemetry columns expected by the Risk Engine (aligned with
# simulator.telemetry.TELEMETRY_COLUMNS without importing simulator).
REQUIRED_TELEMETRY_COLUMNS: Tuple[str, ...] = (
    "time_s",
    "x_m",
    "y_m",
    "heading_rad",
    "speed_mps",
    "lateral_error_m",
    "heading_error_rad",
    "sensor_valid",
    "steering_angle_rad",
)

_WEIGHT_SUM_TOLERANCE: float = 1e-9


def require_finite_number(name: str, value: Any) -> float:
    """Validate that ``value`` is a finite real number (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return 0.0 if numeric == 0.0 else numeric


def require_positive_number(name: str, value: Any) -> float:
    """Validate that ``value`` is a strictly positive finite number."""
    numeric = require_finite_number(name, value)
    if numeric <= 0.0:
        raise ValueError(f"{name} must be > 0, got {numeric}")
    return numeric


def require_non_negative_number(name: str, value: Any) -> float:
    """Validate that ``value`` is a non-negative finite number."""
    numeric = require_finite_number(name, value)
    if numeric < 0.0:
        raise ValueError(f"{name} must be >= 0, got {numeric}")
    return numeric


def require_unit_interval(name: str, value: Any) -> float:
    """Validate that ``value`` lies within [0.0, 1.0]."""
    numeric = require_finite_number(name, value)
    if not 0.0 <= numeric <= 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {numeric}")
    return numeric


def _require_weight_sum(label: str, weights: Tuple[float, ...]) -> None:
    total = sum(weights)
    if abs(total - 1.0) > _WEIGHT_SUM_TOLERANCE:
        raise ValueError(f"{label} weights must sum to 1.0, got {total:.12g}")


def clamp01(value: float) -> float:
    """Clamp a finite float into [0.0, 1.0]."""
    clamped = max(0.0, min(1.0, float(value)))
    return 0.0 if clamped == 0.0 else clamped


@dataclass(frozen=True)
class RiskEngineConfig:
    """Configurable prototype parameters for S, L, E, and P normalization.

    All default values below are illustrative proof-of-concept settings aligned
    with TrustDrive's SI simulator units (metres, seconds, m/s, radians, 1/m)
    and Phase 5 scenario ranges. They are NOT derived from automotive safety
    standards.

    Attributes:
        min_samples: Minimum telemetry rows required to evaluate risk (>= 2 so
            at least one simulation step and positive time span exist).
        severity_lane_boundary_score: Normalized lateral severity score at the
            exact lane boundary (``|e_lat| == lane_width / 2``).
        severity_heading_ref_rad: Reference peak heading error (rad) mapped to
            normalized heading severity ``1.0``.
        severity_lateral_weight: Sub-weight of lateral excursion inside Severity.
        severity_heading_weight: Sub-weight of heading divergence inside Severity.
        severity_speed_ref_mps: Reference speed (m/s) for kinetic consequence scaling.
        severity_speed_base_factor: Minimum speed multiplier at ``speed == 0``;
            the remaining ``(1 - base)`` scales linearly up to ``severity_speed_ref_mps``.
        severity_offroad_floor: Minimum Severity when ``TERMINATED_EARLY`` occurs.
        likelihood_warning_lane_ratio: Fraction of half-lane width treated as
            elevated lateral-error warning threshold.
        likelihood_heading_warning_rad: Heading-error warning threshold (rad).
        likelihood_steering_saturation_ratio: Fraction of ``max_steering_angle_rad``
            above which steering is treated as near-saturated.
        likelihood_warning_weight: Sub-weight of warning-zone time fraction in L.
        likelihood_departure_weight: Sub-weight of lane-departure time fraction in L.
        likelihood_rms_weight: Sub-weight of RMS lateral-error ratio in L.
        likelihood_control_pressure_weight: Sub-weight of heading-warning and
            steering-saturation pressure in L.
        likelihood_offroad_floor: Minimum Likelihood when ``TERMINATED_EARLY`` occurs.
        exposure_speed_ref_mps: Reference speed (m/s) mapped to speed exposure ``1.0``.
        exposure_curvature_ref_1pm: Reference curvature magnitude (1/m) mapped to
            curvature exposure ``1.0``.
        exposure_lane_width_min_m: Lane width (m) at which narrowness exposure
            saturates at ``1.0``.
        exposure_lane_width_max_m: Lane width (m) at which narrowness exposure
            equals ``0.0``.
        exposure_speed_weight: Sub-weight of speed demand in E.
        exposure_curvature_weight: Sub-weight of road curvature demand in E.
        exposure_narrowness_weight: Sub-weight of lane narrowness in E.
        propagation_steering_rate_ref_rps: Reference RMS steering rate (rad/s)
            mapped to control-instability propagation ``1.0``.
        propagation_heading_discrepancy_ref_rad: Reference heading sensor-vs-truth
            discrepancy (rad) mapped to heading discrepancy ``1.0``.
        propagation_lateral_discrepancy_weight: Sub-weight of lateral sensor
            discrepancy inside combined propagation sensor discrepancy.
        propagation_heading_discrepancy_weight: Sub-weight of heading sensor
            discrepancy inside combined propagation sensor discrepancy.
        propagation_fault_presence_weight: Sub-weight of active-fault /
            invalid-sensor duration fraction in P.
        propagation_amplification_weight: Sub-weight of physical lateral error
            amplification (growth beyond initial or pre-fault state) in P.
        propagation_sensor_discrepancy_weight: Sub-weight of sensor corruption /
            observation-vs-truth discrepancy in P.
        propagation_control_instability_weight: Sub-weight of steering-rate
            oscillation in P.
    """

    min_samples: int = 2

    # Severity (S) prototype parameters
    severity_lane_boundary_score: float = 0.60
    severity_heading_ref_rad: float = 0.35
    severity_lateral_weight: float = 0.75
    severity_heading_weight: float = 0.25
    severity_speed_ref_mps: float = 30.0
    severity_speed_base_factor: float = 0.70
    severity_offroad_floor: float = 0.85

    # Likelihood (L) prototype parameters
    likelihood_warning_lane_ratio: float = 0.50
    likelihood_heading_warning_rad: float = 0.10
    likelihood_steering_saturation_ratio: float = 0.95
    likelihood_warning_weight: float = 0.30
    likelihood_departure_weight: float = 0.30
    likelihood_rms_weight: float = 0.25
    likelihood_control_pressure_weight: float = 0.15
    likelihood_offroad_floor: float = 0.85

    # Exposure (E) prototype parameters
    exposure_speed_ref_mps: float = 30.0
    exposure_curvature_ref_1pm: float = 0.010
    exposure_lane_width_min_m: float = 2.5
    exposure_lane_width_max_m: float = 3.7
    exposure_speed_weight: float = 0.45
    exposure_curvature_weight: float = 0.35
    exposure_narrowness_weight: float = 0.20

    # Propagation (P) prototype parameters
    propagation_steering_rate_ref_rps: float = 1.0
    propagation_heading_discrepancy_ref_rad: float = 0.15
    propagation_lateral_discrepancy_weight: float = 0.60
    propagation_heading_discrepancy_weight: float = 0.40
    propagation_fault_presence_weight: float = 0.30
    propagation_amplification_weight: float = 0.35
    propagation_sensor_discrepancy_weight: float = 0.20
    propagation_control_instability_weight: float = 0.15

    def __post_init__(self) -> None:
        if isinstance(self.min_samples, bool) or not isinstance(self.min_samples, int):
            raise TypeError(f"min_samples must be an int, got {type(self.min_samples).__name__}")
        if self.min_samples < 2:
            raise ValueError(f"min_samples must be >= 2, got {self.min_samples}")

        s_boundary = require_unit_interval(
            "severity_lane_boundary_score", self.severity_lane_boundary_score
        )
        s_head_ref = require_positive_number(
            "severity_heading_ref_rad", self.severity_heading_ref_rad
        )
        s_lat_w = require_unit_interval("severity_lateral_weight", self.severity_lateral_weight)
        s_head_w = require_unit_interval("severity_heading_weight", self.severity_heading_weight)
        _require_weight_sum("Severity", (s_lat_w, s_head_w))
        s_speed_ref = require_positive_number(
            "severity_speed_ref_mps", self.severity_speed_ref_mps
        )
        s_speed_base = require_unit_interval(
            "severity_speed_base_factor", self.severity_speed_base_factor
        )
        s_offroad_floor = require_unit_interval(
            "severity_offroad_floor", self.severity_offroad_floor
        )

        l_warn_ratio = require_unit_interval(
            "likelihood_warning_lane_ratio", self.likelihood_warning_lane_ratio
        )
        if l_warn_ratio <= 0.0:
            raise ValueError("likelihood_warning_lane_ratio must be > 0")
        l_head_warn = require_positive_number(
            "likelihood_heading_warning_rad", self.likelihood_heading_warning_rad
        )
        l_steer_sat = require_unit_interval(
            "likelihood_steering_saturation_ratio", self.likelihood_steering_saturation_ratio
        )
        if l_steer_sat <= 0.0:
            raise ValueError("likelihood_steering_saturation_ratio must be > 0")
        l_warn_w = require_unit_interval("likelihood_warning_weight", self.likelihood_warning_weight)
        l_dep_w = require_unit_interval(
            "likelihood_departure_weight", self.likelihood_departure_weight
        )
        l_rms_w = require_unit_interval("likelihood_rms_weight", self.likelihood_rms_weight)
        l_ctrl_w = require_unit_interval(
            "likelihood_control_pressure_weight", self.likelihood_control_pressure_weight
        )
        _require_weight_sum("Likelihood", (l_warn_w, l_dep_w, l_rms_w, l_ctrl_w))
        l_offroad_floor = require_unit_interval(
            "likelihood_offroad_floor", self.likelihood_offroad_floor
        )

        e_speed_ref = require_positive_number(
            "exposure_speed_ref_mps", self.exposure_speed_ref_mps
        )
        e_curv_ref = require_positive_number(
            "exposure_curvature_ref_1pm", self.exposure_curvature_ref_1pm
        )
        e_lw_min = require_positive_number(
            "exposure_lane_width_min_m", self.exposure_lane_width_min_m
        )
        e_lw_max = require_positive_number(
            "exposure_lane_width_max_m", self.exposure_lane_width_max_m
        )
        if e_lw_min >= e_lw_max:
            raise ValueError(
                f"exposure_lane_width_min_m ({e_lw_min}) must be < "
                f"exposure_lane_width_max_m ({e_lw_max})"
            )
        e_speed_w = require_unit_interval("exposure_speed_weight", self.exposure_speed_weight)
        e_curv_w = require_unit_interval(
            "exposure_curvature_weight", self.exposure_curvature_weight
        )
        e_narrow_w = require_unit_interval(
            "exposure_narrowness_weight", self.exposure_narrowness_weight
        )
        _require_weight_sum("Exposure", (e_speed_w, e_curv_w, e_narrow_w))

        p_steer_ref = require_positive_number(
            "propagation_steering_rate_ref_rps", self.propagation_steering_rate_ref_rps
        )
        p_head_disc_ref = require_positive_number(
            "propagation_heading_discrepancy_ref_rad",
            self.propagation_heading_discrepancy_ref_rad,
        )
        p_lat_disc_w = require_unit_interval(
            "propagation_lateral_discrepancy_weight",
            self.propagation_lateral_discrepancy_weight,
        )
        p_head_disc_w = require_unit_interval(
            "propagation_heading_discrepancy_weight",
            self.propagation_heading_discrepancy_weight,
        )
        _require_weight_sum(
            "Propagation sensor discrepancy", (p_lat_disc_w, p_head_disc_w)
        )
        p_fault_w = require_unit_interval(
            "propagation_fault_presence_weight", self.propagation_fault_presence_weight
        )
        p_amp_w = require_unit_interval(
            "propagation_amplification_weight", self.propagation_amplification_weight
        )
        p_disc_w = require_unit_interval(
            "propagation_sensor_discrepancy_weight", self.propagation_sensor_discrepancy_weight
        )
        p_inst_w = require_unit_interval(
            "propagation_control_instability_weight", self.propagation_control_instability_weight
        )
        _require_weight_sum("Propagation", (p_fault_w, p_amp_w, p_disc_w, p_inst_w))

        object.__setattr__(self, "severity_lane_boundary_score", s_boundary)
        object.__setattr__(self, "severity_heading_ref_rad", s_head_ref)
        object.__setattr__(self, "severity_lateral_weight", s_lat_w)
        object.__setattr__(self, "severity_heading_weight", s_head_w)
        object.__setattr__(self, "severity_speed_ref_mps", s_speed_ref)
        object.__setattr__(self, "severity_speed_base_factor", s_speed_base)
        object.__setattr__(self, "severity_offroad_floor", s_offroad_floor)

        object.__setattr__(self, "likelihood_warning_lane_ratio", l_warn_ratio)
        object.__setattr__(self, "likelihood_heading_warning_rad", l_head_warn)
        object.__setattr__(self, "likelihood_steering_saturation_ratio", l_steer_sat)
        object.__setattr__(self, "likelihood_warning_weight", l_warn_w)
        object.__setattr__(self, "likelihood_departure_weight", l_dep_w)
        object.__setattr__(self, "likelihood_rms_weight", l_rms_w)
        object.__setattr__(self, "likelihood_control_pressure_weight", l_ctrl_w)
        object.__setattr__(self, "likelihood_offroad_floor", l_offroad_floor)

        object.__setattr__(self, "exposure_speed_ref_mps", e_speed_ref)
        object.__setattr__(self, "exposure_curvature_ref_1pm", e_curv_ref)
        object.__setattr__(self, "exposure_lane_width_min_m", e_lw_min)
        object.__setattr__(self, "exposure_lane_width_max_m", e_lw_max)
        object.__setattr__(self, "exposure_speed_weight", e_speed_w)
        object.__setattr__(self, "exposure_curvature_weight", e_curv_w)
        object.__setattr__(self, "exposure_narrowness_weight", e_narrow_w)

        object.__setattr__(self, "propagation_steering_rate_ref_rps", p_steer_ref)
        object.__setattr__(self, "propagation_heading_discrepancy_ref_rad", p_head_disc_ref)
        object.__setattr__(self, "propagation_lateral_discrepancy_weight", p_lat_disc_w)
        object.__setattr__(self, "propagation_heading_discrepancy_weight", p_head_disc_w)
        object.__setattr__(self, "propagation_fault_presence_weight", p_fault_w)
        object.__setattr__(self, "propagation_amplification_weight", p_amp_w)
        object.__setattr__(self, "propagation_sensor_discrepancy_weight", p_disc_w)
        object.__setattr__(self, "propagation_control_instability_weight", p_inst_w)

    def prototype_assumptions(self) -> Tuple[str, ...]:
        """Return explicit descriptions of configurable prototype assumptions."""
        return (
            "Prototype thresholds and reference scales are illustrative values, not automotive standards.",
            (
                f"Severity S normalizes physical lateral excursion to {self.severity_lane_boundary_score:.2f} "
                f"at lane boundary (lane_width/2) and 1.00 at offroad_limit_m, combines heading error "
                f"(ref {self.severity_heading_ref_rad:.2f} rad), scales by speed (base {self.severity_speed_base_factor:.2f}, "
                f"ref {self.severity_speed_ref_mps:.1f} m/s), and applies floor {self.severity_offroad_floor:.2f} on off-road exit."
            ),
            (
                f"Likelihood L combines warning-zone fraction (> {self.likelihood_warning_lane_ratio:.2f}*half_lane), "
                f"lane-departure fraction (> half_lane), RMS lateral ratio, and steering/heading pressure, "
                f"with floor {self.likelihood_offroad_floor:.2f} on off-road exit."
            ),
            (
                f"Exposure E normalizes scenario operating demand across speed (ref {self.exposure_speed_ref_mps:.1f} m/s), "
                f"curvature (ref {self.exposure_curvature_ref_1pm:.4f} 1/m), and lane narrowness "
                f"({self.exposure_lane_width_min_m:.1f}..{self.exposure_lane_width_max_m:.1f} m)."
            ),
            (
                "Time-averaged telemetry summaries, fractions, and RMS metrics use a zero-order hold "
                "convention over actual timestamp intervals [t_k, t_{k+1}); peak metrics use all samples."
            ),
            (
                f"Propagation P combines active-fault/invalid-sensor fraction, physical error growth beyond "
                f"the pre-fault sample (i-1, or sample 0 when fault begins at index 0 / no-fault runs), "
                f"combined lateral (ref half_lane_m, weight {self.propagation_lateral_discrepancy_weight:.2f}) "
                f"and heading (ref {self.propagation_heading_discrepancy_ref_rad:.2f} rad, weight {self.propagation_heading_discrepancy_weight:.2f}) "
                f"sensor-vs-truth discrepancy (curvature omitted unless observed curvature telemetry exists), "
                f"and RMS steering rate (ref {self.propagation_steering_rate_ref_rps:.2f} rad/s)."
            ),
        )


DEFAULT_RISK_CONFIG = RiskEngineConfig()
