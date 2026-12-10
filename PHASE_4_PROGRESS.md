# Phase 4 Progress – Candidate LKA Controller

## Phase objective

Implement a second Lane Keeping Assist (LKA) controller (`CandidateLKAController`) using a classical curvature-aware feedback control law (curvature feedforward + lateral-error and heading-error feedback), while keeping the Phase 3 `BaselineLKAController` behavior and configuration unchanged.

## Current Git branch and starting commit

- **Branch:** `phase-2-simulation`
- **Starting commit:** `7d5841e` (`Phase 3: Implement baseline LKA controller`)
- **Untracked pre-existing backup file (left untouched):** `simulator/rendering.py.backup`

## Files inspected

- Documentation: `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `PHASE_3_PROGRESS.md`, `HANDOVER.md`, `PHASE_COMMANDS.md`
- Controller: `controller/__init__.py`, `controller/base.py`, `controller/baseline_lka.py`, `controller/run_baseline.py`
- Simulator: `simulator/road.py`, `simulator/vehicle_model.py`, `simulator/sensor.py`, `simulator/telemetry.py`, `simulator/engine.py`
- Utils: `utils/__init__.py`, `utils/config.py`, `utils/data_models.py`
- Tests: `tests/test_baseline_lka.py`, `tests/test_sensor.py`, `tests/test_data_models.py`, `tests/test_engine.py`, `tests/test_telemetry.py`, `tests/test_road.py`, `tests/test_vehicle_model.py`, `tests/test_integration_phase1.py`, `tests/test_integration_phase2.py`, `tests/test_health.py`, `tests/test_config.py`

## Architecture decisions

1. **Coordinate and sign conventions verified against `simulator/road.py` and `simulator/vehicle_model.py`:**
   - World frame: `+x` forward, `+y` left, heading `psi` counter-clockwise from `+x`.
   - Kinematic bicycle model (rear-axle reference): `dpsi/dt = (v / L) * tan(delta)`, so positive steering `delta` turns LEFT.
   - Road geometry: `theta(s) = k * s`, so positive curvature `k > 0` turns LEFT.
   - Steady-state curvature matching requires `(v / L) * tan(delta_ff) = v * k`, giving `delta_ff = atan(L * curvature)` (positive for left turn, negative for right turn, zero for straight road).
   - Feedback signs: positive `lateral_error` (left of centre) and positive `heading_error` (pointing left of lane tangent) require negative (rightward) steering: `delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`.
   - Total command: `delta_command = clamp(delta_ff + delta_fb, -max_steering_angle_rad, +max_steering_angle_rad)`.
2. **Observation extension (smallest backward-compatible change):**
   - Added `curvature: float = 0.0` to `utils.data_models.Observation` (4th field with default `0.0`).
   - Updated `LaneSensor.observe(state)` in `simulator/sensor.py` to populate `curvature=self._road.curvature_1pm`.
   - `TELEMETRY_COLUMNS` in `simulator/telemetry.py` remains unchanged.
3. **Shared controller validation & angle-wrapping utilities:**
   - Extracted `wrap_angle` and `require_finite_number` into `controller/_common.py` so both `baseline_lka.py` and `candidate_lka.py` share one implementation without importing `simulator` and without changing `BaselineLKAController` behavior, equations, or gains.
4. **Candidate controller independence & defaults:**
   - `CandidateLKAConfig` (frozen dataclass) and `CandidateLKAController(Controller)` in `controller/candidate_lka.py`, exported via `controller/__init__.py`.
   - Default configuration: `k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m (`DEFAULT_CONFIG.wheelbase_m`), `max_steering_angle_rad = 0.5` rad (`DEFAULT_CONFIG.max_steering_angle_rad`), `name = "candidate_lka"`.
   - Speed-independent control law (`speed_mps` validated as finite and `>= 0` on every `steer()` call).
   - `sensor_valid=False` uses neutral steering fallback (`0.0` rad), matching Phase 3.

## Implementation checklist

- [x] MILESTONE 1: Inspect repository, verify conventions, and create `PHASE_4_PROGRESS.md`.
- [x] MILESTONE 2: Extend `Observation` & `LaneSensor` with `curvature`, extract shared controller helpers, implement `CandidateLKAConfig` & `CandidateLKAController`, and export via `controller/__init__.py`.
- [x] MILESTONE 3: Implement CLI runner `controller/run_candidate.py`.
- [x] MILESTONE 4: Add comprehensive tests in `tests/test_candidate_lka.py` (51 tests).
- [x] MILESTONE 5: Run full test suite (`pytest -q`) and `compileall` check.
- [x] MILESTONE 6: Update `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, and `PHASE_4_PROGRESS.md`.
- [x] MILESTONE 7: Final code review and `git status` / `git diff --check` verification (no commit/push).

## Files created and modified

### Created
- `PHASE_4_PROGRESS.md`
- `controller/_common.py`
- `controller/candidate_lka.py`
- `controller/run_candidate.py`
- `tests/test_candidate_lka.py`

### Modified
- `utils/data_models.py`
- `simulator/sensor.py`
- `controller/baseline_lka.py`
- `controller/__init__.py`
- `PROJECT_STATUS.md`
- `README.md`
- `ARCHITECTURE.md`
- `CHANGELOG.md`

## Tests executed and results

- Full test suite: `.\.venv\Scripts\python.exe -m pytest -q` -> **236 passed in 10.71s** (185 existing Phase 1–3 tests + 51 new Phase 4 tests; exit code 0).
- Compile check: `.\.venv\Scripts\python.exe -m compileall -q controller simulator utils tests` -> **exit code 0**.
- CLI verification:
  - `.\.venv\Scripts\python.exe -m controller.run_candidate` -> `status=completed`, `final_lat=+0.0000m`, `final_head=+0.0000rad`.
  - `.\.venv\Scripts\python.exe -m controller.run_candidate --curvature 0.01 --lateral -0.8 --heading 0.05` -> `status=completed`, `final_lat=-0.0140m`, `final_head=+0.0020rad`.

## Current known issues

- None observed.
- Known limitations: speed-independent steering law (`speed_mps` validated `>= 0` and finite, not used in steering formula); `sensor_valid=False` neutral steering fallback (`0.0` rad) does not guarantee safety; discrete explicit Euler integration leaves a small steady-state lateral offset on curves (`-0.0140` m at `k=0.01`, `v=20` m/s, `dt=0.02` s); feedforward relies on accurate `Observation.curvature` and `wheelbase_m`.

## Exact next steps

- User reviews changes and authorizes Git commit/push when ready.

## Last completed milestone

- **MILESTONE 7** — Final review, full test suite, documentation, and verification complete (no Git commit or push performed).
