# Phase 9 Progress – Baseline vs Candidate Comparison

## Phase 9 objectives

Build a fair, deterministic, headless comparison system in `comparison/` that evaluates `BaselineLKAController` and `CandidateLKAController` under identical Phase 5 scenarios, simulation parameters, fault injection configurations, Phase 7 Risk Engine scoring, and Phase 8 Safety Oracle verdicts, while separating relative controller performance from absolute Safety Oracle outcomes and surfacing all regressions and trade-offs transparently.

## Starting state

- **Branch:** `phase-2-simulation`
- **Starting commit:** `147af68` (`Phase 8: Implement Safety Oracle`)
- **Pre-existing untracked file (left untouched):** `simulator/rendering.py.backup`

## Architecture and package isolation

- Dedicated top-level `comparison/` package:
  - Pure comparison layer (`comparison/config.py`, `comparison/models.py`, `comparison/metrics.py`, `comparison/comparator.py`) depends only on `utils/`, `analysis/`, `validation/`, `numpy`, `pandas`, and stdlib. It never imports `simulator`, `controller`, `faults`, `scenarios`, `pygame`, or `streamlit`.
  - Execution & CLI layer (`comparison/runner.py`, `comparison/run_comparison.py`) composes `scenarios`, `controller`, `faults`, `simulator`, `analysis`, and `validation`, loaded lazily via `comparison/__init__.py` without importing `pygame` or `streamlit`.
- Phases 1–8 source packages (`utils`, `simulator`, `controller`, `scenarios`, `faults`, `analysis`, `validation`) and `app.py` were not modified.

## Key design decisions and fairness guarantees

1. **Identical-condition enforcement:**
   - `ComparisonRunner` validates and defensively clones `ScenarioConfig`, passes identical `SimulationConfig` to both runs, aligns default controllers to `sim_config.wheelbase_m` and `sim_config.max_steering_angle_rad`, raises `UnfairComparisonError` for mismatched custom controller configurations (`require_identical_conditions=True`), and instantiates fresh independent `FaultInjector` instances per run from the normalized `FaultInjectionConfig`.
   - `ExecutionConditions.condition_fingerprint` records a deterministic SHA-256 hash of canonicalized scenario, simulation, fault, risk, and oracle configurations.
   - `ControllerComparator.compare_runs()` verifies matching `scenario_id`, fault telemetry presence, initial pose/errors, uniform `dt == SimulationConfig.time_step_s` across every interval, paired timestamps, `COMPLETED` durations matching `SimulationConfig.num_steps * SimulationConfig.time_step_s`, and incompatible curvature / `Exposure E` when `scenario=None` (allowing unequal durations when a run ends with `TERMINATED_EARLY` or `ERROR`).
   - `RunMetrics` extracts `fault_activated` and `first_fault_activation_time_s` from telemetry so state-triggered fault differences are surfaced in trade-offs, explanations, and assumptions without falsely rejecting asymmetric fault activations as unfair.
   - `_extract_trade_offs()` exempts the decisive winning/losing metric from `tradeoff_rel_threshold` suppression and reports `final_abs_heading_error_rad` and `min_offroad_margin_m` alongside existing metrics.
2. **Relative performance vs. absolute Safety Oracle separation:**
   - `ComparisonWinner` (`candidate`, `baseline`, `tie`, `inconclusive`) ranks relative technical/safety performance across ordered tiers (run validity → simulation completion → Safety Oracle precedence → risk score `R` beyond `risk_tie_tolerance` → `rms_lateral_error_m` → `max_abs_lateral_error_m` → `rms_steering_rate_rps`).
   - Absolute Safety Oracle verdicts (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`) remain unmodified. When both controllers receive `BLOCK_RELEASE` (`both_blocked=True`), the comparison explicitly warns that neither controller is safe to release.
3. **Exposure comparability:**
   - `RiskAndOracleComparison` compares Exposure `E` (`exposure_comparable=True`) only when both runs have `data_sufficient=True` and equal simulated duration; otherwise `exposure_comparable=False`, `exposure_invariant=None`, and `factor_deltas["E"] = None`.
4. **Telemetry metric verification:**
   - Verified against `S1`–`S6` and faulted runs (`SensorBiasFault`, `MissingDataFault`, `SignalDelayFault`):
     - `S1`, `S2`: `TIE` (`PASS` / `PASS`, identical risk `2.3743` and `6.7505`).
     - `S3`, `S4`, `S6`: `CANDIDATE` relatively better (e.g., on `S4`, `R` improves `15.90 -> 15.00`, RMS lateral error drops `0.1966 -> 0.0318 m`, final lateral error drops `0.1973 -> 0.0155 m`).
     - `S5`: `BASELINE` relatively better on `rms_steering_rate_rps` (`0.0329` vs `0.0457 rad/s`, `+38.8%`) and peak heading error (`0.0390` vs `0.0446 rad`), while Candidate improves `Likelihood L` (`-8.1%`).
     - Curvature-bias fault on `S4` (`0.02` 1/m) exposes Candidate's feedforward sensitivity (`P` and `R` worsen vs. Baseline while `S` and `L` improve).
5. **Optional JSON persistence:**
   - `save_comparison_json()` stores serialized comparisons under `data/comparisons/` (git-ignored except `.gitkeep`) with overwrite protection (`overwrite=False` default) and `allow_nan=False`.

## Files created and modified

### Created
- `comparison/__init__.py`
- `comparison/config.py`
- `comparison/models.py`
- `comparison/metrics.py`
- `comparison/comparator.py`
- `comparison/runner.py`
- `comparison/run_comparison.py`
- `tests/test_comparison.py`
- `data/comparisons/.gitkeep`
- `PHASE_9_PROGRESS.md`

### Modified
- `tests/test_health.py` (added `"comparison"` package and `"data/comparisons"` path checks)
- `.gitignore` (ignore generated files in `data/comparisons/` while keeping `.gitkeep`)
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`

## Assumptions and known limitations

- `ComparisonConfig` tie tolerances (`risk_tie_tolerance=0.5`, `lateral_tie_tolerance_m=0.005`, `heading_tie_tolerance_rad=0.001`, `steering_rate_tie_tolerance_rps=0.01`, `tradeoff_rel_threshold=0.05`) are illustrative prototype settings.
- State-triggered faults (e.g., `abs_lateral_error`) share identical trigger rules across controllers; differing activation times are extracted (`fault_activated`, `first_fault_activation_time_s`) and surfaced in results/explanations rather than hidden or treated as unfair.
- Suite-level release gates (Phase 10) and Streamlit UI integration (`app.py`, Phase 11) are out of scope and remain unimplemented.
