"""Fault-injecting wrapper around any lane sensor with ``observe(state)`` (Phase 6).

This module avoids importing ``simulator`` directly by accepting any sensor
object providing an ``observe(VehicleState) -> Observation`` method.
"""

from typing import Any, Optional, Tuple

from faults.injector import FaultEvent, FaultInjector, FaultStepReport
from utils.data_models import Observation, VehicleState


class FaultyLaneSensor:
    """Wraps a base lane sensor (e.g. ``LaneSensor``) with a :class:`FaultInjector`.

    Each call to :meth:`observe` advances the wrapped sensor by one configured
    timestep (``injector.time_step_s``). For closed-loop runs,
    :class:`simulator.engine.SimulationEngine` coordinates ``FaultInjector``
    directly with simulation step count and ground-truth off-road checks.
    """

    def __init__(self, base_sensor: Any, injector: FaultInjector) -> None:
        if not hasattr(base_sensor, "observe") or not callable(base_sensor.observe):
            raise TypeError("base_sensor must provide a callable observe(state) method")
        if not isinstance(injector, FaultInjector):
            raise TypeError(
                f"injector must be a FaultInjector, got {type(injector).__name__}"
            )
        self._base_sensor = base_sensor
        self._injector = injector
        self._step_count = 0
        self._last_report: Optional[FaultStepReport] = None

    @property
    def base_sensor(self) -> Any:
        return self._base_sensor

    @property
    def injector(self) -> FaultInjector:
        return self._injector

    @property
    def road(self) -> Any:
        """Expose underlying sensor's road when present."""
        return getattr(self._base_sensor, "road", None)

    @property
    def last_report(self) -> Optional[FaultStepReport]:
        """Most recent :class:`FaultStepReport`, or ``None`` before first observe."""
        return self._last_report

    @property
    def events(self) -> Tuple[FaultEvent, ...]:
        """Recorded fault lifecycle events from the wrapped injector."""
        return self._injector.events

    def reset(self) -> None:
        """Reset step counter and wrapped fault injector state."""
        self._injector.reset()
        self._step_count = 0
        self._last_report = None

    def observe(self, state: VehicleState) -> Observation:
        """Obtain true observation from ``base_sensor`` and apply fault injection."""
        true_obs = self._base_sensor.observe(state)
        time_s = self._step_count * self._injector.time_step_s
        report = self._injector.apply(self._step_count, time_s, state, true_obs)
        self._step_count += 1
        self._last_report = report
        return report.observation
