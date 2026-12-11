# TrustDrive – Project Status

## Current phase

- **Phase 1 – Project foundation: COMPLETE** (verified locally on Windows; checkpoint `b2ad16e`).
- **Phase 1 cleanup: COMPLETE** – integration test, `ARCHITECTURE.md`, and `CHANGELOG.md`.
- **Phase 2 – 2D driving simulator: COMPLETE** (commit `685ab89`).
- **Phase 3 – Baseline LKA controller: COMPLETE** (commit `7d5841e`).
- **Phase 4 – Candidate LKA controller: COMPLETE** (commit `423c7f5`).
- **Phase 5 – Scenario Generator: COMPLETE** (commit `60437d6`).
- **Phase 6 – Fault Injection: COMPLETE** (commit `1f91a0d`).
- **Phase 7 – Risk Engine: COMPLETE** (commit `23362f4`).
- **Phase 8 – Safety Oracle: COMPLETE** (commit `147af68`).
- **Phase 9 – Baseline vs Candidate Comparison: COMPLETE** (commits `b8b7de5`, `28f5672`).
- **Phase 10 – Release gates & suite-level release recommendation: IMPLEMENTED AND LOCALLY VERIFIED** (`release/`, `tests/test_release_gates.py`, and docs are currently local and uncommitted above `28f5672` on branch `phase-2-simulation`).
- **Phase 11 – Streamlit dashboard integration: PENDING.**
- **Phase 12 – Final validation, documentation & demo polish: PENDING.**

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

### Phase 4
- `utils/data_models.py` – added `curvature: float = 0.0` to `Observation` (backward compatible default).
- `simulator/sensor.py` – `LaneSensor.observe()` now populates `Observation.curvature` from `road.curvature_1pm`.
- `controller/_common.py` – shared `wrap_angle` and `require_finite_number` helpers reused by baseline and candidate controllers without altering baseline behavior.
- `controller/candidate_lka.py` – `CandidateLKAConfig` (frozen dataclass) and `CandidateLKAController(Controller)` implementing a curvature-aware feedback controller combining kinematic curvature feedforward with lateral and heading error feedback:
  `delta_ff = atan(wheelbase_m * curvature)`,
  `delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`,
  `steering = clamp(delta_ff + delta_fb, -max_steering_angle_rad, +max_steering_angle_rad)`
  with defaults `k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m, `max_steering_angle_rad = 0.5` rad, and `name = "candidate_lka"`.
- `controller/__init__.py` – exports `CandidateLKAConfig` and `CandidateLKAController` alongside Phase 3 symbols.
- `controller/run_candidate.py` – headless CLI runner (`python -m controller.run_candidate`) supporting straight/curved roads, configurable errors/gains/wheelbase/duration, and `--save-csv`.
- `tests/test_candidate_lka.py` – 51 unit, closed-loop straight/curved tracking, feedforward/feedback sign, saturation, angle-wrapping, reset, determinism, fair-comparison compatibility, architecture-independence, and CLI tests.

### Phase 5
- `scenarios/presets.py` – `PresetDefinition`, six approved presets (`S1`–`S6`), `get_presets()`, `get_preset()`, and `get_preset_name()`, returning independent `ScenarioConfig` instances.
- `scenarios/generator.py` – approved parameter ranges/levels, `derive_road_type()`, `validate_scenario()`, `validate_random_params()`, streaming/materialized 540-combination parameter grid (`iter_grid_scenarios()`, `generate_grid_scenarios()`), seeded random generator (`generate_random_scenarios()` using dedicated `random.Random(seed)`), and CLI (`python -m scenarios.generator`).
- `scenarios/serialization.py` – versioned JSON serialization (`SCHEMA_VERSION = 1`, `ScenarioBundle`, `save_scenarios()`, `load_scenario_bundle()`, `load_scenarios()`, `default_scenarios_dir()`, `default_scenario_path()`) with strict validation, metadata/seed preservation, and overwrite protection (`overwrite=False` default).
- `scenarios/__init__.py` – public package exports for presets, generation, validation, and JSON serialization.
- `tests/test_scenarios.py` – unit, grid, seeded-random reproducibility, validation, JSON serialization/error-handling, CLI, independence, and baseline/candidate controller integration tests.

### Phase 6
- `faults/config.py` – centralized `FaultDefaults` (`DEFAULT_FAULT_CONFIG`) with SI units and documented reasoning (`start_time_s=2.0`, `duration_s=2.0`, `lateral_bias_m=0.35`, `heading_bias_rad=0.03`, `curvature_bias_1pm=0.0025`, `missing_data_fill_mode="nan"`, `missing_data_dropout_probability=1.0`, `signal_delay_s=0.10`, `random_seed=42`) plus numeric/string validation helpers.
- `faults/models.py` – `FaultType`, `FaultActivation` (time, step, lateral/heading error, distance, curvature triggers with finite-duration latching), `SensorBiasFault`, `MissingDataFault`, `SignalDelayFault`, `FaultInjectionConfig` (master and per-scenario enable/disable via `scenario_ids` / `disabled_scenario_ids`), and dict/JSON serialization helpers.
- `faults/injector.py` – `FaultInjector`, `FaultEvent`, and `FaultStepReport` implementing deterministic step-cached fault lifecycle tracking and multi-fault composition (`Signal Delay -> Sensor Bias -> Missing Data`).
- `faults/sensor.py` – `FaultyLaneSensor` standalone wrapper around any `LaneSensor`-compatible `.observe(state)` sensor.
- `faults/__init__.py` – public package exports for fault configuration, models, injector, and sensor wrapper.
- `simulator/telemetry.py` – added `FAULT_TELEMETRY_COLUMNS` and `ALL_TELEMETRY_COLUMNS` while preserving `TELEMETRY_COLUMNS` (9 columns) when fault injection is omitted; updated `TelemetryRecorder` and `save_telemetry_csv()`.
- `simulator/engine.py`, `simulator/__init__.py` – added optional `faults` parameter to `SimulationEngine` and `run_simulation`, keeping physical off-road termination strictly on ground-truth road errors while logging fault activation, deactivation, and observation effects.
- `tests/test_faults.py` – 31 unit and closed-loop tests covering all three fault types, activation/deactivation, durations, invalid configurations, determinism, multiple faults, disabled/per-scenario controls, both LKA controllers, physics separation, and telemetry/CSV persistence.

### Phase 7
- `analysis/risk_config.py` – master risk weights (`0.40 * S + 0.25 * L + 0.15 * E + 0.20 * P`), `REQUIRED_TELEMETRY_COLUMNS`, and configurable `RiskEngineConfig` / `DEFAULT_RISK_CONFIG` with documented illustrative prototype thresholds.
- `analysis/risk_models.py` – `FactorName`, `FactorBreakdown`, `TelemetrySummary`, `RiskAssessment`, `RiskValidationError`, and `InsufficientDataError` with JSON-ready `.to_dict()` serialization.
- `analysis/risk_engine.py` – deterministic, explainable `RiskEngine` (`evaluate()`, `evaluate_batch()`) and `evaluate_risk()` normalizing Severity, Likelihood, Exposure, and Propagation into `[0.0, 1.0]`, using `true_*` ground-truth columns when fault telemetry is present, and rejecting `ERROR`/missing/corrupted inputs safely.
- `analysis/__init__.py` – public package exports for the Risk Engine.
- `tests/test_risk_engine.py` – unit and integration tests covering formula weights, normalization, config validation, serialization, invalid/missing/insufficient data handling, fault-injection scoring, CSV round-trips, and package independence.

### Phase 8
- `validation/oracle_config.py` – `SafetyOracleConfig` and `DEFAULT_ORACLE_CONFIG` defining configurable illustrative prototype thresholds for `R`, `S`, `L`, `P`, lane-departure fraction, early termination, and data completeness.
- `validation/oracle_models.py` – `SafetyOutcome` (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), `RuleEvaluation`, `SafetyDecision` (with strict invariants and `.to_dict()` JSON serialization), `OracleValidationError`, and `InsufficientAssessmentError`.
- `validation/safety_oracle.py` – deterministic, explainable `SafetyOracle` (`evaluate()`, `evaluate_batch()`, `evaluate_run()`, `evaluate_runs_batch()`) plus `evaluate_safety()` and `evaluate_run_safety()`, supporting explicit `PASS` when no rules fire, `REVIEW_REQUIRED` for elevated factors or unmeasured curvature, `BLOCK_RELEASE` for hard violations, and `fail_closed=True/False` bridging over Phase 7 errors.
- `validation/__init__.py` – public package exports for the Safety Oracle.
- `tests/test_safety_oracle.py` – 25 unit and integration tests covering config validation, explicit `PASS` and decision invariants, half-open boundaries, factor overrides, invalid/missing data, `fail_closed` behavior, deterministic batch order, all 12 clean `S1`–`S6` runs, faulted runs, CSV round-trips, and package isolation.

### Phase 9
- `comparison/config.py`, `comparison/models.py`, `comparison/metrics.py`, `comparison/comparator.py` – pure deterministic comparison engine, `ComparisonConfig`, `ExecutionConditions` (SHA-256 `condition_fingerprint`), `RunMetrics` (SI physical-truth, ZOH metrics, `fault_activated`, `first_fault_activation_time_s`), recursive finite-float validation (`_clean_json_value`), `MetricDelta`, `RiskAndOracleComparison`, `ScenarioComparison`, `BatchComparisonSummary`, and `UnfairComparisonError`.
- `comparison/runner.py`, `comparison/run_comparison.py`, `comparison/__init__.py` – paired scenario execution runner (`ComparisonRunner`, `compare_scenario`, `compare_scenarios`, `save_comparison_json` under `data/comparisons/`), lazy PEP 562 exports preserving pure-module isolation, and headless CLI (`python -m comparison.run_comparison`).
- `tests/test_comparison.py` – 19 unit, fairness, `ERROR`/corrupted-timestamp fail-closed, stochastic-fault determinism, state-triggered fault activation, `S1`–`S6` / fault trade-offs, `both_blocked`, ZOH math, boundary precedence, nested non-finite rejection, Phase 5 JSON bundle, `BatchComparisonSummary` JSON serialization, package isolation, and CLI tests.

### Phase 10
- `release/config.py` – `RELEASE_SCHEMA_VERSION = 1`, frozen validated `ReleaseGateConfig`, `DEFAULT_RELEASE_CONFIG`, `default_releases_dir()`, and `default_release_path()`.
- `release/models.py` – immutable `ReleaseOutcome` (`PASS < REVIEW_REQUIRED < BLOCK_RELEASE`), `GateRuleResult`, `RegressionFinding`, `CoverageSummary`, `ScenarioGateReport`, `ReleaseDecision` (`MappingProxyType` `outcome_counts`, strict invariant/precedence verification), and `ReleaseValidationError`.
- `release/evaluator.py` – deterministic, explainable `ReleaseGateEvaluator` and `evaluate_release_gates()` consuming Phase 9 `ScenarioComparison` / `BatchComparisonSummary` results, enforcing absolute candidate safety (including Phase 8 `SafetyOracle` re-verification), baseline-relative multi-domain regression checks without masking, unique-scenario coverage/evidence sufficiency gates, and strict batch outcome precedence.
- `release/serialization.py`, `release/__init__.py` – strict JSON serialization (`release_decision_to_json()` with `allow_nan=False`, `save_release_json()` under `data/releases/` with `overwrite=False`) and clean headless package exports.
- `tests/test_release_gates.py` – 10 comprehensive tests covering config/model invariants, empty batches, comparative-winner vs. absolute-safety blocking, `ERROR`/early termination, precedence and optional scenarios, per-domain regression masking prevention, coverage gates, real Phase 9 `S1`–`S6`/fault integration + determinism + JSON persistence, and subprocess import isolation.

## Current working features

- Evaluate suite-level controller release readiness (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`) over Phase 9 comparison batches via `release.ReleaseGateEvaluator` / `release.evaluate_release_gates`, combining independent Phase 8 Safety Oracle checks, baseline-relative regression gates, and scenario coverage rules with JSON export under `data/releases/`.

- Compare `BaselineLKAController` and `CandidateLKAController` fairly and deterministically under identical Phase 5 scenarios, simulation settings, and Phase 6 fault configurations via `comparison.ComparisonRunner` / `comparison.compare_scenario` / `python -m comparison.run_comparison`.

- Produce deterministic, explainable safety decisions (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`) from Phase 7 `RiskAssessment` results or simulation runs via `validation.SafetyOracle` / `validation.evaluate_safety` / `validation.evaluate_run_safety`.

- Evaluate deterministic, explainable risk scores (`R = 100 * (0.40S + 0.25L + 0.15E + 0.20P)`) with normalized `S`, `L`, `E`, `P` factor breakdowns from simulation telemetry and optional `ScenarioConfig` via `analysis.RiskEngine` / `analysis.evaluate_risk`.

- Inject repeatable **Sensor Bias**, **Missing Data**, and **Signal Delay** faults (individually or composed) into closed-loop simulations with `BaselineLKAController` and `CandidateLKAController`, with per-scenario enable/disable and fault activation/deactivation telemetry.
- Generate driving scenarios via presets (`S1`–`S6`), the 540-combination parameter grid, or seeded random sampling (`python -m scenarios.generator`), save/load them as validated JSON under `data/scenarios/`, and reuse saved scenarios across both controllers.
- Run scenarios using any controller implementing the `Controller` interface, without requiring Pygame.
- Run autonomous closed-loop lane-keeping simulations with `BaselineLKAController` (`python -m controller.run_baseline`) and `CandidateLKAController` (`python -m controller.run_candidate`) on straight and constant-curvature roads.
- Access simulation telemetry as a Pandas DataFrame.
- Save simulation results as CSV.
- Drive manually in the Pygame viewer.
- View vehicle state, speed, steering, and lane errors.

The Streamlit dashboard (`app.py`) still displays only the Phase 1 page.

## Verification

Verified on the development Windows machine (see `PHASE_10_PROGRESS.md` and `PHASE_9_PROGRESS.md` for details):

- Full `pytest` suite (`395 passed`, including `10 passed` in `tests/test_release_gates.py`), `compileall`, and `git diff --check` executed after Phase 10 implementation and review fixes (Phase 10 changes are local and uncommitted above `28f5672` on `phase-2-simulation`).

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

- Candidate LKA is a speed-independent curvature feedforward + proportional feedback controller:
  - `speed_mps` is validated (negative and non-finite values are rejected) but not used in the steering calculation.
  - When `observation.sensor_valid=False`, the controller applies a neutral steering fallback (`0.0` rad), which does not guarantee vehicle safety.
  - Discrete explicit Euler integration in the simulator causes a small residual steady-state lateral offset on curves (e.g. `-0.0140` m at curvature `0.01` 1/m, `speed=20` m/s, `dt=0.02` s) compared to `-0.1956` m for the baseline controller.
  - Feedforward relies on `observation.curvature` matching the road curvature and configured `wheelbase_m` matching the vehicle model.

- Prototype status: TrustDrive is a simplified 2D SIL proof of concept with illustrative thresholds and comparison tolerances; it is **not** certified and **not** production-ready.
- Phase 9 serialization & CLI scope: `comparison/` supports JSON serialization (`.to_dict()` / `save_comparison_json()`) but has no typed deserialization (`from_dict()` / `load_comparison_json()`) yet; `ControllerComparator.summarize_batch()` allows duplicate `scenario_id` entries if passed manually; `comparison/run_comparison.py` has no `--faults` flag and ignores `--scenario-id` with `--preset` or `--all-presets`.

- Phase 10 scope: `release/` thresholds (`ReleaseGateConfig`) are illustrative prototype settings requiring Phase 12 empirical calibration; provides JSON serialization (`release_decision_to_json`, `save_release_json`) without typed deserialization (`from_dict`) or a standalone CLI module.

## Pending features

- **Phase 11:** Streamlit dashboard integration (`app.py`, `PENDING`).
- **Phase 12:** Final end-to-end validation, calibration, documentation, and demo polish (`PENDING`).

## Next phase

Review and commit the local Phase 10 release gate implementation on `phase-2-simulation` (keeping `simulator/rendering.py.backup` untouched), then proceed to **Phase 11** (Streamlit dashboard integration) and **Phase 12** (final integration, calibration, and demo polish).
