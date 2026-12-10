# Phase 7 Progress – Risk Engine

## Phase 7 objectives

Implement a modular, deterministic, explainable Risk Engine in `analysis/` computing the fixed master risk formula:

`R = 100 × (0.40S + 0.25L + 0.15E + 0.20P)`

with normalized `[0.0, 1.0]` factor scores for **Severity (S)**, **Likelihood (L)**, **Exposure (E)**, and **Propagation (P)**, strict input validation for invalid/missing/insufficient telemetry, full backward compatibility with Phases 1–6, and no future-phase scope creep (no Safety Oracle, controller comparison, release gates, or Streamlit dashboard integration).

## Starting state

- **Branch:** `phase-2-simulation`
- **Starting commit:** `1f91a0d` (`Phase 6: Implement fault injection`)
- **Pre-existing untracked file (left untouched):** `simulator/rendering.py.backup`

## Architecture and dependency isolation

- `analysis/risk_config.py`, `analysis/risk_models.py`, `analysis/risk_engine.py`, and `analysis/__init__.py` depend only on `utils/` (`SimulationConfig`, `DEFAULT_CONFIG`, `ScenarioConfig`, `SimulationResult`, `SimulationStatus`), `numpy`, `pandas`, and the Python standard library.
- `analysis` never imports `simulator`, `controller`, `faults`, `scenarios`, `validation`, `pygame`, or `streamlit`.
- No Phase 1–6 source modules (`utils`, `simulator`, `controller`, `scenarios`, `faults`) were modified.
- `REQUIRED_TELEMETRY_COLUMNS` in `analysis/risk_config.py` matches `simulator.telemetry.TELEMETRY_COLUMNS` (9 columns), and is verified against `TELEMETRY_COLUMNS` by automated tests.

## Scoring methodology and prototype assumptions

> **Note:** All thresholds, reference scales, and sub-weights in `RiskEngineConfig` (`DEFAULT_RISK_CONFIG`) are **illustrative prototype assumptions** for the TrustDrive proof of concept, not automotive safety standards.

1. **Master formula (fixed):**
   - `R = 100 * (0.40 * S + 0.25 * L + 0.15 * E + 0.20 * P)`, bounded in `[0.0, 100.0]`.
   - Every factor (`S`, `L`, `E`, `P`) is normalized and clamped to `[0.0, 1.0]` before applying weights `(0.40, 0.25, 0.15, 0.20)`.
2. **Severity (`S`, weight `0.40`):**
   - Uses ground-truth physical errors (`true_lateral_error_m`, `true_heading_error_rad` when fault telemetry columns are present; otherwise `lateral_error_m`, `heading_error_rad`).
   - Normalizes peak `|e_lat|` relative to `half_lane_m = lane_width / 2` (`0.60` at lane boundary) and `offroad_limit_m = half_lane_m + offroad_margin_m` (`1.00` at/beyond off-road limit), combined with peak `|e_head|` (ref `0.35` rad), modulated by mean speed (base `0.70`, ref `30.0` m/s), with a speed-scaled floor (`>= 0.85`) when `SimulationStatus.TERMINATED_EARLY` occurs.
3. **Likelihood (`L`, weight `0.25`):**
   - Combines warning-zone time fraction (`|e_lat| > 0.50 * half_lane_m`), lane-departure time fraction (`|e_lat| > half_lane_m`), RMS lateral error ratio (`rms(|e_lat|) / half_lane_m`), and control pressure (heading warning `> 0.10` rad and steering saturation `>= 0.95 * max_steering_angle_rad`), with an off-road floor (`>= 0.85`, rising for earlier departures) on `TERMINATED_EARLY`.
4. **Exposure (`E`, weight `0.15`):**
   - Captures scenario operating demand from mean speed (ref `30.0` m/s, weight `0.45`), road curvature magnitude `|curvature|` (ref `0.010` 1/m, weight `0.35`), and lane narrowness (`2.5..3.7` m, weight `0.20`).
   - When `ScenarioConfig` is omitted, `lane_width_m` defaults to `SimulationConfig.lane_width_m` and curvature uses `true_curvature_1pm` if present (else `0.0`), with explicit notes appended to `RiskAssessment.assumptions`.
5. **Propagation (`P`, weight `0.20`):**
   - Captures closed-loop fault and disturbance propagation across four components: active-fault / invalid-sensor fraction (`0.30`), physical lateral error growth beyond initial or pre-fault baseline (`0.35`), sensor-vs-truth discrepancy / dropout (`0.20`), and RMS steering rate `|d(delta)/dt|` (ref `1.0` rad/s, weight `0.15`).
6. **Safe invalid/missing/insufficient data handling:**
   - Rejects wrong types (`TypeError`), mismatched `scenario_id` or `true_curvature_1pm`, `SimulationStatus.ERROR`, `< min_samples` (default `2`) rows, missing required columns, partial fault columns, non-increasing/negative timestamps, negative speed, invalid booleans, `NaN` physical errors, or `NaN` observed values when `sensor_valid=True` (`InsufficientDataError` / `RiskValidationError`).

## Files created and modified

### Created
- `analysis/risk_config.py`
- `analysis/risk_models.py`
- `analysis/risk_engine.py`
- `tests/test_risk_engine.py`
- `PHASE_7_PROGRESS.md`

### Modified
- `analysis/__init__.py`
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`

## Known limitations

- Single-run evaluation only; cross-run/cross-controller comparison, Safety Oracle pass/fail rules, release gates (`PASS` / `REVIEW REQUIRED` / `BLOCK RELEASE`), and Streamlit UI integration remain for Phases 8–9.
- When `ScenarioConfig` is omitted and `FAULT_TELEMETRY_COLUMNS` are absent, road curvature is not stored in standard 9-column telemetry and is assumed `0.0` 1/m (explicitly logged in `assumptions`).
- Prototype thresholds and reference values are illustrative and will require calibration if domain requirements change.
