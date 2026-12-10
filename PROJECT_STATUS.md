# TrustDrive – Project Status

## Current phase

- **Phase 1 – Project foundation: COMPLETE** (verified locally on Windows; checkpoint `b2ad16e`).
- **Phase 1 cleanup: COMPLETE** – integration test, `ARCHITECTURE.md`, and `CHANGELOG.md`.
- **Phase 2 – 2D driving simulator: IMPLEMENTED AND LOCALLY VERIFIED.**
- **Phase 3 – Baseline LKA controller: COMPLETE** (locally verified on Windows; pending Git review/commit by user).

## Completed work

### Phase 1
Package structure, `SimulationConfig`, data models, logger, minimal Streamlit page, tests, and README.

### Phase 2
- `simulator/road.py` – straight and constant-curvature roads, centreline, two boundaries, lateral/heading errors.
- `simulator/vehicle_model.py` – kinematic bicycle model, rear axle, explicit Euler integration, steering clamp (±0.5 rad).
- `simulator/sensor.py` – noise-free `LaneSensor` returning `Observation`; invalid and non-finite inputs are rejected.
- `simulator/telemetry.py` – `TELEMETRY_COLUMNS`, recorder, CSV saving to `data/results/`.
- `simulator/engine.py` – `SimulationEngine`, `run_simulation`, early termination, deterministic runs.
- `controller/base.py` – controller interface; no LKA controller implemented yet.
- `simulator/rendering.py`, `simulator/manual_drive.py` – redesigned Pygame viewer with keyboard steering and clickable headlight toggle.
- `utils/config.py` – steering limit, off-road margin, and finite-number validation.
- Tests for road, vehicle model, sensor, telemetry, engine, configuration, and Phase 1/Phase 2 integration.

### Phase 3
- `controller/baseline_lka.py` – `BaselineLKAConfig` (frozen dataclass) and `BaselineLKAController(Controller)` implementing a two-term proportional feedback controller using lateral and heading errors:
  `steering = clamp(-(k_lat * lateral_error + k_heading * wrap_angle(heading_error)), -max_steering_angle_rad, +max_steering_angle_rad)`
  with default tuned gains `k_lat = 0.15` rad/m, `k_heading = 1.2` rad/rad, and `max_steering_angle_rad = 0.5` rad. `speed_mps` is validated (negative and non-finite values are rejected) but is not used in the steering calculation (speed-independent feedback baseline).
- `controller/__init__.py` – exports `Controller`, `BaselineLKAConfig`, and `BaselineLKAController`.
- `controller/run_baseline.py` – headless CLI runner (`python -m controller.run_baseline`) using `SimulationEngine` / `run_simulation` without Pygame.
- `tests/test_baseline_lka.py` – 40 unit, closed-loop straight/curved simulation, determinism, architecture-independence, and CLI tests.

## Current working features

- Run scenarios using any controller implementing the `Controller` interface, without requiring Pygame.
- Run autonomous closed-loop lane-keeping simulations with `BaselineLKAController` (`python -m controller.run_baseline`) on straight and constant-curvature roads.
- Access simulation telemetry as a Pandas DataFrame.
- Save simulation results as CSV.
- Drive manually in the Pygame viewer.
- View vehicle state, speed, steering, and lane errors.

The Streamlit dashboard (`app.py`) still displays only the Phase 1 page.

## Verification

Verified on the development Windows machine:

- **185 tests passed in 8.28 seconds** using `pytest -q` (145 existing Phase 1/2 tests + 40 new Phase 3 tests).
- `python -m compileall -q controller simulator utils` completed without errors.
- `python -m controller.run_baseline` verified on straight and curved roads without Pygame.
- Sensor validation and configuration finite-number tests passed.

## Known issues / limitations

- Constant speed; no tyre slip, vehicle-body dimensions, or actuator delay.
- Supports straight and constant-curvature roads only.
- Off-road termination is a simplified rear-axle check:
  `abs(lateral_error) > lane_width/2 + offroad_margin_m`.
- Arc length from `Road.project` wraps after half a lap on curved roads (drawing only).
- `road_type` is only checked as non-empty; `from_dict` still hard-codes its required keys.
- Pygame wheels may be unavailable for the newest Python versions; use Python 3.10–3.12.
- Baseline LKA is a speed-independent two-term proportional feedback controller using lateral and heading errors without curvature feedforward or integral action:
  - Curved roads retain a small steady-state lateral offset proportional to curvature (e.g. ~0.196 m at curvature `0.01` 1/m).
  - `speed_mps` is validated (negative and non-finite values are rejected) but not used in the steering calculation.
  - When `observation.sensor_valid=False`, the controller applies a neutral steering fallback (`0.0` rad), which does not guarantee vehicle safety.

## Pending features

Candidate LKA controllers, scenario generation, fault injection, Safety Oracle, risk scoring, version comparison, release recommendation (PASS / REVIEW REQUIRED / BLOCK RELEASE), and full dashboard.

## Next phase

Phase 4 – Candidate LKA controller and comparison.
