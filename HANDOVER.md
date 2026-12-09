# TrustDrive – Master Project Handover

## 1. Project Identity

**Project:** TrustDrive  
**Title:** Risk-Based Virtual Validation for Software-Defined Vehicles  
**Platform:** AI-assisted Software-in-the-Loop (SIL) validation platform.

## 2. Project Objective

Build a virtual vehicle validation platform for Lane Keeping Assist (LKA).

The platform should simulate vehicle behaviour, generate driving scenarios, inject faults, evaluate safety risks and determine whether a scenario is safe for release.

Expected validation outcomes:
- PASS
- REVIEW REQUIRED
- BLOCK RELEASE

## 3. Technology Stack

- Python
- NumPy
- Pandas
- Matplotlib
- Pygame
- Streamlit
- Pytest

## 4. Development Environment

- OS: Windows
- IDE: VS Code
- Python: 3.12 (recommended)
- Environment: Project-specific `.venv`
- Version control: Git

Never install project dependencies into the existing Anaconda environment.

## 5. Current Project Status

**Phase 1 – Project Foundation: COMPLETE** (Git checkpoint `b2ad16e`; real pytest and Streamlit verified locally).

**Phase 1 cleanup: DONE** (separate commit): `tests/test_integration_phase1.py`, `ARCHITECTURE.md`, `CHANGELOG.md`.

**Phase 2 – 2D Driving Simulator: IMPLEMENTED, NOT YET SIGNED OFF.**
Implemented: road geometry (straight / constant curvature), kinematic bicycle model (rear axle, explicit Euler,
steering clamp), noise-free lane sensor, telemetry + CSV saving, simulation engine with a pluggable `Controller`
interface, Pygame viewer and keyboard launcher (`python -m simulator.manual_drive`).

Verification actually performed (development sandbox, no internet, no pytest/pygame/streamlit installed):
- All test functions were run with a throwaway pytest stand-in: 141 passed, 2 failed, 1 skipped.
  The 2 failures are only `import pygame` / `import streamlit` in `test_health.py` (not installed in the sandbox).
  The skip is the headless Pygame renderer test (needs Pygame).
- The viewer and launcher code paths were executed against a fake `pygame` module only to catch Python errors.

**Still required on the Windows machine before Phase 2 can be marked complete:**
1. `python -m pytest` with real pytest (all tests, including the headless renderer test, must pass).
2. `python -m simulator.manual_drive` and visual confirmation: road, two boundaries, dashed centreline, vehicle
   orientation, HUD values, keyboard steering, early termination when leaving the road.
3. Optional: `python -m simulator.manual_drive --curvature 0.01`.

The Pygame renderer has NOT been visually verified.

## 6. Existing Architecture

- `simulator/` – `road.py`, `vehicle_model.py`, `sensor.py`, `telemetry.py`, `engine.py`, `rendering.py`, `manual_drive.py`.
- `controller/` – `base.py` (`Controller` interface only; no LKA controllers yet).
- `scenarios/` – Scenario generation (empty, later phase).
- `faults/` – Fault injection (empty, later phase).
- `validation/` – Safety validation (empty, later phase).
- `analysis/` – Results analysis (empty, later phase).
- `utils/` – Shared configuration, models and logging.
- `tests/` – Automated tests.
- `data/` – Scenario and result storage.
- `app.py` – Streamlit interface (does not use the simulator yet).

See `ARCHITECTURE.md` for dependency rules, coordinate frames, equations, data flow and extension points.

### Phase 2 implementation decisions
- Reference point is the rear axle; steering positive = left; explicit Euler at `time_step_s`; constant speed.
- `SimulationConfig` gained `max_steering_angle_rad = 0.5` and `offroad_margin_m = 0.5` (illustrative, backward compatible).
- Off-road termination is a simplified rear-axle check only:
  `abs(lateral_error) > lane_width / 2 + offroad_margin_m` (ignores vehicle body dimensions).
- Telemetry columns: `time_s, x_m, y_m, heading_rad, speed_mps, lateral_error_m, heading_error_rad, sensor_valid,
  steering_angle_rad`. Row = state and observation at `t_k` plus the steering applied from `t_k`; the final row is the
  terminal state and repeats the last steering command; N steps give N + 1 rows.
- `LaneSensor.observe` is the single hook where Phase 4 sensor faults should be inserted. Invalid values raise
  `ValueError`; they are never replaced by zero.
- Pygame is imported lazily and only by `rendering.py` / `manual_drive.py`; `import simulator` never needs Pygame.
- Test doubles (`ConstantSteering`, `SimpleFeedback`) live in `tests/` and are NOT LKA controllers.
- `wrap_angle` lives in `simulator/road.py` and is shared with the vehicle model (single implementation).

### Known limitations (Phase 2)
- Speed is constant; no tyre slip, actuator delay or body dimensions; roads are straight or constant curvature only.
- On a curved road `Road.project` returns an arc length that wraps after half a lap (used only for drawing).
- Keyboard steering is rate-limited for smooth manual testing and runs at about `1 / time_step_s` frames per second.
- `road_type` is still only checked as non-empty.

## 7. Important Development Rules

1. Develop strictly phase by phase.
2. Never skip a phase or silently implement future-phase features.
3. Inspect existing code before modifying it.
4. Reuse existing data models and configuration.
5. Maintain consistent naming and interfaces across modules.
6. Avoid duplicate classes and unnecessary files.
7. Write meaningful unit and integration tests.
8. Never remove working functionality to fix an unrelated issue.
9. Update README, PROJECT_STATUS and CHANGELOG when appropriate.
10. Provide a clear handover after every phase.
11. Do not mark a phase complete until its acceptance criteria are verified.
12. Do not claim tests passed unless they were actually executed.

## 8. Hardware Scope

TrustDrive is currently a software-only virtual validation platform.

Do not introduce physical hardware implementation into the current scope.

## 9. Next Step

1. Complete the Phase 2 local verification listed in section 5, then mark Phase 2 complete in `PROJECT_STATUS.md`.
2. Phase 3 has not been specified. Likely direction (an expectation, not a requirement): baseline and candidate LKA
   controllers implementing `controller.base.Controller`, plus scenario generation. Do not begin Phase 3 until its
   specification and acceptance criteria are agreed.

Git: Phase 1 cleanup and Phase 2 are separate commits; keep later phases equally separate.

## 10. AI Handover Instructions

Before starting any new phase:

1. Read this HANDOVER.md.
2. Read PROJECT_STATUS.md.
3. Read README.md.
4. Inspect the existing source code.
5. Understand previous phase interfaces.
6. Identify dependencies and integration requirements.
7. Present the implementation plan.
8. Wait for approval before expanding scope.

The goal is a reliable, modular and fully integrated TrustDrive platform, not disconnected code generated independently for each phase.