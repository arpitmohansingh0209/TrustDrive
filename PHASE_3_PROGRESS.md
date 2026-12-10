# Phase 3 Progress – Baseline LKA Controller

## Current phase and task

- **Phase:** Phase 3 – Baseline Lane Keeping Assist (LKA) Controller
- **Status:** COMPLETE (including final documentation and terminology refinements; awaiting user review for any Git operations).

## Implementation decisions

- Preserved all Phase 1 and Phase 2 modules, simulator physics, and manual Pygame driving workflow.
- Preserved strict dependency hierarchy: `utils <- controller <- simulator` (no Pygame, Streamlit, or `simulator` imports in `controller/baseline_lka.py`).
- Implemented `BaselineLKAConfig` (frozen dataclass) and `BaselineLKAController(Controller)` in `controller/baseline_lka.py`, exported from `controller/__init__.py`.
- Implemented a speed-independent, two-term proportional feedback controller using lateral and heading errors (SI units, radians):
  `steering = clamp(-(k_lat * lateral_error + k_heading * wrap_angle(heading_error)), -max_steering_angle_rad, +max_steering_angle_rad)`
- Tuned gains verified across straight and curved roads:
  - `k_lat = 0.15` rad/m
  - `k_heading = 1.2` rad/rad
  - `max_steering_angle_rad = 0.5` rad (`DEFAULT_CONFIG.max_steering_angle_rad`)
- Speed handling: `speed_mps` is validated on every `steer()` call (negative and non-finite values are rejected), but speed is currently NOT used in the steering calculation (speed-independent feedback baseline).
- Neutral steering fallback: when `observation.sensor_valid` is `False`, the controller returns `0.0` rad without trusting error values (neutral steering does not guarantee vehicle safety). Invalid types, negative speed, or non-finite inputs raise `TypeError` / `ValueError`.
- Added headless CLI runner `controller/run_baseline.py` (`python -m controller.run_baseline`).

## Files created

- `PHASE_3_PROGRESS.md`
- `controller/baseline_lka.py`
- `controller/run_baseline.py`
- `tests/test_baseline_lka.py`

## Files modified

- `controller/__init__.py`
- `controller/baseline_lka.py` (docstring and comment terminology refinement; zero logic/numerical changes)
- `tests/test_baseline_lka.py` (comment terminology refinement; zero test logic/assertion changes)
- `PROJECT_STATUS.md`
- `README.md`
- `ARCHITECTURE.md`
- `CHANGELOG.md`

## Completed tasks

- [x] Inspect repository documentation and existing source modules.
- [x] Verify baseline test suite (`145 passed`).
- [x] Create initial `PHASE_3_PROGRESS.md` recovery checkpoint.
- [x] Implement `BaselineLKAConfig` and `BaselineLKAController` in `controller/baseline_lka.py`.
- [x] Export `BaselineLKAConfig` and `BaselineLKAController` in `controller/__init__.py`.
- [x] Create headless demo CLI in `controller/run_baseline.py`.
- [x] Tune and verify controller gains on straight and curved roads (`k_lat=0.15`, `k_heading=1.2`).
- [x] Write comprehensive unit and closed-loop tests in `tests/test_baseline_lka.py` (40 tests).
- [x] Complete documentation refinements:
  - [x] Corrected controller terminology to "two-term proportional feedback controller using lateral and heading errors".
  - [x] Replaced "safe fallback" with "neutral steering fallback" without claiming safety guarantees.
  - [x] Documented speed validation (`speed_mps` validated, negative/non-finite rejected) and speed-independent steering calculation.
- [x] Verify full test suite (`185 passed in 8.42s`), `compileall` (exit code 0), and `git diff --check` (exit code 0).
- [x] Update `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, and `PHASE_3_PROGRESS.md`.

## Pending tasks

- [ ] User review and Git commit/push (intentionally left to user per Git safety rules).

## Known bugs / remaining limitations

- None observed.
- Baseline controller is a speed-independent, two-term proportional feedback controller without curvature feedforward or integral action, so constant-curvature roads retain a small steady-state lateral offset proportional to curvature (e.g. `-0.1956 m` at `curvature=0.01` 1/m, `speed=20` m/s).
- When `observation.sensor_valid` is `False`, the controller uses a neutral steering fallback (`0.0` rad), which does not guarantee vehicle safety.
- Phase 2 simulator assumptions remain (constant speed, no tyre slip, no actuator lag, rear-axle-only off-road check).

## Latest test command and actual result

- Test command: `.\.venv\Scripts\python.exe -m pytest -q` -> **185 passed in 8.42s** (exit code 0).
- Compileall command: `.\.venv\Scripts\python.exe -m compileall -q controller simulator utils` -> **exit code 0** (no errors).
- Diff check command: `git diff --check` -> **exit code 0** (no whitespace/conflict marker issues).

## Last successfully completed milestone

- Phase 3 final documentation refinements and verification complete.

## Exact next actions

- User reviews diff and approves Git commit/push before starting Phase 4.

## Unresolved design decisions

- None.
