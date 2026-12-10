# TrustDrive – Architecture

Target workflow: generate scenario → run LKA controller → inject fault → detect unsafe
behaviour → compare software versions → release recommendation (PASS / REVIEW REQUIRED /
BLOCK RELEASE). Simplified 2D simulation, synthetic scenarios, illustrative thresholds only.

## Modules (state after Phase 4)

| Module | State | Responsibility |
|---|---|---|
| `utils/config.py` | implemented | `SimulationConfig` (frozen), `DEFAULT_CONFIG`. Phase 2 added `max_steering_angle_rad` (0.5) and `offroad_margin_m` (0.5) |
| `utils/data_models.py` | implemented (Phase 1, updated Phase 4) | `VehicleState`, `ScenarioConfig`, `Observation` (Phase 4 added `curvature: float = 0.0`), `SimulationStatus`, `SimulationResult` |
| `utils/logger.py` | implemented (Phase 1) | `configure_logging()`, `get_logger()` |
| `simulator/road.py` | Phase 2 | `Road` (straight / constant curvature), centreline, boundaries, `project`, `lane_errors`; `wrap_angle` |
| `simulator/vehicle_model.py` | Phase 2 | `KinematicBicycleModel` (rear axle, explicit Euler, steering clamp) |
| `simulator/sensor.py` | Phase 2 (updated Phase 4) | `LaneSensor.observe(VehicleState) -> Observation` (noise-free; Phase 4 populates `curvature`) |
| `simulator/telemetry.py` | Phase 2 | `TELEMETRY_COLUMNS`, `TelemetryRecorder`, CSV saving helpers |
| `simulator/engine.py` | Phase 2 | `SimulationEngine`, `run_simulation` |
| `simulator/rendering.py` | Phase 2 | `Camera` (pure maths), `Renderer` (Pygame, draw-only) |
| `simulator/manual_drive.py` | Phase 2 | keyboard test launcher: `python -m simulator.manual_drive` |
| `controller/base.py` | Phase 2 | `Controller` abstract interface |
| `controller/_common.py` | Phase 4 | Shared controller helpers (`wrap_angle`, `require_finite_number`) |
| `controller/baseline_lka.py` | Phase 3 | `BaselineLKAConfig`, `BaselineLKAController` (two-term proportional feedback controller using lateral and heading errors) |
| `controller/candidate_lka.py` | Phase 4 | `CandidateLKAConfig`, `CandidateLKAController` (curvature feedforward + lateral/heading feedback controller) |
| `controller/run_baseline.py` | Phase 3 | Headless baseline LKA runner: `python -m controller.run_baseline` |
| `controller/run_candidate.py` | Phase 4 | Headless candidate LKA runner: `python -m controller.run_candidate` |
| `scenarios/`, `faults/`, `validation/`, `analysis/` | empty packages | later phases |
| `app.py` | minimal (Phase 1) | Streamlit page; does not use the simulator yet |

## Dependency rules
```
utils  <-  controller (base, _common, baseline_lka, candidate_lka)  <-  simulator (road, vehicle_model, sensor, telemetry, engine)  <-  simulator.rendering / manual_drive
                                                                       ^
                                                     controller.run_baseline / controller.run_candidate (CLI)
```
- `utils` imports from no other TrustDrive package.
- `controller.base`, `controller._common`, `controller.baseline_lka`, and `controller.candidate_lka` import only from `utils` (and `controller`). They never import `simulator`, Pygame, or Streamlit.
- `controller.run_baseline` and `controller.run_candidate` are standalone CLI entry points that compose their respective controllers with `simulator.engine`.
- `simulator.road` imports nothing from TrustDrive; `vehicle_model` and `sensor` use `road` and `utils`;
  `engine` uses all of them plus `controller.base`.
- **Only `simulator/rendering.py` and `simulator/manual_drive.py` may use Pygame**, and Pygame is imported
  lazily (inside `Renderer.__init__` and `manual_drive.main`). `simulator/__init__.py` does not import them,
  so the engine works without Pygame installed (checked by a test that imports in a fresh process).
- The simulator never imports Streamlit; `app.py` is never imported by other modules.
- The Safety Oracle (later phase) must judge telemetry only, never controller internals.

## Conventions
Metres, seconds, m/s, radians, curvature in 1/m. x forward, y LEFT, heading counter-clockwise from +x.
Positive steering angle turns LEFT. Positive `lateral_error` = left of lane centre; positive `heading_error` =
pointing left of the road direction; positive curvature = left-turning road.

## Phase 2 simulation design
- **Road frame:** the centreline starts at (0, 0) heading +x. A curved road is a circle of radius 1/|k| with its
  centre at (0, 1/k); centreline `x = sin(ks)/k`, `y = (1 - cos(ks))/k`, `heading = ks`. Boundaries are the
  centreline shifted by ±lane_width/2 along the left normal.
- **Errors:** `lateral_error` is the signed distance to the circle (inside = left for k > 0); `heading_error` is
  vehicle heading minus the tangent heading at the nearest centreline point, wrapped to [-π, π).
- **Vehicle:** `dx = v cos ψ dt`, `dy = v sin ψ dt`, `dψ = (v/L) tan δ dt` (explicit Euler, rear-axle reference,
  constant speed, heading wrapped, steering clamped to ±`max_steering_angle_rad`).
- **Initial state:** rear axle at `(0, initial_lateral_position)`, heading `initial_heading`, speed `speed`.
  Curved roads require `curvature * initial_lateral_position < 1`.
- **Time:** `time_s = step_count * time_step_s` (no accumulated drift); `SimulationConfig.num_steps` steps.
- **Termination (simplified rear-axle check, ignores body dimensions):**
  `abs(lateral_error) > lane_width/2 + offroad_margin_m` → `TERMINATED_EARLY`; reaching `num_steps` → `COMPLETED`;
  invalid values during `run()` → `ERROR` (reason in `engine.last_error`).
- **Determinism:** no randomness in Phase 2; a NumPy generator seeded from `random_seed` is created in `reset()`
  for later phases.
- **Telemetry rows:** state at `t_k`, the observation at `t_k`, and the steering applied from `t_k`. The final row is
  the terminal state and repeats the last steering command. N steps → N + 1 rows.

## Data flow (Phase 2 – Phase 4)
`ScenarioConfig` → `SimulationEngine` builds `Road`, `LaneSensor`, `KinematicBicycleModel` →
each step: `LaneSensor.observe(state)` → `Observation` (including `curvature`) → `Controller.steer(observation, speed)` (e.g. `BaselineLKAController` or `CandidateLKAController`) → steering (rad) →
model clamps and integrates → new `VehicleState` → `TelemetryRecorder` row → … → `SimulationResult`
(DataFrame + `SimulationStatus`) → CSV in `data/results/`. The Pygame viewer reads the engine state and draws it;
`manual_drive` supplies keyboard steering to `engine.step`, while `controller.run_baseline` and `controller.run_candidate` run closed-loop LKA simulations headlessly.

## Phase 3 baseline controller design
- **Control law:** two-term proportional feedback controller using lateral and heading errors: `raw = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`, clamped to `±max_steering_angle_rad` (default `k_lat = 0.15` rad/m, `k_heading = 1.2` rad/rad, `max_steering_angle_rad = 0.5` rad).
- **Speed handling:** `speed_mps` is validated on every `steer()` call (negative and non-finite values are rejected), but speed is currently not used in the steering calculation; the baseline controller is speed-independent.
- **Sensor validity:** when `observation.sensor_valid` is `False`, `BaselineLKAController.steer` applies a neutral steering fallback (`0.0` rad) without trusting the error fields (neutral steering does not guarantee vehicle safety). Non-finite inputs or negative speed raise `TypeError` / `ValueError`.
- **Engine isolation:** `SimulationEngine` interacts with `BaselineLKAController` solely through `controller.base.Controller`, keeping physics and controller logic decoupled for Phase 4 candidate controllers.

## Phase 4 candidate controller design
- **Control law:** classical curvature-aware feedback controller combining kinematic curvature feedforward with lateral and heading error feedback:
  `delta_ff = atan(wheelbase_m * curvature)`,
  `delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`,
  `raw = delta_ff + delta_fb`, clamped to `±max_steering_angle_rad`
  (defaults: `k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m, `max_steering_angle_rad = 0.5` rad, `name = "candidate_lka"`).
- **Feedforward sign verification:** the bicycle model integrates `dpsi/dt = (v / L) * tan(delta)` and the road tangent rotates at `dtheta/dt = v * k`, so `tan(delta_ff) = L * k` (`+k` left curve → `+delta_ff` left steer).
- **Speed handling & sensor validity:** `speed_mps` is validated (`>= 0`, finite) on every `steer()` call and unused in the steering law; `sensor_valid=False` returns neutral steering `0.0` rad without trusting error or curvature fields.
- **Fair-comparison compatibility:** shares `Controller`, `Observation`, steering limits, and `SimulationEngine` execution path with `BaselineLKAController`, while keeping `CandidateLKAConfig` independent from `BaselineLKAConfig`.

## Extension points for later phases
- Sensor faults: wrap or replace `LaneSensor.observe` (it already carries `sensor_valid`).
- Controllers: subclass `controller.base.Controller`; baseline and candidate share the interface.
- Safety Oracle: consume the `SimulationResult.telemetry` DataFrame only.

## Interface changes versus Phase 1
- `SimulationConfig` gained two fields with defaults (backward compatible).
- No other Phase 1 interface changed. `SimulationStatus.ERROR` is now produced by `SimulationEngine.run`.

## Open decisions
`road_type` allowed values (still only checked as non-empty), S-curves and other scenario generation (Phase 3+).
