# Phase 6 Progress – Fault Injection

## Phase 6 objectives

Implement a configurable, repeatable, simulator-compatible sensor fault-injection system in `faults/` supporting:

- Three required fault types: **Sensor Bias**, **Missing Data**, and **Signal Delay**.
- Configurable activation conditions (`time`, `step`, `abs_lateral_error`, `abs_heading_error`, `distance_x`, `abs_curvature`) and configurable durations (`duration_s > 0` or `None` for indefinite).
- Per-scenario enable/disable controls (`enabled`, `scenario_ids`, `disabled_scenario_ids`, and per-fault `enabled`).
- Telemetry recording of fault activation, deactivation, active state, and ground-truth vs. observed sensor values.
- Full backward compatibility when fault injection is disabled (`faults=None`), preserving all Phase 1–5 behavior and `TELEMETRY_COLUMNS`.
- Clean separation from underlying vehicle physics and full compatibility with both `BaselineLKAController` and `CandidateLKAController`.

## Current Git branch and starting commit

- **Branch:** `phase-2-simulation`
- **Starting commit:** `60437d6` (`Phase 5: Implement scenario generator`)
- **Untracked pre-existing backup file (left untouched):** `simulator/rendering.py.backup`

## Architecture and integration decisions

1. **Dependency isolation (`faults/` depends only on `utils/`):**
   - `faults/config.py`, `faults/models.py`, `faults/injector.py`, and `faults/sensor.py` import only from `utils` and the Python standard library—never `simulator`, `controller`, `scenarios`, `pygame`, or `streamlit`.
   - `FaultyLaneSensor` wraps any sensor object providing `.observe(VehicleState) -> Observation` via duck typing, preserving the Phase 2–4 extension point without introducing circular imports.
2. **Physics separation (`SimulationEngine`):**
   - `SimulationEngine` continues to evaluate ground-truth lane geometry with `LaneSensor` (`Road.lane_errors`), and off-road early termination (`abs(lateral_error) > lane_width/2 + offroad_margin_m`) always uses the **true** physical lateral error—never biased, delayed, or zero-filled sensor values.
   - `FaultInjector` transforms only the `Observation` returned to the controller and recorded in observation telemetry columns (`lateral_error_m`, `heading_error_rad`, `sensor_valid`).
   - `FaultInjector.apply()` caches its report per `step_count`, so repeated `engine.observe()` calls at the same step never double-advance delay history, RNG state, or lifecycle events.
3. **Backward-compatible telemetry recording (`simulator/telemetry.py`):**
   - `TELEMETRY_COLUMNS` (9 columns) remains unchanged. When `SimulationEngine(..., faults=None)` is used, telemetry has the exact 9 standard columns.
   - When `faults` is supplied to `SimulationEngine` or `run_simulation`, `TelemetryRecorder(include_fault_columns=True)` appends `FAULT_TELEMETRY_COLUMNS`:
     - `fault_active` (`bool`)
     - `active_faults` (`str`, comma-separated active `fault_id`s)
     - `fault_activated` (`str`, `fault_id`s transitioning to active at that step)
     - `fault_deactivated` (`str`, `fault_id`s transitioning to inactive at that step)
     - `true_lateral_error_m`, `true_heading_error_rad`, `true_curvature_1pm` (ground-truth pre-fault readings)
   - `save_telemetry_csv()` and `save_result_csv()` write `TELEMETRY_COLUMNS` plus any `FAULT_TELEMETRY_COLUMNS` present in the DataFrame.
4. **Multiple fault composition order:**
   - Within a step, active faults compose deterministically in pipeline order:
     1. **Signal Delay:** selects `history[max(0, step - max_active_delay_steps)]`.
     2. **Sensor Bias:** sums all active `lateral_bias_m`, `heading_bias_rad`, and `curvature_bias_1pm` offsets.
     3. **Missing Data:** if any active missing-data fault drops the sample, sets `sensor_valid=False` and populates readings according to `fill_mode` (`"nan"`, `"zero"`, or `"hold_last"`).

## Centralized fault defaults (`faults/config.py`)

Defined in `FaultDefaults` / `DEFAULT_FAULT_CONFIG` using TrustDrive SI units (`m`, `s`, `rad`, `1/m`):

| Parameter | Default | Units | Reasoning |
|---|---|---|---|
| `start_time_s` | `2.0` | `s` | 100 steps at `0.02` s (`40` m at `20` m/s); allows initial transient settling while still activating in short `5` s tests |
| `duration_s` | `2.0` | `s` | 100 steps at `0.02` s; long enough to observe steady-state/open-loop/lag effects and deactivates at `4.0` s for recovery in `5` s runs |
| `lateral_bias_m` | `0.35` | `m` | 10 % of `DEFAULT_CONFIG.lane_width_m` (`3.5` m) / 20 % of half-lane; clear tracking shift without immediate step-1 off-road exit |
| `heading_bias_rad` | `0.03` | `rad` | ~1.72 deg; matches Phase 5 discrete `DISCRETE_HEADING_ERRORS_RAD` perturbation scale |
| `curvature_bias_1pm` | `0.0025` | `1/m` | Matches Phase 5 gentle curve magnitude; exercises `CandidateLKAController` feedforward sensitivity |
| `missing_data_fill_mode` | `"nan"` | — | Explicitly marks unavailable readings with `NaN` alongside `sensor_valid=False` (supports `"nan"`, `"zero"`, `"hold_last"`) |
| `missing_data_dropout_probability` | `1.0` | — | Deterministic continuous outage by default; `< 1.0` uses isolated `random.Random(seed)` |
| `signal_delay_s` | `0.10` | `s` | Exact 5-step delay at `0.02` s (50 Hz), representing 100 ms perception latency (`2.0` m travel at `20` m/s) |
| `random_seed` | `42` | — | Aligned with `DEFAULT_CONFIG.random_seed` |

## Files created and modified

### Created
- `faults/config.py`
- `faults/models.py`
- `faults/injector.py`
- `faults/sensor.py`
- `tests/test_faults.py`
- `PHASE_6_PROGRESS.md`

### Modified
- `faults/__init__.py`
- `simulator/telemetry.py`
- `simulator/engine.py`
- `simulator/__init__.py`
- `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`

## Tests executed and results

- `.\.venv\Scripts\python.exe -m pytest tests\test_faults.py -q` → **31 passed in 3.52s**
- `.\.venv\Scripts\python.exe -m pytest -q` → **315 passed in 17.55s** (284 existing Phase 1–5 tests + 31 new Phase 6 tests)
- `.\.venv\Scripts\python.exe -m compileall -q faults simulator controller scenarios utils tests` → exit code 0

## Known limitations

- Signal delay is quantized to integer simulation timesteps (`round(delay_s / time_step_s)` steps) and requires `delay_s >= time_step_s`; sub-step fractional interpolation is not implemented.
- Threshold-based `FaultActivation` modes latch once and deactivate after `duration_s` (one-shot lifecycle per fault instance; periodic re-triggering requires separate fault entries).
- `FaultyLaneSensor` tracks steps internally on each `.observe()` call, whereas `SimulationEngine` binds `FaultInjector` directly to `engine.step_count` and `engine.time_s` so ground-truth off-road termination and repeated `observe()` calls stay synchronized.
- Safety Oracle, risk scoring, baseline-vs-candidate comparison, release gates, and Streamlit UI remain for Phases 7–9.
