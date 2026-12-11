# Changelog

Phase 1 cleanup, Phase 2, Phase 3, Phase 4, Phase 5, Phase 6, Phase 7, Phase 8, Phase 9, Phase 10, Phase 11, and Phase 12 are kept in separate sections.

## Phase 12 – Final Validation, Project Readiness & Visual Polish

### New files
- `PHASE_12_HANDOVER.md`: Final project handover containing verified end-to-end validation results, refreshed palette specification, 5–10 minute live demo guide, technical evaluator Q&A, and known limitations.

### Modified files
- `.streamlit/config.toml`, `dashboard/theme.py`, `dashboard/assets/viewport_3d.html`: Refreshed the dashboard theme to a brighter, higher-contrast Proving-Ground slate palette (`#181C22` background, `#222831` surface, `#2C3440` elevated, `#3D4756` border, `#F5F7FA` primary text, `#B8C1CC` secondary text, `#FF9124` Candidate amber, `#CBD5E1` Baseline titanium, `#2ECC71` PASS, `#FACC15` REVIEW, `#F45B5B` BLOCK) plus styled `st.metric` cards.
- `tests/test_dashboard_service.py`, `tests/test_dashboard_charts.py`: Updated theme/chart background assertions for the refreshed palette.
- `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`: Updated documentation to reflect Phase 11 commit `0285e74` and Phase 12 final readiness.

### Important technical notes
- Zero Phase 1–10 simulation, controller, fault, risk, oracle, comparison, or release-gate formulas or thresholds were modified.
- `simulator/rendering.py.backup` remains untouched and untracked.

## Phase 11 – Interactive Streamlit Dashboard

### New & modified files
- `.streamlit/config.toml`, `dashboard/__init__.py`, `dashboard/theme.py`, `dashboard/service.py`, `dashboard/scene_3d.py`, `dashboard/charts.py`, `dashboard/guide.py`, `dashboard/views.py`, `app.py`
- `dashboard/assets/three.min.js` (`0.147.0` / `r147`, MIT), `dashboard/assets/LICENSE-three.txt`, `dashboard/assets/viewport_3d.html`
- `tests/test_dashboard_service.py` (11), `tests/test_scene_3d.py` (6), `tests/test_dashboard_charts.py` (7), `tests/test_app.py` (8), `tests/test_dashboard_guide.py` (14)
- `PROJECT_STATUS.md`, `PHASE_11_HANDOVER.md`
- Commit: `0285e74` – Phase 11: Implement interactive Streamlit dashboard (441 passed).

## Phase 10 – Release Gates

### New files
- `release/config.py`: `RELEASE_SCHEMA_VERSION = 1`, frozen validated `ReleaseGateConfig` (coverage, regression review/block thresholds, `prototype_assumptions()`), `DEFAULT_RELEASE_CONFIG`, `default_releases_dir()`, and `default_release_path()`.
- `release/models.py`: immutable, JSON-serializable release models (`ReleaseOutcome`, `GateRuleResult`, `RegressionFinding`, `CoverageSummary`, `ScenarioGateReport`, `ReleaseDecision` with `MappingProxyType` `outcome_counts`) and `ReleaseValidationError`.
- `release/evaluator.py`: `ReleaseGateEvaluator` and `evaluate_release_gates()` implementing Category A (absolute candidate safety + Phase 8 `SafetyOracle` re-verification), Category B (baseline-relative regression gates across risk, `S`/`L`/`P`, comparable `E`, lateral/heading tracking, margins, departure, steering, completion, post-fault error, and state-triggered fault activation asymmetry), and Category C (empty batch, duplicates, missing mandatory/optional scenarios, minimum valid scenarios, and coverage ratios).
- `release/serialization.py`: `release_decision_to_json()` (`allow_nan=False`) and `save_release_json()` under `data/releases/` with `overwrite=False` default.
- `release/__init__.py`: clean public exports.
- `tests/test_release_gates.py`: 10 unit, integration, regression-masking, coverage, determinism, JSON serialization, and package isolation tests.
- `data/releases/.gitkeep` and `PHASE_10_PROGRESS.md`.

### Modified files
- `tests/test_health.py`: added `"release"` to `PACKAGES` and `"data/releases"` to `REQUIRED_PATHS`.
- `.gitignore`: ignore generated release JSON files under `data/releases/` while keeping `.gitkeep`.
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`, `HANDOVER.md`.

### Deleted files
None.

### Important technical changes
- Separates absolute candidate safety from baseline comparison wins so a candidate receiving `BLOCK_RELEASE` or `TERMINATED_EARLY`/`ERROR` cannot pass even when outperforming baseline.
- Enforces non-masking regression checks across all individual safety/tracking/control/fault domains (including `min_lane_margin_m` / `min_offroad_margin_m` drops and Candidate-only fault activation) even when total risk `R` improves.
- Preserves strict outcome precedence `PASS < REVIEW_REQUIRED < BLOCK_RELEASE`, maintains every `ScenarioGateReport` in `ReleaseDecision.scenario_reports`, and prevents duplicate scenarios from inflating coverage ratios.
- Verified with `.\.venv\Scripts\python.exe -m pytest -q`: **395 passed** (`10 passed` in `tests/test_release_gates.py`), `compileall` exited 0, and `git diff --check` clean (local and uncommitted above `28f5672` on `phase-2-simulation`).

## Phase 9 – Baseline vs Candidate Comparison

### New files
- `comparison/config.py`: `ComparisonConfig`, `DEFAULT_COMPARISON_CONFIG`, `COMPARISON_SCHEMA_VERSION`, `default_comparisons_dir()`, and `default_comparison_path()`.
- `comparison/models.py`: immutable, JSON-serializable comparison models (`ComparisonWinner`, `ExecutionConditions`, `RunMetrics`, `ControllerRunEvaluation`, `MetricDelta`, `TradeOffItem`, `RiskAndOracleComparison`, `ScenarioComparison`, `BatchComparisonSummary`) and `ComparisonValidationError` / `UnfairComparisonError`.
- `comparison/metrics.py`: `COMPARED_METRIC_SPECS`, `extract_run_metrics()`, and `compute_metric_deltas()` using physical ground-truth columns and zero-order hold (ZOH) time weighting.
- `comparison/comparator.py`: pure `ControllerComparator`, `compare_runs()`, and `compute_condition_fingerprint()` separating relative controller performance from absolute Safety Oracle verdicts and surfacing all trade-offs without hiding regressions.
- `comparison/runner.py`: `ComparisonRunner`, `compare_scenario()`, `compare_scenarios()`, and `save_comparison_json()` (under `data/comparisons/`).
- `comparison/run_comparison.py`: headless CLI runner (`python -m comparison.run_comparison`).
- `comparison/__init__.py`: lazy PEP 562 public exports preserving pure-module isolation.
- `tests/test_comparison.py`: unit, fairness, determinism, `S1`–`S6` / fault trade-offs, `both_blocked`, `ERROR`/fail-closed, Phase 5 JSON bundle, isolation, and CLI tests.
- `data/comparisons/.gitkeep` and `PHASE_9_PROGRESS.md`.

### Modified files
- `tests/test_health.py`: added `"comparison"` to `PACKAGES` and `"data/comparisons"` to `REQUIRED_PATHS`.
- `.gitignore`: ignore generated comparison JSON files under `data/comparisons/` while keeping `.gitkeep`.
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`.

### Deleted files
None.

### Important technical changes
- Guarantees identical scenario, simulation, controller-limit, and fault-injection conditions across paired Baseline and Candidate runs, raising `UnfairComparisonError` on mismatched custom controller configurations or unfair pre-executed runs.
- Preserves Phase 7 risk formula and Phase 8 Safety Oracle thresholds unchanged, omits non-meaningful Exposure `E` comparisons when durations or data validity differ (`exposure_comparable=False`), extracts per-run fault activation state and first activation timestamp (`fault_activated`, `first_fault_activation_time_s`), preserves decisive winner metrics and `final_abs_heading_error_rad` / `min_offroad_margin_m` visibility in trade-offs, enforces full telemetry interval, `COMPLETED` duration, and `scenario=None` fairness checks, and emits an explicit safety warning whenever both controllers receive `BLOCK_RELEASE`.
- **Local post-review reliability corrections (uncommitted on `phase-2-simulation` above `b8b7de5`):**
  - Updated `comparison/comparator.py` so pre-executed `SimulationStatus.ERROR` runs route cleanly to fail-closed `SafetyOracle` evaluation even when telemetry timestamps are non-uniform or corrupted, while non-`ERROR` `COMPLETED` runs still strictly enforce interval uniformity and expected simulation duration.
  - Updated `comparison/models.py` (`_clean_json_value()` / `_clean_json_mapping()`) to recursively validate nested mappings, lists, and tuples and reject `NaN`/`Inf` at any depth.
  - Updated `comparison/metrics.py` to use `expected_duration_s = num_steps * time_step_s` consistently as the `completion_fraction` denominator for both valid and `ERROR` runs.
  - Expanded `tests/test_comparison.py` (to 19 tests) covering mid-run `ERROR` (`>= 2` samples), `ERROR` with corrupted timestamps, disabled faults / `disabled_scenario_ids`, `COMPLETED` `both_blocked=True`, nested non-finite values, and `BatchComparisonSummary` JSON serialization.
  - Updated `PHASE_COMMANDS.md`, `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `CHANGELOG.md`, and `HANDOVER.md` (with Phases 10, 11, and 12 marked pending; prototype is not certified or production-ready).
- Verified after corrections with `.\.venv\Scripts\python.exe -m pytest -q`: **383 passed** (`19 passed` in `tests/test_comparison.py`), `compileall` exited 0, and `git diff --check` clean.

## Phase 8 – Safety Oracle

### New files
- `validation/oracle_config.py`: `SafetyOracleConfig` and `DEFAULT_ORACLE_CONFIG` defining configurable illustrative prototype thresholds for `R`, `S`, `L`, `P`, lane-departure fraction, early termination, and data completeness.
- `validation/oracle_models.py`: `SafetyOutcome` (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), `RuleEvaluation`, `SafetyDecision` (with strict invariant validation and `.to_dict()` JSON serialization), `OracleValidationError`, and `InsufficientAssessmentError`.
- `validation/safety_oracle.py`: deterministic, explainable `SafetyOracle` (`evaluate()`, `evaluate_batch()`, `evaluate_run()`, `evaluate_runs_batch()`) plus `evaluate_safety()` and `evaluate_run_safety()`.
- `tests/test_safety_oracle.py`: 25 unit and integration tests covering config validation, explicit `PASS`, invariants, boundaries, factor overrides, invalid/missing data, `fail_closed` behavior, deterministic batch ordering, all 12 clean `S1`–`S6` runs, faulted runs, CSV round-trips, and package isolation.
- `PHASE_8_PROGRESS.md`: Phase 8 design summary, threshold validation on `S1`–`S6`, prototype defaults, and verification results.

### Modified files
- `validation/__init__.py`: exported public Safety Oracle configuration, models, exceptions, and evaluation APIs.
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`.

### Deleted files
None.

### Important technical changes
- Interprets Phase 7 `RiskAssessment` results without altering the master risk formula `R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)` or factor normalization.
- Evaluates deterministic rules across simulation status (`TERMINATED_EARLY`), master risk `R` (`< 25.0` pass, `[25.0, 60.0)` review, `>= 60.0` block), individual factors `S`, `L`, `P` (without independently gating scenario `Exposure E`), lane-departure fraction, and data completeness (`curvature_available`, `min_pass_duration_s`).
- Supports `fail_closed=True` in `evaluate_run()` / `evaluate_runs_batch()` to return `BLOCK_RELEASE` (`data_sufficient=False`, `risk_score=None`, `assessment=None`) when Phase 7 rejects unscorable telemetry, while preserving `fail_closed=False` exception propagation and strict `evaluate()` validation.
- Verified with `.\.venv\Scripts\python.exe -m pytest -q`: **362 passed in 19.93s**, `compileall` exited 0, and `git diff --check` clean.

## Phase 7 – Risk Engine

### New files
- `analysis/risk_config.py`: fixed master weights (`0.40`, `0.25`, `0.15`, `0.20`), `REQUIRED_TELEMETRY_COLUMNS`, and configurable `RiskEngineConfig` / `DEFAULT_RISK_CONFIG` with documented illustrative prototype assumptions.
- `analysis/risk_models.py`: `FactorName`, `FactorBreakdown`, `TelemetrySummary`, `RiskAssessment`, `RiskValidationError`, and `InsufficientDataError` with `.to_dict()` JSON serialization.
- `analysis/risk_engine.py`: deterministic, explainable `RiskEngine` (`evaluate()`, `evaluate_batch()`) and `evaluate_risk()` normalizing S, L, E, and P into `[0.0, 1.0]` from validated physical and fault telemetry.
- `tests/test_risk_engine.py`: unit and integration tests for formula exactness, normalization, config validation, serialization, invalid/missing/insufficient input rejection, fault-injection scoring, CSV round-trips, and package independence.
- `PHASE_7_PROGRESS.md`: Phase 7 design summary, scoring methodology, prototype assumptions, and verification results.

### Modified files
- `analysis/__init__.py`: exported public Risk Engine models, config, exceptions, and `evaluate_risk()`.
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`.

### Deleted files
None.

### Important technical changes
- Implemented `R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)` with S, L, E, and P independently normalized to `[0.0, 1.0]` and explained via `FactorBreakdown` components, raw SI metrics, and rationales.
- Evaluated physical safety from `true_lateral_error_m` / `true_heading_error_rad` whenever fault telemetry is present so missing-data `NaN`/`zero` fills do not obscure physical excursions, while capturing fault and disturbance effects in `Propagation`.
- Enforced strict validation rejecting `SimulationStatus.ERROR`, empty/short telemetry, missing columns, partial fault columns, invalid timestamps/speeds/booleans, and `NaN` physical errors.
- Preserved full backward compatibility across Phases 1–6 with zero modifications to existing source packages.

## Phase 6 – Fault Injection

### New files
- `faults/config.py`: centralized `FaultDefaults` (`DEFAULT_FAULT_CONFIG`), `TIME_EPSILON_S`, and input validation helpers.
- `faults/models.py`: `FaultType`, `FaultActivation`, `SensorBiasFault`, `MissingDataFault`, `SignalDelayFault`, `FaultInjectionConfig`, and dict serialization/deserialization helpers.
- `faults/injector.py`: `FaultEvent`, `FaultStepReport`, and `FaultInjector` (deterministic lifecycle transitions, step caching, isolated seeded RNG, and `Delay -> Bias -> Missing Data` composition).
- `faults/sensor.py`: `FaultyLaneSensor` standalone wrapper around `.observe(state)` sensors.
- `tests/test_faults.py`: 31 unit and closed-loop integration tests covering all fault types, activation conditions, durations, invalid configurations, determinism, multiple faults, disabled/per-scenario controls, both LKA controllers, physics isolation, and telemetry/CSV persistence.
- `PHASE_6_PROGRESS.md`: Phase 6 design decisions, default configuration reasoning, limitations, and verification results.

### Modified files
- `faults/__init__.py`: exported public fault configuration, models, injector, and sensor wrapper APIs.
- `simulator/telemetry.py`: added `FAULT_TELEMETRY_COLUMNS` and `ALL_TELEMETRY_COLUMNS`, extended `TelemetryRecorder` (`include_fault_columns=False` default) and `save_telemetry_csv()` while keeping `TELEMETRY_COLUMNS` unchanged.
- `simulator/engine.py`, `simulator/__init__.py`: added optional `faults=None` parameter to `SimulationEngine` and `run_simulation`, keeping physical off-road termination on ground-truth road geometry and logging fault activation, deactivation, and observation effects.
- `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.

### Deleted files
None.

### Important technical changes
- Added configurable, reproducible sensor **Bias**, **Missing Data** (`"nan"`, `"zero"`, `"hold_last"`, plus optional seeded intermittent dropout), and **Signal Delay** faults with centralized SI defaults.
- Supported time, step, lateral-error, heading-error, distance, and curvature activation conditions with configurable durations (`duration_s > 0` or `None`) and per-scenario enable/disable (`FaultInjectionConfig`).
- Preserved full backward compatibility (`faults=None` produces exact 9-column `TELEMETRY_COLUMNS`) and verified compatibility with both `BaselineLKAController` and `CandidateLKAController`.
- Verified with `.\.venv\Scripts\python.exe -m pytest -q`: **315 passed in 17.55s** and `compileall` exited 0.

## Phase 5 – Scenario Generator

### New files
- `scenarios/presets.py`: six immutable predefined scenarios (`S1`–`S6`) with `get_presets()`, `get_preset()`, and `get_preset_name()`.
- `scenarios/generator.py`: approved parameter constants, `derive_road_type()`, `validate_scenario()`, `validate_random_params()`, `iter_grid_scenarios()`, `generate_grid_scenarios()` (540 combinations), `generate_random_scenarios()` (dedicated `random.Random(seed)`), and CLI (`python -m scenarios.generator`).
- `scenarios/serialization.py`: versioned JSON save/load (`SCHEMA_VERSION = 1`, `ScenarioBundle`, `save_scenarios()`, `load_scenario_bundle()`, `load_scenarios()`, `default_scenarios_dir()`, `default_scenario_path()`).
- `tests/test_scenarios.py`: 36 unit, grid, reproducibility, validation, serialization, CLI, independence, and controller integration tests.
- `PHASE_5_PROGRESS.md`: Phase 5 specification summary, design, usage, and verification log.

### Modified files
- `scenarios/__init__.py`: exported public scenario generation, preset, validation, and serialization APIs.
- `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.

### Deleted files
None.

### Important technical changes
- Supports strictly `straight` (`curvature == 0.0`) and constant-curvature `curved` (`|curvature| >= 1e-9`) roads without altering simulator physics or controller implementations.
- Implements all three required modes: 6 exact presets (`S1`–`S6`), full 540-combination parameter grid (`4 speeds × 5 curvatures × 3 lane widths × 3 lateral positions × 3 heading errors`), and seeded random generation (default 20 scenarios, explicit non-negative integer seed, isolated `random.Random(seed)`).
- Enforces versioned JSON serialization (`schema_version = 1`) preserving `ScenarioConfig` fields, `generation_mode`, `seed`, `scenario_count`, and `generation_settings`, with `overwrite=False` protection and strict load-time validation.
- Verified with `pytest -q`: **272 passed in 13.85s** and `python -m compileall -q scenarios controller simulator utils tests`.

## Phase 4 – Candidate LKA controller

### New files
- `controller/_common.py`: shared `wrap_angle` and `require_finite_number` controller helpers.
- `controller/candidate_lka.py`: `CandidateLKAConfig` and `CandidateLKAController` implementing `controller.base.Controller`.
- `controller/run_candidate.py`: headless CLI demo runner (`python -m controller.run_candidate`).
- `tests/test_candidate_lka.py`: unit, closed-loop straight/curved tracking, feedforward/feedback sign, saturation, angle-wrapping, determinism, fair-comparison compatibility, architecture-independence, and CLI tests (51 tests).
- `PHASE_4_PROGRESS.md`: incremental Phase 4 checkpoint and recovery log.

### Modified files
- `utils/data_models.py`: added `curvature: float = 0.0` field to `Observation` (backward compatible).
- `simulator/sensor.py`: `LaneSensor.observe()` now populates `Observation.curvature` from `road.curvature_1pm`.
- `controller/baseline_lka.py`: reuses shared `wrap_angle` and `require_finite_number` from `controller/_common.py` (baseline behavior, equations, and gains unchanged).
- `controller/__init__.py`: exported `CandidateLKAConfig` and `CandidateLKAController`.
- `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.

### Deleted files
None.

### Important technical changes
- Curvature-aware LKA controller combining kinematic curvature feedforward with lateral and heading error proportional feedback:
  `delta_ff = atan(wheelbase_m * curvature)`,
  `delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`,
  `steering = clamp(delta_ff + delta_fb, -limit, +limit)`.
- Default configuration (`k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m, `max_steering_angle_rad = 0.5` rad, `name = "candidate_lka"`) verified on straight and constant-curvature roads; reduces steady-state curved-road lateral offset at `k = 0.01` 1/m, `v = 20` m/s from `-0.1956` m (baseline) to `-0.0140` m.
- Input validation rejects non-`Observation` arguments, non-bool `sensor_valid`, negative or non-finite `speed_mps`, and non-finite error/curvature inputs; `sensor_valid=False` returns neutral steering (`0.0` rad).
- Verified with `pytest -q`: **236 passed in 10.71s** and `python -m compileall -q controller simulator utils tests`.

## Phase 3 – Baseline LKA controller

### New files
- `controller/baseline_lka.py`: `BaselineLKAConfig` and `BaselineLKAController` implementing `controller.base.Controller`.
- `controller/run_baseline.py`: headless CLI demo runner (`python -m controller.run_baseline`).
- `tests/test_baseline_lka.py`: unit, closed-loop straight/curved road, determinism, architecture-independence, and CLI tests (40 tests).
- `PHASE_3_PROGRESS.md`: incremental Phase 3 checkpoint and recovery log.

### Modified files
- `controller/__init__.py`: exported `BaselineLKAConfig` and `BaselineLKAController`.
- `PROJECT_STATUS.md`, `README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.

### Deleted files
None.

### Important technical changes
- Speed-independent, two-term proportional feedback controller using lateral and heading errors: `steering = clamp(-(k_lat * lateral_error + k_heading * wrap_angle(heading_error)), -limit, +limit)`.
- Default tuned gains (`k_lat = 0.15` rad/m, `k_heading = 1.2` rad/rad, `max_steering_angle_rad = 0.5` rad) verified on straight and constant-curvature roads without severe oscillation.
- Input validation rejects non-`Observation` arguments, non-bool `sensor_valid`, negative or non-finite `speed_mps` (validated, though speed is not used in the steering formula), and non-finite error inputs; `sensor_valid=False` uses a neutral steering fallback (`0.0` rad).
- Verified with `pytest -q`: **185 passed in 8.28s** and `python -m compileall -q controller simulator utils`.

## Phase 2 – 2D driving simulator

### New files
- `simulator/road.py`, `simulator/vehicle_model.py`, `simulator/sensor.py`, `simulator/telemetry.py`,
  `simulator/engine.py`, `simulator/rendering.py`, `simulator/manual_drive.py`
- `controller/base.py`
- `tests/test_road.py`, `tests/test_vehicle_model.py`, `tests/test_sensor.py`, `tests/test_telemetry.py`,
  `tests/test_engine.py`, `tests/test_integration_phase2.py`

### Modified files
- `utils/config.py`: added `max_steering_angle_rad = 0.5` and `offroad_margin_m = 0.5` (backward compatible)
- `tests/test_config.py`: added tests for the two new fields (existing tests unchanged)
- `simulator/__init__.py`, `controller/__init__.py`: public exports (previously empty)
- `ARCHITECTURE.md`, `README.md`, `PROJECT_STATUS.md`, `HANDOVER.md`

### Deleted files
None.

### Important technical changes
- Kinematic bicycle model with explicit Euler integration, rear-axle reference, steering clamp.
- Road geometry for straight and constant-curvature roads with the Phase 1 sign conventions.
- Telemetry schema fixed (`TELEMETRY_COLUMNS`), N steps -> N + 1 rows, CSV saving under `data/results/`.
- Simplified rear-axle off-road termination: `abs(lateral_error) > lane_width/2 + offroad_margin_m`.
- Pygame is only imported by the viewer modules, lazily, so the simulation runs without it.

### Phase 2 final review and verification

- Redesigned the Pygame viewer with a cinematic night-track interface.
- Added a clickable headlight toggle and refined the vehicle HUD and speed display.
- Added finite-speed validation to `LaneSensor`.
- Added tests for NaN and infinite vehicle speeds.
- Strengthened `SimulationConfig` validation to reject NaN and infinite numeric parameters.
- Final local Windows test run: **145 passed**.
- Python compilation check completed successfully.

## Phase 1 cleanup (documentation and test gap closure)
Added after Phase 1 was verified locally; no Phase 1 source code was changed.

### New files
- `ARCHITECTURE.md`
- `CHANGELOG.md`
- `tests/test_integration_phase1.py` (config + data models + logger integration test)

### Modified files
None.

## Phase 1 – Project foundation (commit `b2ad16e`)
Package structure, `utils/config.py`, `utils/data_models.py`, `utils/logger.py`, minimal
`app.py`, unit tests, README, PROJECT_STATUS and HANDOVER.
