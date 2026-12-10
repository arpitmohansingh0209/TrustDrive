"""Simulation engine: road + vehicle + sensor + controller loop (no Pygame needed).

The engine can be used on its own (tests, batch runs) or driven step by step by
the Pygame viewer (simulator/rendering.py, simulator/manual_drive.py).

Initial state (from ScenarioConfig)
-----------------------------------
The centreline starts at (0, 0) pointing along +x. The vehicle's rear axle
starts at (0, initial_lateral_position) with heading `initial_heading`
(relative to the road direction there, which is 0 at the start) and speed
`speed`. For a curved road the start must be on the same side of the
centre of curvature as the centreline: curvature * lateral_position < 1.

Time
----
time_s = step_count * time_step_s (computed, not accumulated, so there is no
floating-point drift). A run lasts SimulationConfig.num_steps steps.

Termination (simplified, rear-axle only)
----------------------------------------
After every step the run ends early (SimulationStatus.TERMINATED_EARLY) if

    abs(lateral_error) > lane_width / 2 + offroad_margin_m

where lane_width is the scenario's lane width. This is a simplified check of
the REAR-AXLE POINT only; it does not account for the vehicle body dimensions
(width, length, overhangs). Otherwise the run COMPLETES after num_steps steps.
A run that hits invalid values (e.g. a non-finite steering command) ends with
SimulationStatus.ERROR and the reason is available as `last_error`.

Determinism
-----------
There is no randomness in Phase 2. A NumPy random generator seeded from
SimulationConfig.random_seed is created at reset() for later phases (for
example noisy sensors) so that identical inputs and seeds always give
identical results.
"""

import math
from typing import Optional, Tuple, Union

import numpy as np

from controller.base import Controller
from faults.injector import FaultEvent, FaultInjector
from faults.models import FaultInput
from simulator.road import Road, wrap_angle
from simulator.sensor import LaneSensor
from simulator.telemetry import TelemetryRecorder
from simulator.vehicle_model import KinematicBicycleModel
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import (Observation, ScenarioConfig, SimulationResult,
                               SimulationStatus, VehicleState)
from utils.logger import get_logger

log = get_logger(__name__)


class SimulationEngine:
    """Runs one scenario step by step.

    Args:
        scenario: Road and start conditions (ScenarioConfig).
        config: Global parameters (SimulationConfig); defaults to DEFAULT_CONFIG.
        faults: Optional fault configuration, fault specification(s), or
            :class:`faults.FaultInjector`. When ``None`` (default), fault
            injection is disabled and standard telemetry columns are recorded.

    Raises:
        TypeError: if the arguments have the wrong type.
        ValueError: if the scenario's start position or fault configuration is invalid.
    """

    def __init__(
        self,
        scenario: ScenarioConfig,
        config: SimulationConfig = DEFAULT_CONFIG,
        faults: Optional[Union[FaultInput, FaultInjector]] = None,
    ) -> None:
        if not isinstance(scenario, ScenarioConfig):
            raise TypeError("scenario must be a ScenarioConfig")
        if not isinstance(config, SimulationConfig):
            raise TypeError("config must be a SimulationConfig")
        if scenario.curvature * scenario.initial_lateral_position >= 1.0:
            raise ValueError("initial_lateral_position places the vehicle at or beyond the "
                             "centre of curvature of the road")

        if faults is None:
            self._fault_injector: Optional[FaultInjector] = None
        elif isinstance(faults, FaultInjector):
            if abs(faults.time_step_s - config.time_step_s) > 1e-12:
                raise ValueError(
                    f"FaultInjector time_step_s ({faults.time_step_s}) does not match "
                    f"SimulationConfig time_step_s ({config.time_step_s})"
                )
            if faults.scenario_id is not None and faults.scenario_id != scenario.scenario_id:
                raise ValueError(
                    f"FaultInjector is bound to scenario_id={faults.scenario_id!r}, "
                    f"cannot run on {scenario.scenario_id!r}"
                )
            self._fault_injector = faults
        else:
            self._fault_injector = FaultInjector(
                faults,
                time_step_s=config.time_step_s,
                scenario_id=scenario.scenario_id,
            )

        self._scenario = scenario
        self._config = config
        self._road = Road(lane_width_m=scenario.lane_width, curvature_1pm=scenario.curvature)
        self._sensor = LaneSensor(self._road)
        self._model = KinematicBicycleModel(config.wheelbase_m, config.max_steering_angle_rad)
        self._recorder = TelemetryRecorder(include_fault_columns=(self._fault_injector is not None))
        self._offroad_limit_m = scenario.lane_width / 2.0 + config.offroad_margin_m
        self.reset()

    # ---- read-only access ----------------------------------------------------
    @property
    def scenario(self) -> ScenarioConfig:
        return self._scenario

    @property
    def config(self) -> SimulationConfig:
        return self._config

    @property
    def road(self) -> Road:
        return self._road

    @property
    def state(self) -> VehicleState:
        """A COPY of the current vehicle state (changing it does not affect the engine)."""
        s = self._state
        return VehicleState(x=s.x, y=s.y, heading=s.heading, speed=s.speed)

    @property
    def time_s(self) -> float:
        return self._step_count * self._config.time_step_s

    @property
    def step_count(self) -> int:
        return self._step_count

    @property
    def status(self) -> Optional[SimulationStatus]:
        """None while the run is still going, otherwise how it ended."""
        return self._status

    @property
    def is_finished(self) -> bool:
        return self._status is not None

    @property
    def last_steering_rad(self) -> float:
        """Steering angle applied in the most recent step (0.0 before the first step)."""
        return self._last_steering_rad

    @property
    def steering_was_clamped(self) -> bool:
        """True if the most recent command exceeded the steering limit."""
        return self._steering_clamped

    @property
    def last_error(self) -> Optional[str]:
        """Reason for SimulationStatus.ERROR, otherwise None."""
        return self._last_error

    @property
    def offroad_limit_m(self) -> float:
        """|lateral_error| above which the run ends early (m)."""
        return self._offroad_limit_m

    @property
    def fault_injector(self) -> Optional[FaultInjector]:
        """Configured fault injector for this engine, or ``None``."""
        return self._fault_injector

    @property
    def faults_enabled(self) -> bool:
        """True if fault injection is attached and enabled for this scenario."""
        return self._fault_injector is not None and self._fault_injector.is_enabled

    @property
    def fault_events(self) -> Tuple[FaultEvent, ...]:
        """Recorded fault activation and deactivation events from the current run."""
        if self._fault_injector is None:
            return ()
        return self._fault_injector.events

    def telemetry_dataframe(self):
        """Telemetry recorded so far as a pandas DataFrame."""
        return self._recorder.to_dataframe()

    # ---- control of the run --------------------------------------------------
    def reset(self) -> None:
        """Return to the scenario's initial conditions and clear telemetry."""
        self._rng = np.random.default_rng(self._config.random_seed)  # unused in Phase 2
        self._state = VehicleState(
            x=0.0,
            y=float(self._scenario.initial_lateral_position),
            heading=float(wrap_angle(self._scenario.initial_heading)),
            speed=float(self._scenario.speed),
        )
        self._step_count = 0
        self._status: Optional[SimulationStatus] = None
        self._last_steering_rad = 0.0
        self._steering_clamped = False
        self._last_error: Optional[str] = None
        self._recorder.clear()
        if self._fault_injector is not None:
            self._fault_injector.reset()

    def observe(self) -> Observation:
        """Lane observation of the current state (what a controller would see)."""
        true_obs = self._sensor.observe(self._state)
        if self._fault_injector is None:
            return true_obs
        return self._fault_injector.apply(
            self._step_count, self.time_s, self._state, true_obs
        ).observation

    def step(self, steering_rad: float) -> Observation:
        """Advance one time step with the given steering command (rad, left = +).

        The command is clamped to the steering limit. Returns the Observation of
        the NEW state. Nothing is changed if the command or state is invalid.

        Raises:
            RuntimeError: if the run has already finished (call reset()).
            TypeError / ValueError: for an invalid (e.g. non-finite) command.
        """
        if self._status is not None:
            raise RuntimeError("simulation has finished; call reset() to start again")

        applied = self._model.clamp_steering(steering_rad)
        clamped = applied != float(steering_rad)
        # Compute everything first, so an exception leaves the engine unchanged.
        true_obs_now = self._sensor.observe(self._state)
        new_state = self._model.step(self._state, applied, self._config.time_step_s)
        true_obs_new = self._sensor.observe(new_state)

        if self._fault_injector is None:
            self._recorder.append(self.time_s, self._state, true_obs_now, applied)
            self._state = new_state
            self._step_count += 1
            self._last_steering_rad = applied
            self._steering_clamped = clamped

            if abs(true_obs_new.lateral_error) > self._offroad_limit_m:
                self._status = SimulationStatus.TERMINATED_EARLY
            elif self._step_count >= self._config.num_steps:
                self._status = SimulationStatus.COMPLETED
            if self._status is not None:
                # Log the terminal state too (steering repeats the last command).
                self._recorder.append(self.time_s, self._state, true_obs_new, applied)
                log.debug("run finished: %s after %d steps", self._status.value, self._step_count)
            return true_obs_new

        report_now = self._fault_injector.apply(
            self._step_count, self.time_s, self._state, true_obs_now
        )
        self._recorder.append(
            self.time_s,
            self._state,
            report_now.observation,
            applied,
            fault_active=report_now.fault_active,
            active_faults=report_now.active_faults,
            activated_faults=report_now.activated_faults,
            deactivated_faults=report_now.deactivated_faults,
            true_observation=report_now.true_observation,
        )
        self._state = new_state
        self._step_count += 1
        self._last_steering_rad = applied
        self._steering_clamped = clamped

        # Physical off-road check always uses true road-relative lateral error.
        if abs(true_obs_new.lateral_error) > self._offroad_limit_m:
            self._status = SimulationStatus.TERMINATED_EARLY
        elif self._step_count >= self._config.num_steps:
            self._status = SimulationStatus.COMPLETED

        report_new = self._fault_injector.apply(
            self._step_count, self.time_s, self._state, true_obs_new
        )
        if self._status is not None:
            # Log the terminal state too (steering repeats the last command).
            self._recorder.append(
                self.time_s,
                self._state,
                report_new.observation,
                applied,
                fault_active=report_new.fault_active,
                active_faults=report_new.active_faults,
                activated_faults=report_new.activated_faults,
                deactivated_faults=report_new.deactivated_faults,
                true_observation=report_new.true_observation,
            )
            log.debug("run finished: %s after %d steps", self._status.value, self._step_count)
        return report_new.observation

    def run(self, controller: Controller) -> SimulationResult:
        """Reset, then run the whole scenario with `controller` and return the result.

        Invalid values (for example a controller returning NaN) end the run with
        SimulationStatus.ERROR instead of raising; see `last_error`.
        """
        if not isinstance(controller, Controller):
            raise TypeError("controller must implement controller.base.Controller")
        self.reset()
        controller.reset()
        try:
            while not self.is_finished:
                observation = self.observe()
                steering = controller.steer(observation, self._state.speed)
                self.step(steering)
        except (TypeError, ValueError, ArithmeticError) as exc:
            self._status = SimulationStatus.ERROR
            self._last_error = f"{type(exc).__name__}: {exc}"
            log.error("simulation %s with controller %s failed: %s",
                      self._scenario.scenario_id, controller.name, self._last_error)
        return SimulationResult(
            scenario_id=self._scenario.scenario_id,
            controller_name=controller.name,
            telemetry=self.telemetry_dataframe(),
            simulation_status=self._status,
        )


def run_simulation(
    scenario: ScenarioConfig,
    controller: Controller,
    config: SimulationConfig = DEFAULT_CONFIG,
    faults: Optional[Union[FaultInput, FaultInjector]] = None,
) -> SimulationResult:
    """Convenience wrapper: build an engine and run ``controller`` on ``scenario``."""
    return SimulationEngine(scenario, config, faults=faults).run(controller)
