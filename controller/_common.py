"""Shared internal math and validation helpers for TrustDrive controllers."""

import math


def wrap_angle(angle_rad: float) -> float:
    """Wrap an angle in radians into the half-open interval [-pi, pi)."""
    wrapped = (angle_rad + math.pi) % (2.0 * math.pi) - math.pi
    return 0.0 if wrapped == 0.0 else float(wrapped)


def require_finite_number(name: str, value: object) -> float:
    """Validate that ``value`` is a finite real number (excluding bool) and return float."""
    is_number = isinstance(value, (int, float)) or hasattr(value, "__float__")
    if isinstance(value, bool) or not is_number:
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite, got {numeric}")
    return numeric
