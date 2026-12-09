# TrustDrive – Project Status

## Current phase
- **Phase 1 – Project foundation: COMPLETE** (verified locally on Windows; checkpoint `b2ad16e`).
- **Phase 1 cleanup: DONE** – `tests/test_integration_phase1.py`, `ARCHITECTURE.md`, `CHANGELOG.md`.
- **Phase 2 – 2D driving simulator: IMPLEMENTED, PENDING LOCAL VERIFICATION.** Not marked complete: real
  `python -m pytest` and visual verification of the Pygame viewer have not been done yet (see Verification).

## Completed work
### Phase 1
Package structure, `SimulationConfig`, data models, logger, minimal Streamlit page, tests, README.
### Phase 2
- `simulator/road.py` – straight and constant-curvature roads, centreline, two boundaries, lateral/heading errors.
- `simulator/vehicle_model.py` – kinematic bicycle model, rear axle, explicit Euler, steering clamp (±0.5 rad).
- `simulator/sensor.py` – noise-free `LaneSensor` returning `Observation` (invalid input raises, never zeroed).
- `simulator/telemetry.py` – `TELEMETRY_COLUMNS`, recorder, CSV saving to `data/results/`.
- `simulator/engine.py` – `SimulationEngine`, `run_simulation`, early termination, deterministic runs.
- `controller/base.py` – `Controller` interface (no LKA controllers).
- `simulator/rendering.py`, `simulator/manual_drive.py` – Pygame top-down viewer with keyboard steering.
- `utils/config.py` – added `max_steering_angle_rad`, `offroad_margin_m`.
- Tests for road, vehicle model, sensor, telemetry, engine, config additions, Phase 1 and Phase 2 integration.

## Current working features
Run a scenario with any `Controller` without Pygame, get telemetry as a DataFrame, save it as CSV, drive manually in
a Pygame window (viewer pending visual verification). The dashboard (`app.py`) still shows only the Phase 1 page.

## Pending features
LKA controllers, scenario generation, fault injection, Safety Oracle, risk scoring, version comparison, release
recommendation (PASS / REVIEW REQUIRED / BLOCK RELEASE), full dashboard.

## Verification
Executed in the development sandbox (no internet; pytest, pygame and streamlit not installable) with a throwaway
pytest stand-in: **141 passed, 2 failed, 1 skipped**.
- Failed: `import pygame` and `import streamlit` in `tests/test_health.py` (packages missing in the sandbox).
- Skipped: headless Pygame renderer test (needs Pygame).
- Viewer/launcher code paths were also run against a fake `pygame` module (catches Python errors only).

**Not yet verified (needs the Windows machine):** real `python -m pytest`, the headless renderer test, and the visual
check of `python -m simulator.manual_drive`. The Pygame renderer is NOT claimed to work until verified.

## Known issues / limitations
- Constant speed, no tyre slip, no body dimensions, no actuator delay; straight or constant-curvature roads only.
- Off-road termination is a simplified rear-axle check: `abs(lateral_error) > lane_width/2 + offroad_margin_m`.
- Arc length from `Road.project` wraps after half a lap on curved roads (drawing only).
- `road_type` is only checked as non-empty; `from_dict` still hard-codes its required keys.
- `pygame` wheels may be unavailable for the newest Python versions; use 3.10–3.12.

## Next phase
After Phase 2 local sign-off: Phase 3 (to be specified by you).
