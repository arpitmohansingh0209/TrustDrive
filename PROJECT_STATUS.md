# TrustDrive – Project Status

## Current phase

- **Phase 1 – Project foundation: COMPLETE** (verified locally on Windows; checkpoint `b2ad16e`).
- **Phase 1 cleanup: COMPLETE** – integration test, `ARCHITECTURE.md`, and `CHANGELOG.md`.
- **Phase 2 – 2D driving simulator: IMPLEMENTED AND LOCALLY VERIFIED.**
- Phase 2 is on branch `phase-2-simulation`. Final review and push are pending.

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

## Current working features

- Run scenarios using any controller implementing the `Controller` interface, without requiring Pygame.
- Access simulation telemetry as a Pandas DataFrame.
- Save simulation results as CSV.
- Drive manually in the Pygame viewer.
- View vehicle state, speed, steering, and lane errors.

The Streamlit dashboard (`app.py`) still displays only the Phase 1 page.

## Verification

Verified on the development Windows machine:

- **145 tests passed in 6.63 seconds** using `pytest -v`.
- `python -m compileall -q simulator controller utils` completed without errors.
- Pygame simulator launched successfully and its redesigned interface was visually reviewed.
- Sensor validation and configuration finite-number tests passed.

A final `git diff --check` and review of the remaining uncommitted changes are still required before pushing.

## Known issues / limitations

- Constant speed; no tyre slip, vehicle-body dimensions, or actuator delay.
- Supports straight and constant-curvature roads only.
- Off-road termination is a simplified rear-axle check:
  `abs(lateral_error) > lane_width/2 + offroad_margin_m`.
- Arc length from `Road.project` wraps after half a lap on curved roads (drawing only).
- `road_type` is only checked as non-empty; `from_dict` still hard-codes its required keys.
- Pygame wheels may be unavailable for the newest Python versions; use Python 3.10–3.12.

## Pending features

LKA controllers, scenario generation, fault injection, Safety Oracle, risk scoring, version comparison, release recommendation (PASS / REVIEW REQUIRED / BLOCK RELEASE), and full dashboard.

## Next phase

Phase 3 – Baseline LKA controller. Begin only after Phase 2 final review and sign-off.
