"""Fault injection execution engine and event tracking (Phase 6).

Applies configured sensor faults (bias, missing data, signal delay) to true
lane-sensor observations without modifying underlying vehicle physics.
"""

from dataclasses import dataclass
import math
import random
from typing import Dict, List, Optional, Tuple

from faults.config import require_finite_number, require_non_empty_str, require_non_negative_int
from faults.models import (
    FaultInjectionConfig,
    FaultInput,
    FaultSpec,
    FaultType,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
    normalize_fault_config,
)
from utils.config import DEFAULT_CONFIG
from utils.data_models import Observation, VehicleState


@dataclass(frozen=True)
class FaultEvent:
    """Recorded fault lifecycle transition (activation or deactivation)."""

    step: int
    time_s: float
    event_type: str
    fault_id: str
    fault_type: FaultType
    details: str = ""


@dataclass(frozen=True)
class FaultStepReport:
    """Result of applying fault injection for a single simulation step."""

    observation: Observation
    true_observation: Observation
    fault_active: bool
    active_faults: Tuple[str, ...]
    activated_faults: Tuple[str, ...]
    deactivated_faults: Tuple[str, ...]


@dataclass
class _FaultRuntimeState:
    """Mutable per-run lifecycle state for one configured fault."""

    status: str = "pending"  # "pending" -> "active" -> "deactivated"
    activated_at_s: Optional[float] = None
    rng: Optional[random.Random] = None


class FaultInjector:
    """Deterministic, stateful fault-injection processor for one simulation run.

    Composition rules when multiple faults are active simultaneously:

    1. **Signal Delay** selects the delayed ground-truth observation from the
       per-run history buffer (using the maximum active delay when multiple
       delay faults overlap).
    2. **Sensor Bias** adds the sum of all active lateral, heading, and
       curvature offsets to the observation.
    3. **Missing Data** drops the observation (setting ``sensor_valid=False``
       and filling values according to ``fill_mode``) if any active missing-data
       fault drops the sample.

    Args:
        faults: Fault specification, sequence of specifications, or
            :class:`FaultInjectionConfig`.
        time_step_s: Simulation timestep in seconds (must be > 0).
        scenario_id: Optional scenario identifier used to evaluate per-scenario
            enable/disable rules on :class:`FaultInjectionConfig`.
    """

    def __init__(
        self,
        faults: FaultInput,
        time_step_s: float = DEFAULT_CONFIG.time_step_s,
        scenario_id: Optional[str] = None,
    ) -> None:
        self._config: FaultInjectionConfig = normalize_fault_config(faults)
        dt = require_finite_number("time_step_s", time_step_s)
        if dt <= 0.0:
            raise ValueError(f"time_step_s must be > 0, got {dt}")
        self._time_step_s = dt

        if scenario_id is not None:
            self._scenario_id: Optional[str] = require_non_empty_str("scenario_id", scenario_id)
        else:
            self._scenario_id = None

        self._delay_steps: Dict[str, int] = {}
        for fault in self._config.faults:
            if isinstance(fault, SignalDelayFault):
                self._delay_steps[fault.fault_id] = fault.resolve_delay_steps(self._time_step_s)

        self.reset()

    @property
    def config(self) -> FaultInjectionConfig:
        """Read-only fault injection configuration."""
        return self._config

    @property
    def time_step_s(self) -> float:
        """Simulation timestep in seconds."""
        return self._time_step_s

    @property
    def scenario_id(self) -> Optional[str]:
        """Scenario identifier bound to this injector, if any."""
        return self._scenario_id

    @property
    def is_enabled(self) -> bool:
        """True if at least one fault can run for the configured scenario."""
        return self._config.is_enabled_for_scenario(self._scenario_id)

    @property
    def events(self) -> Tuple[FaultEvent, ...]:
        """Chronological fault activation and deactivation events."""
        return tuple(self._events)

    def reset(self) -> None:
        """Reset all per-run buffers, lifecycle states, and isolated RNGs."""
        self._history: List[Observation] = []
        self._last_valid_obs: Optional[Observation] = None
        self._events: List[FaultEvent] = []
        self._last_step: int = -1
        self._cached_step: Optional[int] = None
        self._cached_report: Optional[FaultStepReport] = None
        self._states: Dict[str, _FaultRuntimeState] = {}
        for fault in self._config.faults:
            rng = random.Random(fault.seed) if isinstance(fault, MissingDataFault) else None
            self._states[fault.fault_id] = _FaultRuntimeState(rng=rng)

    def apply(
        self,
        step_count: int,
        time_s: float,
        state: VehicleState,
        true_observation: Observation,
    ) -> FaultStepReport:
        """Evaluate fault states and return the step's :class:`FaultStepReport`.

        Repeated calls with the same ``step_count`` return the cached report
        without double-advancing history or RNG state.
        """
        step = require_non_negative_int("step_count", step_count)
        current_time_s = require_finite_number("time_s", time_s)
        if current_time_s < 0.0:
            raise ValueError(f"time_s must be >= 0, got {current_time_s}")
        if not isinstance(state, VehicleState):
            raise TypeError(f"state must be a VehicleState, got {type(state).__name__}")
        if not isinstance(true_observation, Observation):
            raise TypeError(
                f"true_observation must be an Observation, got {type(true_observation).__name__}"
            )

        if step == self._cached_step and self._cached_report is not None:
            return self._cached_report

        if step != self._last_step + 1:
            raise ValueError(
                f"FaultInjector expected step_count {self._last_step + 1}, got {step}; "
                "call reset() before starting a new run"
            )

        clean_true = Observation(
            lateral_error=float(true_observation.lateral_error),
            heading_error=float(true_observation.heading_error),
            sensor_valid=bool(true_observation.sensor_valid),
            curvature=float(true_observation.curvature),
        )
        self._history.append(clean_true)
        self._last_step = step

        if not self.is_enabled:
            if clean_true.sensor_valid:
                self._last_valid_obs = clean_true
            report = FaultStepReport(
                observation=clean_true,
                true_observation=clean_true,
                fault_active=False,
                active_faults=(),
                activated_faults=(),
                deactivated_faults=(),
            )
            self._cached_step = step
            self._cached_report = report
            return report

        active_specs: List[FaultSpec] = []
        active_ids: List[str] = []
        activated_ids: List[str] = []
        deactivated_ids: List[str] = []

        for fault in self._config.faults:
            if not fault.enabled:
                continue
            runtime = self._states[fault.fault_id]
            activation = fault.effective_activation

            if runtime.status == "active":
                assert runtime.activated_at_s is not None
                if activation.should_deactivate(current_time_s, runtime.activated_at_s):
                    runtime.status = "deactivated"
                    deactivated_ids.append(fault.fault_id)
                    self._events.append(
                        FaultEvent(
                            step=step,
                            time_s=current_time_s,
                            event_type="deactivated",
                            fault_id=fault.fault_id,
                            fault_type=fault.fault_type,
                            details=self._describe_fault(fault),
                        )
                    )

            if runtime.status == "pending":
                if activation.should_activate(step, current_time_s, state, clean_true):
                    runtime.status = "active"
                    runtime.activated_at_s = current_time_s
                    activated_ids.append(fault.fault_id)
                    self._events.append(
                        FaultEvent(
                            step=step,
                            time_s=current_time_s,
                            event_type="activated",
                            fault_id=fault.fault_id,
                            fault_type=fault.fault_type,
                            details=self._describe_fault(fault),
                        )
                    )

            if runtime.status == "active":
                active_specs.append(fault)
                active_ids.append(fault.fault_id)

        output_obs = self._compose_observation(step, clean_true, active_specs)
        report = FaultStepReport(
            observation=output_obs,
            true_observation=clean_true,
            fault_active=bool(active_ids),
            active_faults=tuple(active_ids),
            activated_faults=tuple(activated_ids),
            deactivated_faults=tuple(deactivated_ids),
        )
        self._cached_step = step
        self._cached_report = report
        return report

    def _compose_observation(
        self,
        step: int,
        true_observation: Observation,
        active_specs: List[FaultSpec],
    ) -> Observation:
        # 1. Signal delay: sample from ground-truth observation history.
        active_delays = [f for f in active_specs if isinstance(f, SignalDelayFault)]
        if active_delays:
            delay_steps = max(self._delay_steps[f.fault_id] for f in active_delays)
            source_index = max(0, step - delay_steps)
            source = self._history[source_index]
        else:
            source = true_observation

        lat = float(source.lateral_error)
        head = float(source.heading_error)
        curv = float(source.curvature)
        valid = bool(source.sensor_valid)

        # 2. Sensor bias: additive offsets on readings.
        for fault in active_specs:
            if isinstance(fault, SensorBiasFault):
                lat += fault.lateral_bias_m
                head += fault.heading_bias_rad
                curv += fault.curvature_bias_1pm

        working = Observation(
            lateral_error=lat,
            heading_error=head,
            sensor_valid=valid,
            curvature=curv,
        )

        # 3. Missing data: invalidate observation and apply fill mode if dropped.
        dropped_mode: Optional[str] = None
        for fault in active_specs:
            if isinstance(fault, MissingDataFault):
                runtime = self._states[fault.fault_id]
                assert runtime.rng is not None
                if fault.dropout_probability >= 1.0:
                    sample_dropped = True
                else:
                    sample_dropped = runtime.rng.random() < fault.dropout_probability
                if sample_dropped and dropped_mode is None:
                    dropped_mode = fault.fill_mode

        if dropped_mode is None:
            if working.sensor_valid:
                self._last_valid_obs = working
            return working

        if dropped_mode == "nan":
            return Observation(
                lateral_error=math.nan,
                heading_error=math.nan,
                sensor_valid=False,
                curvature=math.nan,
            )
        if dropped_mode == "zero":
            return Observation(
                lateral_error=0.0,
                heading_error=0.0,
                sensor_valid=False,
                curvature=0.0,
            )
        # dropped_mode == "hold_last"
        if self._last_valid_obs is not None:
            return Observation(
                lateral_error=self._last_valid_obs.lateral_error,
                heading_error=self._last_valid_obs.heading_error,
                sensor_valid=False,
                curvature=self._last_valid_obs.curvature,
            )
        return Observation(
            lateral_error=0.0,
            heading_error=0.0,
            sensor_valid=False,
            curvature=0.0,
        )

    def _describe_fault(self, fault: FaultSpec) -> str:
        if isinstance(fault, SensorBiasFault):
            return (
                f"lat_bias={fault.lateral_bias_m:g}m, "
                f"head_bias={fault.heading_bias_rad:g}rad, "
                f"curv_bias={fault.curvature_bias_1pm:g}1/m"
            )
        if isinstance(fault, MissingDataFault):
            return (
                f"fill_mode={fault.fill_mode}, "
                f"dropout_probability={fault.dropout_probability:g}"
            )
        if isinstance(fault, SignalDelayFault):
            steps = self._delay_steps[fault.fault_id]
            return f"delay_s={fault.delay_s:g}s ({steps} steps)"
        return ""
