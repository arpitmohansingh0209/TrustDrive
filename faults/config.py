"""Centralized fault-injection configuration defaults for TrustDrive (Phase 6).

All default fault magnitudes and timings live here in one place using the
project's SI units (metres, seconds, radians, 1/metres) and are derived from
:mod:`utils.config` and :mod:`scenarios.generator` parameters.

These defaults are ILLUSTRATIVE proof-of-concept values, not automotive
standards, and can be overridden per fault instance or by constructing a custom
:class:`FaultDefaults`.
"""

from dataclasses import dataclass
import math
from typing import Any, Tuple

from utils.config import DEFAULT_CONFIG

# Tolerance used when comparing simulation timestamps against activation/end
# boundaries so binary floating-point steps (e.g. k * 0.02 s) never suffer
# off-by-one drift.
TIME_EPSILON_S: float = 1e-9

VALID_MISSING_DATA_MODES: Tuple[str, ...] = ("nan", "zero", "hold_last")
VALID_TRIGGER_TYPES: Tuple[str, ...] = (
    "time",
    "step",
    "abs_lateral_error",
    "abs_heading_error",
    "distance_x",
    "abs_curvature",
)


def require_finite_number(name: str, value: Any) -> float:
    """Validate a finite numeric scalar (excluding bool) and return float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return 0.0 if numeric == 0.0 else numeric


def require_non_negative_int(name: str, value: Any) -> int:
    """Validate a non-negative integer (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value}")
    return value


def require_non_empty_str(name: str, value: Any) -> str:
    """Validate a non-empty string and return stripped text."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class FaultDefaults:
    """Centralized, documented defaults for TrustDrive sensor fault injection.

    Units and reasoning
    -------------------
    * ``start_time_s = 2.0`` (seconds):
      At ``DEFAULT_CONFIG.time_step_s = 0.02`` s (50 Hz) and
      ``DEFAULT_CONFIG.default_speed_mps = 20.0`` m/s, 2.0 s equals 100 steps
      (40 m of travel). This lets the LKA controller settle from initial lane or
      heading offsets before fault injection begins, while still fitting cleanly
      inside short 5 s test runs as well as full 30 s scenarios.
    * ``duration_s = 2.0`` (seconds):
      100 steps at 50 Hz (40 m at 20 m/s). Long enough to reveal steady-state
      bias shift, open-loop drift during missing data, or delay-induced lag,
      while deactivating at ``t = 4.0`` s in a 5 s run so recovery can also be
      observed.
    * ``lateral_bias_m = 0.35`` (metres):
      10 % of ``DEFAULT_CONFIG.lane_width_m = 3.5`` m (20 % of the 1.75 m
      half-lane width). Produces a clear, measurable lateral tracking shift
      without causing instantaneous off-road termination on step 1.
    * ``heading_bias_rad = 0.03`` (radians, ~1.72 deg):
      Aligned with the discrete initial heading perturbation level ``0.03`` rad
      used in ``scenarios.generator``; large enough to perturb steering while
      remaining physically plausible.
    * ``curvature_bias_1pm = 0.0025`` (1/metres):
      Aligned with the gentle road curvature magnitude ``0.0025`` 1/m in
      ``scenarios.generator``; exercises feedforward corruption in
      ``CandidateLKAController``.
    * ``missing_data_fill_mode = "nan"``:
      Marks unavailable readings explicitly as ``NaN`` alongside
      ``sensor_valid=False`` (never silently substituting zero unless
      configured with ``"zero"`` or ``"hold_last"``).
    * ``missing_data_dropout_probability = 1.0``:
      Continuous deterministic sensor outage over the active fault window by
      default; values in ``(0.0, 1.0)`` model intermittent packet loss using an
      isolated seeded RNG.
    * ``signal_delay_s = 0.10`` (seconds, 100 ms):
      Exact integer multiple (5 steps) of ``DEFAULT_CONFIG.time_step_s = 0.02`` s
      (50 Hz), representing 2.0 m of forward travel at 20 m/s.
    * ``random_seed = DEFAULT_CONFIG.random_seed`` (42):
      Shared project seed for reproducible stochastic fault behavior.
    """

    start_time_s: float = 2.0
    duration_s: float = 2.0
    lateral_bias_m: float = 0.35
    heading_bias_rad: float = 0.03
    curvature_bias_1pm: float = 0.0025
    missing_data_fill_mode: str = "nan"
    missing_data_dropout_probability: float = 1.0
    signal_delay_s: float = 0.10
    random_seed: int = DEFAULT_CONFIG.random_seed

    def __post_init__(self) -> None:
        start_time_s = require_finite_number("start_time_s", self.start_time_s)
        if start_time_s < 0.0:
            raise ValueError(f"start_time_s must be >= 0, got {start_time_s}")

        duration_s = require_finite_number("duration_s", self.duration_s)
        if duration_s <= 0.0:
            raise ValueError(f"duration_s must be > 0, got {duration_s}")

        lateral_bias_m = require_finite_number("lateral_bias_m", self.lateral_bias_m)
        if lateral_bias_m == 0.0:
            raise ValueError("lateral_bias_m default must be non-zero")

        heading_bias_rad = require_finite_number("heading_bias_rad", self.heading_bias_rad)
        if heading_bias_rad == 0.0:
            raise ValueError("heading_bias_rad default must be non-zero")

        curvature_bias_1pm = require_finite_number("curvature_bias_1pm", self.curvature_bias_1pm)
        if curvature_bias_1pm == 0.0:
            raise ValueError("curvature_bias_1pm default must be non-zero")

        if self.missing_data_fill_mode not in VALID_MISSING_DATA_MODES:
            raise ValueError(
                f"missing_data_fill_mode must be one of {VALID_MISSING_DATA_MODES}, "
                f"got {self.missing_data_fill_mode!r}"
            )

        prob = require_finite_number(
            "missing_data_dropout_probability", self.missing_data_dropout_probability
        )
        if not 0.0 < prob <= 1.0:
            raise ValueError(
                f"missing_data_dropout_probability must be in (0, 1], got {prob}"
            )

        signal_delay_s = require_finite_number("signal_delay_s", self.signal_delay_s)
        if signal_delay_s <= 0.0:
            raise ValueError(f"signal_delay_s must be > 0, got {signal_delay_s}")

        random_seed = require_non_negative_int("random_seed", self.random_seed)

        object.__setattr__(self, "start_time_s", start_time_s)
        object.__setattr__(self, "duration_s", duration_s)
        object.__setattr__(self, "lateral_bias_m", lateral_bias_m)
        object.__setattr__(self, "heading_bias_rad", heading_bias_rad)
        object.__setattr__(self, "curvature_bias_1pm", curvature_bias_1pm)
        object.__setattr__(self, "missing_data_dropout_probability", prob)
        object.__setattr__(self, "signal_delay_s", signal_delay_s)
        object.__setattr__(self, "random_seed", random_seed)


DEFAULT_FAULT_CONFIG = FaultDefaults()
