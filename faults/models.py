"""Fault specifications, activation conditions, and configuration containers (Phase 6).

This module depends only on :mod:`faults.config` and the Python standard
library, keeping fault definitions independent of simulator physics and
controllers.
"""

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple, Union

from faults.config import (
    DEFAULT_FAULT_CONFIG,
    TIME_EPSILON_S,
    VALID_MISSING_DATA_MODES,
    VALID_TRIGGER_TYPES,
    require_finite_number,
    require_non_empty_str,
    require_non_negative_int,
)
from utils.data_models import Observation, VehicleState


class FaultType(str, Enum):
    """Supported sensor fault categories."""

    SENSOR_BIAS = "sensor_bias"
    MISSING_DATA = "missing_data"
    SIGNAL_DELAY = "signal_delay"


@dataclass(frozen=True)
class FaultActivation:
    """Activation condition and active duration for a fault.

    Once an activation condition becomes true at simulation time ``t_act``, the
    fault latches active for ``duration_s`` seconds (until ``t >= t_act +
    duration_s - TIME_EPSILON_S``), or until the end of the simulation when
    ``duration_s`` is ``None``.

    Attributes:
        trigger_type: One of ``'time'``, ``'step'``, ``'abs_lateral_error'``,
            ``'abs_heading_error'``, ``'distance_x'``, or ``'abs_curvature'``.
        start_time_s: Activation time (s) for ``'time'`` trigger, or earliest
            time (s) at which threshold triggers are evaluated (default ``0.0``
            for non-time triggers unless specified).
        start_step: Activation simulation step index (>= 0) for ``'step'``
            trigger.
        threshold: Numeric threshold in SI units (m, rad, or 1/m) for state or
            geometry triggers.
        duration_s: Active fault duration in seconds (> 0), or ``None`` for an
            indefinite fault lasting until the simulation finishes.
    """

    trigger_type: str = "time"
    start_time_s: float = DEFAULT_FAULT_CONFIG.start_time_s
    start_step: int = 0
    threshold: float = 0.0
    duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s

    def __post_init__(self) -> None:
        if not isinstance(self.trigger_type, str) or self.trigger_type not in VALID_TRIGGER_TYPES:
            raise ValueError(
                f"trigger_type must be one of {VALID_TRIGGER_TYPES}, got {self.trigger_type!r}"
            )

        start_time_s = require_finite_number("start_time_s", self.start_time_s)
        if start_time_s < 0.0:
            raise ValueError(f"start_time_s must be >= 0, got {start_time_s}")

        start_step = require_non_negative_int("start_step", self.start_step)
        threshold = require_finite_number("threshold", self.threshold)

        if self.trigger_type in ("abs_lateral_error", "abs_heading_error", "abs_curvature"):
            if threshold < 0.0:
                raise ValueError(
                    f"threshold must be >= 0 for {self.trigger_type!r}, got {threshold}"
                )

        duration_s: Optional[float]
        if self.duration_s is None:
            duration_s = None
        else:
            duration_s = require_finite_number("duration_s", self.duration_s)
            if duration_s <= 0.0:
                raise ValueError(f"duration_s must be > 0 or None, got {duration_s}")

        object.__setattr__(self, "start_time_s", start_time_s)
        object.__setattr__(self, "start_step", start_step)
        object.__setattr__(self, "threshold", threshold)
        object.__setattr__(self, "duration_s", duration_s)

    @classmethod
    def at_time(
        cls,
        start_time_s: float = DEFAULT_FAULT_CONFIG.start_time_s,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
    ) -> "FaultActivation":
        """Activate at ``time_s >= start_time_s`` for ``duration_s`` seconds."""
        return cls(trigger_type="time", start_time_s=start_time_s, duration_s=duration_s)

    @classmethod
    def at_step(
        cls,
        start_step: int,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
    ) -> "FaultActivation":
        """Activate at ``step_count >= start_step`` for ``duration_s`` seconds."""
        return cls(
            trigger_type="step",
            start_time_s=0.0,
            start_step=start_step,
            duration_s=duration_s,
        )

    @classmethod
    def when_abs_lateral_error_ge(
        cls,
        threshold_m: float,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
        min_time_s: float = 0.0,
    ) -> "FaultActivation":
        """Activate when ``abs(true_observation.lateral_error) >= threshold_m``."""
        return cls(
            trigger_type="abs_lateral_error",
            start_time_s=min_time_s,
            threshold=threshold_m,
            duration_s=duration_s,
        )

    @classmethod
    def when_abs_heading_error_ge(
        cls,
        threshold_rad: float,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
        min_time_s: float = 0.0,
    ) -> "FaultActivation":
        """Activate when ``abs(true_observation.heading_error) >= threshold_rad``."""
        return cls(
            trigger_type="abs_heading_error",
            start_time_s=min_time_s,
            threshold=threshold_rad,
            duration_s=duration_s,
        )

    @classmethod
    def when_distance_x_ge(
        cls,
        threshold_m: float,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
        min_time_s: float = 0.0,
    ) -> "FaultActivation":
        """Activate when ``state.x >= threshold_m``."""
        return cls(
            trigger_type="distance_x",
            start_time_s=min_time_s,
            threshold=threshold_m,
            duration_s=duration_s,
        )

    @classmethod
    def when_abs_curvature_ge(
        cls,
        threshold_1pm: float,
        *,
        duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s,
        min_time_s: float = 0.0,
    ) -> "FaultActivation":
        """Activate when ``abs(true_observation.curvature) >= threshold_1pm``."""
        return cls(
            trigger_type="abs_curvature",
            start_time_s=min_time_s,
            threshold=threshold_1pm,
            duration_s=duration_s,
        )

    def should_activate(
        self,
        step_count: int,
        time_s: float,
        state: VehicleState,
        true_observation: Observation,
    ) -> bool:
        """Return True if the activation condition holds at this step."""
        if self.trigger_type == "time":
            return time_s + TIME_EPSILON_S >= self.start_time_s
        if self.trigger_type == "step":
            return step_count >= self.start_step
        if time_s + TIME_EPSILON_S < self.start_time_s:
            return False
        if self.trigger_type == "abs_lateral_error":
            return abs(true_observation.lateral_error) >= self.threshold
        if self.trigger_type == "abs_heading_error":
            return abs(true_observation.heading_error) >= self.threshold
        if self.trigger_type == "distance_x":
            return state.x >= self.threshold
        if self.trigger_type == "abs_curvature":
            return abs(true_observation.curvature) >= self.threshold
        raise ValueError(f"Unsupported trigger_type: {self.trigger_type!r}")

    def should_deactivate(self, time_s: float, activated_at_s: float) -> bool:
        """Return True if the fault has reached or exceeded its active duration."""
        if self.duration_s is None:
            return False
        return time_s + TIME_EPSILON_S >= activated_at_s + self.duration_s

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain JSON-ready dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FaultActivation":
        """Reconstruct a validated :class:`FaultActivation` from a mapping."""
        if not isinstance(data, Mapping):
            raise TypeError("FaultActivation data must be a mapping")
        return cls(**dict(data))


def _validate_timing_fields(
    start_time_s: float,
    duration_s: Optional[float],
    activation: Optional[FaultActivation],
    enabled: bool,
) -> Tuple[float, Optional[float]]:
    if not isinstance(enabled, bool):
        raise TypeError(f"enabled must be a bool, got {type(enabled).__name__}")
    if activation is not None and not isinstance(activation, FaultActivation):
        raise TypeError(
            f"activation must be a FaultActivation or None, got {type(activation).__name__}"
        )
    valid_start = require_finite_number("start_time_s", start_time_s)
    if valid_start < 0.0:
        raise ValueError(f"start_time_s must be >= 0, got {valid_start}")

    valid_duration: Optional[float]
    if duration_s is None:
        valid_duration = None
    else:
        valid_duration = require_finite_number("duration_s", duration_s)
        if valid_duration <= 0.0:
            raise ValueError(f"duration_s must be > 0 or None, got {valid_duration}")

    return valid_start, valid_duration


@dataclass(frozen=True)
class SensorBiasFault:
    """Additive offset applied to lane sensor readings while active.

    Attributes:
        lateral_bias_m: Offset added to ``Observation.lateral_error`` (m).
        heading_bias_rad: Offset added to ``Observation.heading_error`` (rad).
        curvature_bias_1pm: Offset added to ``Observation.curvature`` (1/m).
        start_time_s: Activation time (s) when ``activation`` is ``None``.
        duration_s: Active duration (s) or ``None`` when ``activation`` is ``None``.
        fault_id: Unique identifier for telemetry and fault event logs.
        enabled: Whether this fault is active in the configuration.
        activation: Optional explicit :class:`FaultActivation` rule.
    """

    lateral_bias_m: float = 0.0
    heading_bias_rad: float = 0.0
    curvature_bias_1pm: float = 0.0
    start_time_s: float = DEFAULT_FAULT_CONFIG.start_time_s
    duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s
    fault_id: str = FaultType.SENSOR_BIAS.value
    enabled: bool = True
    activation: Optional[FaultActivation] = None

    @property
    def fault_type(self) -> FaultType:
        return FaultType.SENSOR_BIAS

    @property
    def effective_activation(self) -> FaultActivation:
        if self.activation is not None:
            return self.activation
        return FaultActivation.at_time(self.start_time_s, duration_s=self.duration_s)

    def __post_init__(self) -> None:
        lat = require_finite_number("lateral_bias_m", self.lateral_bias_m)
        head = require_finite_number("heading_bias_rad", self.heading_bias_rad)
        curv = require_finite_number("curvature_bias_1pm", self.curvature_bias_1pm)
        if lat == 0.0 and head == 0.0 and curv == 0.0:
            raise ValueError(
                "SensorBiasFault requires at least one non-zero bias "
                "(lateral_bias_m, heading_bias_rad, or curvature_bias_1pm)"
            )

        valid_start, valid_duration = _validate_timing_fields(
            self.start_time_s, self.duration_s, self.activation, self.enabled
        )
        fault_id = require_non_empty_str("fault_id", self.fault_id)

        object.__setattr__(self, "lateral_bias_m", lat)
        object.__setattr__(self, "heading_bias_rad", head)
        object.__setattr__(self, "curvature_bias_1pm", curv)
        object.__setattr__(self, "start_time_s", valid_start)
        object.__setattr__(self, "duration_s", valid_duration)
        object.__setattr__(self, "fault_id", fault_id)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "fault_type": self.fault_type.value,
            "fault_id": self.fault_id,
            "lateral_bias_m": self.lateral_bias_m,
            "heading_bias_rad": self.heading_bias_rad,
            "curvature_bias_1pm": self.curvature_bias_1pm,
            "start_time_s": self.start_time_s,
            "duration_s": self.duration_s,
            "enabled": self.enabled,
        }
        if self.activation is not None:
            payload["activation"] = self.activation.to_dict()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SensorBiasFault":
        if not isinstance(data, Mapping):
            raise TypeError("SensorBiasFault data must be a mapping")
        kwargs = dict(data)
        kwargs.pop("fault_type", None)
        if "activation" in kwargs and kwargs["activation"] is not None:
            kwargs["activation"] = FaultActivation.from_dict(kwargs["activation"])
        return cls(**kwargs)


@dataclass(frozen=True)
class MissingDataFault:
    """Simulates unavailable or dropped lane sensor observations while active.

    While dropped, ``Observation.sensor_valid`` is set to ``False`` and the
    numeric fields follow ``fill_mode``:

    * ``"nan"``: ``lateral_error``, ``heading_error``, ``curvature`` are ``NaN``.
    * ``"zero"``: numeric fields are set to ``0.0`` (still ``sensor_valid=False``).
    * ``"hold_last"``: repeats the most recent valid processed sensor observation
      (which may already include previous sensor bias or signal delay; or
      ``0.0`` if none existed yet), with ``sensor_valid=False``.

    Attributes:
        fill_mode: How missing numeric fields are populated (``"nan"``,
            ``"zero"``, or ``"hold_last"``).
        dropout_probability: Probability in ``(0.0, 1.0]`` of dropping each
            sample while the fault is active. ``1.0`` (default) is deterministic
            continuous missing data.
        seed: Dedicated RNG seed used when ``dropout_probability < 1.0``.
        start_time_s: Activation time (s) when ``activation`` is ``None``.
        duration_s: Active duration (s) or ``None`` when ``activation`` is ``None``.
        fault_id: Unique identifier for telemetry and fault event logs.
        enabled: Whether this fault is active in the configuration.
        activation: Optional explicit :class:`FaultActivation` rule.
    """

    fill_mode: str = DEFAULT_FAULT_CONFIG.missing_data_fill_mode
    dropout_probability: float = DEFAULT_FAULT_CONFIG.missing_data_dropout_probability
    seed: int = DEFAULT_FAULT_CONFIG.random_seed
    start_time_s: float = DEFAULT_FAULT_CONFIG.start_time_s
    duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s
    fault_id: str = FaultType.MISSING_DATA.value
    enabled: bool = True
    activation: Optional[FaultActivation] = None

    @property
    def fault_type(self) -> FaultType:
        return FaultType.MISSING_DATA

    @property
    def effective_activation(self) -> FaultActivation:
        if self.activation is not None:
            return self.activation
        return FaultActivation.at_time(self.start_time_s, duration_s=self.duration_s)

    def __post_init__(self) -> None:
        if not isinstance(self.fill_mode, str) or self.fill_mode not in VALID_MISSING_DATA_MODES:
            raise ValueError(
                f"fill_mode must be one of {VALID_MISSING_DATA_MODES}, got {self.fill_mode!r}"
            )
        prob = require_finite_number("dropout_probability", self.dropout_probability)
        if not 0.0 < prob <= 1.0:
            raise ValueError(f"dropout_probability must be in (0, 1], got {prob}")
        seed = require_non_negative_int("seed", self.seed)

        valid_start, valid_duration = _validate_timing_fields(
            self.start_time_s, self.duration_s, self.activation, self.enabled
        )
        fault_id = require_non_empty_str("fault_id", self.fault_id)

        object.__setattr__(self, "dropout_probability", prob)
        object.__setattr__(self, "seed", seed)
        object.__setattr__(self, "start_time_s", valid_start)
        object.__setattr__(self, "duration_s", valid_duration)
        object.__setattr__(self, "fault_id", fault_id)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "fault_type": self.fault_type.value,
            "fault_id": self.fault_id,
            "fill_mode": self.fill_mode,
            "dropout_probability": self.dropout_probability,
            "seed": self.seed,
            "start_time_s": self.start_time_s,
            "duration_s": self.duration_s,
            "enabled": self.enabled,
        }
        if self.activation is not None:
            payload["activation"] = self.activation.to_dict()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MissingDataFault":
        if not isinstance(data, Mapping):
            raise TypeError("MissingDataFault data must be a mapping")
        kwargs = dict(data)
        kwargs.pop("fault_type", None)
        if "activation" in kwargs and kwargs["activation"] is not None:
            kwargs["activation"] = FaultActivation.from_dict(kwargs["activation"])
        return cls(**kwargs)


@dataclass(frozen=True)
class SignalDelayFault:
    """Delays lane sensor observations by ``delay_s`` seconds while active.

    At simulation step ``k`` with timestep ``dt``, the delayed observation is
    drawn from ``history[max(0, k - delay_steps)]`` where
    ``delay_steps = round(delay_s / dt)``. When the fault is validated against
    ``dt``, ``delay_s`` must be at least one timestep (``>= dt``).

    Attributes:
        delay_s: Sensor latency in seconds (> 0).
        start_time_s: Activation time (s) when ``activation`` is ``None``.
        duration_s: Active duration (s) or ``None`` when ``activation`` is ``None``.
        fault_id: Unique identifier for telemetry and fault event logs.
        enabled: Whether this fault is active in the configuration.
        activation: Optional explicit :class:`FaultActivation` rule.
    """

    delay_s: float = DEFAULT_FAULT_CONFIG.signal_delay_s
    start_time_s: float = DEFAULT_FAULT_CONFIG.start_time_s
    duration_s: Optional[float] = DEFAULT_FAULT_CONFIG.duration_s
    fault_id: str = FaultType.SIGNAL_DELAY.value
    enabled: bool = True
    activation: Optional[FaultActivation] = None

    @property
    def fault_type(self) -> FaultType:
        return FaultType.SIGNAL_DELAY

    @property
    def effective_activation(self) -> FaultActivation:
        if self.activation is not None:
            return self.activation
        return FaultActivation.at_time(self.start_time_s, duration_s=self.duration_s)

    def __post_init__(self) -> None:
        delay_s = require_finite_number("delay_s", self.delay_s)
        if delay_s <= 0.0:
            raise ValueError(f"delay_s must be > 0, got {delay_s}")

        valid_start, valid_duration = _validate_timing_fields(
            self.start_time_s, self.duration_s, self.activation, self.enabled
        )
        fault_id = require_non_empty_str("fault_id", self.fault_id)

        object.__setattr__(self, "delay_s", delay_s)
        object.__setattr__(self, "start_time_s", valid_start)
        object.__setattr__(self, "duration_s", valid_duration)
        object.__setattr__(self, "fault_id", fault_id)

    def resolve_delay_steps(self, time_step_s: float) -> int:
        """Convert ``delay_s`` to a positive integer step count for ``time_step_s``."""
        dt = require_finite_number("time_step_s", time_step_s)
        if dt <= 0.0:
            raise ValueError(f"time_step_s must be > 0, got {dt}")
        if self.delay_s + TIME_EPSILON_S < dt:
            raise ValueError(
                f"SignalDelayFault {self.fault_id!r} delay_s ({self.delay_s} s) "
                f"must be >= time_step_s ({dt} s)"
            )
        steps = int(round(self.delay_s / dt))
        return max(1, steps)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "fault_type": self.fault_type.value,
            "fault_id": self.fault_id,
            "delay_s": self.delay_s,
            "start_time_s": self.start_time_s,
            "duration_s": self.duration_s,
            "enabled": self.enabled,
        }
        if self.activation is not None:
            payload["activation"] = self.activation.to_dict()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SignalDelayFault":
        if not isinstance(data, Mapping):
            raise TypeError("SignalDelayFault data must be a mapping")
        kwargs = dict(data)
        kwargs.pop("fault_type", None)
        if "activation" in kwargs and kwargs["activation"] is not None:
            kwargs["activation"] = FaultActivation.from_dict(kwargs["activation"])
        return cls(**kwargs)


FaultSpec = Union[SensorBiasFault, MissingDataFault, SignalDelayFault]
_FAULT_TYPES = (SensorBiasFault, MissingDataFault, SignalDelayFault)


def fault_from_dict(data: Mapping[str, Any]) -> FaultSpec:
    """Construct a concrete fault specification from a dictionary."""
    if not isinstance(data, Mapping):
        raise TypeError("Fault data must be a mapping")
    raw_type = data.get("fault_type")
    if raw_type == FaultType.SENSOR_BIAS.value:
        return SensorBiasFault.from_dict(data)
    if raw_type == FaultType.MISSING_DATA.value:
        return MissingDataFault.from_dict(data)
    if raw_type == FaultType.SIGNAL_DELAY.value:
        return SignalDelayFault.from_dict(data)
    raise ValueError(f"Unsupported or missing fault_type: {raw_type!r}")


def _validate_scenario_id_collection(
    name: str, values: Optional[Iterable[str]]
) -> Optional[Tuple[str, ...]]:
    if values is None:
        return None
    if isinstance(values, (str, bytes, Mapping)):
        raise TypeError(f"{name} must be an iterable of scenario_id strings")
    cleaned = tuple(require_non_empty_str(f"{name} item", item) for item in values)
    return cleaned


@dataclass(frozen=True)
class FaultInjectionConfig:
    """Scenario-level container for one or more fault specifications.

    Attributes:
        faults: Tuple of fault specs (``SensorBiasFault``, ``MissingDataFault``,
            ``SignalDelayFault``) with unique ``fault_id`` values.
        enabled: Master switch allowing fault injection to be enabled/disabled.
        scenario_ids: Optional allowlist of ``scenario_id`` strings for which
            fault injection is enabled. ``None`` applies to all scenarios.
        disabled_scenario_ids: Scenario IDs for which fault injection is
            explicitly disabled even if ``enabled=True``.
        name: Human-readable profile name.
    """

    faults: Tuple[FaultSpec, ...] = ()
    enabled: bool = True
    scenario_ids: Optional[Tuple[str, ...]] = None
    disabled_scenario_ids: Tuple[str, ...] = ()
    name: str = "default_fault_profile"

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError(f"enabled must be a bool, got {type(self.enabled).__name__}")
        if isinstance(self.faults, (str, bytes, Mapping)):
            raise TypeError("faults must be an iterable of fault specifications")

        validated_faults = []
        seen_ids = set()
        for item in self.faults:
            if not isinstance(item, _FAULT_TYPES):
                raise TypeError(
                    "Each fault must be SensorBiasFault, MissingDataFault, or "
                    f"SignalDelayFault, got {type(item).__name__}"
                )
            if item.fault_id in seen_ids:
                raise ValueError(f"Duplicate fault_id in FaultInjectionConfig: {item.fault_id!r}")
            seen_ids.add(item.fault_id)
            validated_faults.append(item)

        allowlist = _validate_scenario_id_collection("scenario_ids", self.scenario_ids)
        if allowlist is not None and len(allowlist) == 0:
            raise ValueError("scenario_ids cannot be empty; pass None or enabled=False instead")

        denylist = _validate_scenario_id_collection(
            "disabled_scenario_ids", self.disabled_scenario_ids
        )
        assert denylist is not None
        if allowlist is not None:
            overlap = set(allowlist) & set(denylist)
            if overlap:
                raise ValueError(
                    f"scenario_ids and disabled_scenario_ids overlap: {sorted(overlap)}"
                )

        name = require_non_empty_str("name", self.name)

        object.__setattr__(self, "faults", tuple(validated_faults))
        object.__setattr__(self, "scenario_ids", allowlist)
        object.__setattr__(self, "disabled_scenario_ids", denylist)
        object.__setattr__(self, "name", name)

    def is_enabled_for_scenario(self, scenario_id: Optional[str]) -> bool:
        """Return True if fault injection is enabled for ``scenario_id``."""
        if not self.enabled or not any(fault.enabled for fault in self.faults):
            return False
        if scenario_id is None:
            return self.scenario_ids is None
        if scenario_id in self.disabled_scenario_ids:
            return False
        if self.scenario_ids is not None and scenario_id not in self.scenario_ids:
            return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "scenario_ids": list(self.scenario_ids) if self.scenario_ids is not None else None,
            "disabled_scenario_ids": list(self.disabled_scenario_ids),
            "faults": [fault.to_dict() for fault in self.faults],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FaultInjectionConfig":
        if not isinstance(data, Mapping):
            raise TypeError("FaultInjectionConfig data must be a mapping")
        raw_faults = data.get("faults", ())
        if isinstance(raw_faults, (str, bytes, Mapping)):
            raise TypeError("faults must be a sequence of fault dictionaries")
        faults = tuple(
            item if isinstance(item, _FAULT_TYPES) else fault_from_dict(item)
            for item in raw_faults
        )
        return cls(
            faults=faults,
            enabled=data.get("enabled", True),
            scenario_ids=data.get("scenario_ids"),
            disabled_scenario_ids=data.get("disabled_scenario_ids", ()),
            name=data.get("name", "default_fault_profile"),
        )


FaultInput = Union[FaultInjectionConfig, FaultSpec, Iterable[FaultSpec]]


def normalize_fault_config(faults: FaultInput) -> FaultInjectionConfig:
    """Coerce a fault spec, iterable of specs, or config into ``FaultInjectionConfig``."""
    if isinstance(faults, FaultInjectionConfig):
        return faults
    if isinstance(faults, _FAULT_TYPES):
        return FaultInjectionConfig(faults=(faults,))
    if isinstance(faults, (str, bytes, Mapping)):
        raise TypeError("faults must be a FaultInjectionConfig, fault spec, or iterable of faults")
    return FaultInjectionConfig(faults=tuple(faults))
