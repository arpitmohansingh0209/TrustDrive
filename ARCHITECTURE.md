# TrustDrive – Architecture

Target workflow: generate scenario → run LKA controller → inject fault → detect unsafe
behaviour → compare software versions → release recommendation (PASS / REVIEW REQUIRED /
BLOCK RELEASE). Simplified 2D simulation, synthetic scenarios, illustrative thresholds only.

## Modules (state after Phase 10)

| Module | State | Responsibility |
|---|---|---|
| `utils/config.py` | implemented | `SimulationConfig` (frozen), `DEFAULT_CONFIG`. Phase 2 added `max_steering_angle_rad` (0.5) and `offroad_margin_m` (0.5) |
| `utils/data_models.py` | implemented (Phase 1, updated Phase 4) | `VehicleState`, `ScenarioConfig`, `Observation` (Phase 4 added `curvature: float = 0.0`), `SimulationStatus`, `SimulationResult` |
| `utils/logger.py` | implemented (Phase 1) | `configure_logging()`, `get_logger()` |
| `simulator/road.py` | Phase 2 | `Road` (straight / constant curvature), centreline, boundaries, `project`, `lane_errors`; `wrap_angle` |
| `simulator/vehicle_model.py` | Phase 2 | `KinematicBicycleModel` (rear axle, explicit Euler, steering clamp) |
| `simulator/sensor.py` | Phase 2 (updated Phase 4) | `LaneSensor.observe(VehicleState) -> Observation` (noise-free; Phase 4 populates `curvature`) |
| `simulator/telemetry.py` | Phase 2 (updated Phase 6) | `TELEMETRY_COLUMNS`, `FAULT_TELEMETRY_COLUMNS`, `ALL_TELEMETRY_COLUMNS`, `TelemetryRecorder`, CSV saving helpers |
| `simulator/engine.py` | Phase 2 (updated Phase 6) | `SimulationEngine`, `run_simulation` (optional `faults` injection; ground-truth physical off-road termination) |
| `simulator/rendering.py` | Phase 2 | `Camera` (pure maths), `Renderer` (Pygame, draw-only) |
| `simulator/manual_drive.py` | Phase 2 | keyboard test launcher: `python -m simulator.manual_drive` |
| `controller/base.py` | Phase 2 | `Controller` abstract interface |
| `controller/_common.py` | Phase 4 | Shared controller helpers (`wrap_angle`, `require_finite_number`) |
| `controller/baseline_lka.py` | Phase 3 | `BaselineLKAConfig`, `BaselineLKAController` (two-term proportional feedback controller using lateral and heading errors) |
| `controller/candidate_lka.py` | Phase 4 | `CandidateLKAConfig`, `CandidateLKAController` (curvature feedforward + lateral/heading feedback controller) |
| `controller/run_baseline.py` | Phase 3 | Headless baseline LKA runner: `python -m controller.run_baseline` |
| `controller/run_candidate.py` | Phase 4 | Headless candidate LKA runner: `python -m controller.run_candidate` |
| `scenarios/presets.py` | Phase 5 | `PresetDefinition`, six predefined scenarios (`S1`–`S6`), `get_presets()`, `get_preset()` |
| `scenarios/generator.py` | Phase 5 | Grid (`540` combinations) and seeded random (`random.Random(seed)`) generation, validation, CLI (`python -m scenarios.generator`) |
| `scenarios/serialization.py` | Phase 5 | Versioned JSON save/load (`schema_version=1`) under `data/scenarios/` with overwrite protection |
| `faults/config.py` | Phase 6 | Centralized `FaultDefaults`, `DEFAULT_FAULT_CONFIG`, `TIME_EPSILON_S`, validation helpers |
| `faults/models.py` | Phase 6 | `FaultType`, `FaultActivation`, `SensorBiasFault`, `MissingDataFault`, `SignalDelayFault`, `FaultInjectionConfig` |
| `faults/injector.py` | Phase 6 | `FaultEvent`, `FaultStepReport`, `FaultInjector` (stateful step-cached lifecycle & multi-fault composition) |
| `faults/sensor.py` | Phase 6 | `FaultyLaneSensor` standalone sensor wrapper |
| `analysis/risk_config.py` | Phase 7 | Master risk weights (`0.40/0.25/0.15/0.20`), `RiskEngineConfig`, `DEFAULT_RISK_CONFIG`, `REQUIRED_TELEMETRY_COLUMNS` |
| `analysis/risk_models.py` | Phase 7 | `FactorName`, `FactorBreakdown`, `TelemetrySummary`, `RiskAssessment`, `RiskValidationError`, `InsufficientDataError` |
| `analysis/risk_engine.py` | Phase 7 | `RiskEngine`, `evaluate_risk()` (deterministic S, L, E, P normalization and validation) |
| `validation/oracle_config.py` | Phase 8 | `SafetyOracleConfig`, `DEFAULT_ORACLE_CONFIG` (illustrative prototype safety gates and completeness rules) |
| `validation/oracle_models.py` | Phase 8 | `SafetyOutcome`, `RuleEvaluation`, `SafetyDecision`, `OracleValidationError`, `InsufficientAssessmentError` |
| `validation/safety_oracle.py` | Phase 8 | `SafetyOracle`, `evaluate_safety()`, `evaluate_run_safety()` (deterministic rule evaluation, fail-closed `evaluate_run`) |
| `comparison/config.py` | Phase 9 | `ComparisonConfig`, `DEFAULT_COMPARISON_CONFIG`, `default_comparisons_dir()`, `default_comparison_path()` |
| `comparison/models.py` | Phase 9 | `ComparisonWinner`, `ExecutionConditions`, `RunMetrics`, `ControllerRunEvaluation`, `MetricDelta`, `TradeOffItem`, `RiskAndOracleComparison`, `ScenarioComparison`, `BatchComparisonSummary` |
| `comparison/metrics.py` | Phase 9 | `COMPARED_METRIC_SPECS`, `extract_run_metrics()`, `compute_metric_deltas()` (SI physical truth & ZOH metrics) |
| `comparison/comparator.py` | Phase 9 | `ControllerComparator`, `compare_runs()`, `compute_condition_fingerprint()` (pure comparison, fairness & trade-offs) |
| `comparison/runner.py` | Phase 9 | `ComparisonRunner`, `compare_scenario()`, `compare_scenarios()`, `save_comparison_json()` |
| `comparison/run_comparison.py` | Phase 9 | Headless comparison CLI: `python -m comparison.run_comparison` |
| `release/config.py` | Phase 10 | `ReleaseGateConfig`, `DEFAULT_RELEASE_CONFIG`, `RELEASE_SCHEMA_VERSION`, `default_releases_dir()`, `default_release_path()` |
| `release/models.py` | Phase 10 | `ReleaseOutcome`, `GateRuleResult`, `RegressionFinding`, `CoverageSummary`, `ScenarioGateReport`, `ReleaseDecision`, `ReleaseValidationError` |
| `release/evaluator.py` | Phase 10 | `ReleaseGateEvaluator`, `evaluate_release_gates()` (absolute safety, multi-domain regressions, coverage sufficiency, strict precedence) |
| `release/serialization.py` | Phase 10 | `release_decision_to_json()` (`allow_nan=False`), `save_release_json()` under `data/releases/` |
| `app.py` | minimal (Phase 1) | Streamlit page; does not use the simulator yet |

## Dependency rules
```
utils  <-  controller (base, _common, baseline_lka, candidate_lka)  <-  simulator (road, vehicle_model, sensor, telemetry, engine)  <-  simulator.rendering / manual_drive
  ^                                                                    ^
  +-- scenarios (presets, generator, serialization)                    +-- controller.run_baseline / controller.run_candidate (CLI)
  ^                                                                    |
  +-- faults (config, models, injector, sensor)  ----------------------+
  ^
  +-- analysis (risk_config, risk_models, risk_engine)  <--  validation (oracle_config, oracle_models, safety_oracle)
```
- `utils` imports from no other TrustDrive package.
- `analysis` imports only from `utils` (plus NumPy, Pandas, and standard library); it never imports `simulator`, `controller`, `faults`, `scenarios`, `validation`, Pygame, or Streamlit.
- `validation` imports only from `analysis` and `utils` (plus standard library); it never imports `simulator`, `controller`, `faults`, `scenarios`, Pygame, or Streamlit.
- `faults` imports only from `utils` (and standard library); it never imports `simulator`, `controller`, `scenarios`, Pygame, or Streamlit.
- `scenarios` (`presets`, `generator`, `serialization`) imports only from `utils` (and standard library); it never imports `simulator`, `controller`, Pygame, or Streamlit.
- `controller.base`, `controller._common`, `controller.baseline_lka`, and `controller.candidate_lka` import only from `utils` (and `controller`). They never import `simulator`, Pygame, or Streamlit.
- `controller.run_baseline` and `controller.run_candidate` are standalone CLI entry points that compose their respective controllers with `simulator.engine`.
- `simulator.road` imports nothing from TrustDrive; `vehicle_model` and `sensor` use `road` and `utils`;
  `engine` uses all of them plus `controller.base`.
- **Only `simulator/rendering.py` and `simulator/manual_drive.py` may use Pygame**, and Pygame is imported
  lazily (inside `Renderer.__init__` and `manual_drive.main`). `simulator/__init__.py` does not import them,
  so the engine works without Pygame installed (checked by a test that imports in a fresh process).
- The simulator never imports Streamlit; `app.py` is never imported by other modules.
- The Safety Oracle (`validation/`) judges Phase 7 `RiskAssessment` / telemetry-derived metrics only, never controller internals.
- Pure comparison modules (`comparison.config`, `comparison.models`, `comparison.metrics`, `comparison.comparator`) import only `utils`, `analysis`, `validation`, NumPy, Pandas, and stdlib; `comparison.runner` and `comparison.run_comparison` compose `scenarios`, `controller`, `faults`, `simulator`, `analysis`, and `validation`, and are loaded lazily via `comparison/__init__.py` without importing Pygame or Streamlit.
- Release gate modules (`release.config`, `release.models`, `release.evaluator`, `release.serialization`) depend only on `comparison.models`, `validation`, `analysis`, `utils`, and stdlib; they never import `simulator`, `controller`, `faults`, `scenarios`, `comparison.runner`, Pygame, or Streamlit.

## Conventions
Metres, seconds, m/s, radians, curvature in 1/m. x forward, y LEFT, heading counter-clockwise from +x.
Positive steering angle turns LEFT. Positive `lateral_error` = left of lane centre; positive `heading_error` =
pointing left of the road direction; positive curvature = left-turning road.

## Phase 2 simulation design
- **Road frame:** the centreline starts at (0, 0) heading +x. A curved road is a circle of radius 1/|k| with its
  centre at (0, 1/k); centreline `x = sin(ks)/k`, `y = (1 - cos(ks))/k`, `heading = ks`. Boundaries are the
  centreline shifted by ±lane_width/2 along the left normal.
- **Errors:** `lateral_error` is the signed distance to the circle (inside = left for k > 0); `heading_error` is
  vehicle heading minus the tangent heading at the nearest centreline point, wrapped to [-π, π).
- **Vehicle:** `dx = v cos ψ dt`, `dy = v sin ψ dt`, `dψ = (v/L) tan δ dt` (explicit Euler, rear-axle reference,
  constant speed, heading wrapped, steering clamped to ±`max_steering_angle_rad`).
- **Initial state:** rear axle at `(0, initial_lateral_position)`, heading `initial_heading`, speed `speed`.
  Curved roads require `curvature * initial_lateral_position < 1`.
- **Time:** `time_s = step_count * time_step_s` (no accumulated drift); `SimulationConfig.num_steps` steps.
- **Termination (simplified rear-axle check, ignores body dimensions):**
  `abs(lateral_error) > lane_width/2 + offroad_margin_m` → `TERMINATED_EARLY`; reaching `num_steps` → `COMPLETED`;
  invalid values during `run()` → `ERROR` (reason in `engine.last_error`).
- **Determinism:** no randomness in Phase 2; a NumPy generator seeded from `random_seed` is created in `reset()`
  for later phases.
- **Telemetry rows:** state at `t_k`, the observation at `t_k`, and the steering applied from `t_k`. The final row is
  the terminal state and repeats the last steering command. N steps → N + 1 rows.

## Data flow (Phase 2 – Phase 4)
`ScenarioConfig` → `SimulationEngine` builds `Road`, `LaneSensor`, `KinematicBicycleModel` →
each step: `LaneSensor.observe(state)` → `Observation` (including `curvature`) → `Controller.steer(observation, speed)` (e.g. `BaselineLKAController` or `CandidateLKAController`) → steering (rad) →
model clamps and integrates → new `VehicleState` → `TelemetryRecorder` row → … → `SimulationResult`
(DataFrame + `SimulationStatus`) → CSV in `data/results/`. The Pygame viewer reads the engine state and draws it;
`manual_drive` supplies keyboard steering to `engine.step`, while `controller.run_baseline` and `controller.run_candidate` run closed-loop LKA simulations headlessly.

## Phase 3 baseline controller design
- **Control law:** two-term proportional feedback controller using lateral and heading errors: `raw = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`, clamped to `±max_steering_angle_rad` (default `k_lat = 0.15` rad/m, `k_heading = 1.2` rad/rad, `max_steering_angle_rad = 0.5` rad).
- **Speed handling:** `speed_mps` is validated on every `steer()` call (negative and non-finite values are rejected), but speed is currently not used in the steering calculation; the baseline controller is speed-independent.
- **Sensor validity:** when `observation.sensor_valid` is `False`, `BaselineLKAController.steer` applies a neutral steering fallback (`0.0` rad) without trusting the error fields (neutral steering does not guarantee vehicle safety). Non-finite inputs or negative speed raise `TypeError` / `ValueError`.
- **Engine isolation:** `SimulationEngine` interacts with `BaselineLKAController` solely through `controller.base.Controller`, keeping physics and controller logic decoupled for Phase 4 candidate controllers.

## Phase 4 candidate controller design
- **Control law:** classical curvature-aware feedback controller combining kinematic curvature feedforward with lateral and heading error feedback:
  `delta_ff = atan(wheelbase_m * curvature)`,
  `delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))`,
  `raw = delta_ff + delta_fb`, clamped to `±max_steering_angle_rad`
  (defaults: `k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m, `max_steering_angle_rad = 0.5` rad, `name = "candidate_lka"`).
- **Feedforward sign verification:** the bicycle model integrates `dpsi/dt = (v / L) * tan(delta)` and the road tangent rotates at `dtheta/dt = v * k`, so `tan(delta_ff) = L * k` (`+k` left curve → `+delta_ff` left steer).
- **Speed handling & sensor validity:** `speed_mps` is validated (`>= 0`, finite) on every `steer()` call and unused in the steering law; `sensor_valid=False` returns neutral steering `0.0` rad without trusting error or curvature fields.
- **Fair-comparison compatibility:** shares `Controller`, `Observation`, steering limits, and `SimulationEngine` execution path with `BaselineLKAController`, while keeping `CandidateLKAConfig` independent from `BaselineLKAConfig`.

## Extension points for later phases
- Sensor faults: implemented in Phase 6 (`faults.FaultInjector`, `faults.FaultyLaneSensor`, and `SimulationEngine(..., faults=...)`).
- Controllers: subclass `controller.base.Controller`; baseline and candidate share the interface.
- Safety Oracle: consume the `SimulationResult.telemetry` DataFrame only.

## Interface changes versus Phase 1
- `SimulationConfig` gained two fields with defaults (backward compatible).
- `SimulationEngine` and `run_simulation` gained an optional `faults=None` argument (backward compatible; `TELEMETRY_COLUMNS` unchanged when `faults=None`).
- No other Phase 1 interface changed. `SimulationStatus.ERROR` is now produced by `SimulationEngine.run`.

## Phase 5 scenario generator design
- **Road scope:** supports only `straight` (`curvature == 0.0`) and constant-curvature `curved` (`abs(curvature) >= 1e-9`) roads; `derive_road_type(curvature)` aligns straightness threshold (`CURVATURE_EPSILON = 1e-9`) with `simulator/road.py`.
- **Three generation modes:**
  - **Presets (`scenarios/presets.py`):** six immutable definitions `S1`–`S6`; `get_presets()` and `get_preset(id)` return fresh, independent `ScenarioConfig` instances.
  - **Parameter grid (`scenarios/generator.py`):** deterministic Cartesian product (`4 speeds × 5 curvatures × 3 lane widths × 3 lateral positions × 3 heading errors = 540` scenarios, IDs `grid_0001`–`grid_0540`); `iter_grid_scenarios()` streams without holding all 540 in memory.
  - **Seeded random (`scenarios/generator.py`):** dedicated `random.Random(seed)` instance (never global `random` state or `hash()`), validating `count > 0` and integer `seed >= 0`, generating deterministic IDs `random_<seed>_<index>`.
- **Validation & JSON serialization (`scenarios/serialization.py`):** `validate_scenario()` re-validates all `ScenarioConfig` fields, road-type/curvature consistency, and `curvature * initial_lateral_position < 1.0`. `save_scenarios()` / `load_scenario_bundle()` / `load_scenarios()` persist versioned JSON (`schema_version=1`) with mode, seed, count, and generation settings under `data/scenarios/`, rejecting malformed/incompatible files and refusing silent overwrites unless `overwrite=True`.

## Phase 6 fault injection design
- **Centralized defaults (`faults/config.py`):** `FaultDefaults` / `DEFAULT_FAULT_CONFIG` defines documented SI defaults (`start_time_s=2.0`, `duration_s=2.0`, `lateral_bias_m=0.35`, `heading_bias_rad=0.03`, `curvature_bias_1pm=0.0025`, `missing_data_fill_mode="nan"`, `missing_data_dropout_probability=1.0`, `signal_delay_s=0.10`, `random_seed=42`).
- **Three fault models (`faults/models.py`):** `SensorBiasFault` (additive lateral/heading/curvature offsets), `MissingDataFault` (`sensor_valid=False` with `"nan"`, `"zero"`, or `"hold_last"` fill modes and optional seeded intermittent dropout), and `SignalDelayFault` (`delay_s` quantized to `round(delay_s / dt)` steps, requiring `delay_s >= dt`).
- **Activation & duration (`FaultActivation`):** supports `time`, `step`, `abs_lateral_error`, `abs_heading_error`, `distance_x`, and `abs_curvature` triggers with finite-duration latching (`duration_s > 0` or `None` for indefinite) and floating-point boundary tolerance (`TIME_EPSILON_S = 1e-9`).
- **Per-scenario enable/disable (`FaultInjectionConfig`):** supports global `enabled`, allowlist `scenario_ids`, denylist `disabled_scenario_ids`, and per-fault `enabled`.
- **Composition & physics isolation (`faults/injector.py`, `simulator/engine.py`):** active faults compose in pipeline order `Signal Delay -> Sensor Bias -> Missing Data`. `SimulationEngine` uses ground-truth `LaneSensor` output for physical off-road termination and caches `FaultInjector.apply()` per `step_count`. When `faults` is provided, `FAULT_TELEMETRY_COLUMNS` are appended to telemetry to record activation, deactivation, and true vs. observed errors.

## Open decisions
- `ScenarioConfig.__post_init__` itself still checks `road_type` only as non-empty for Phase 1–2 test compatibility, while `scenarios.validate_scenario()` enforces `"straight"` / `"curved"` and curvature consistency; S-curves, Safety Oracle, version comparison, release gates, and dashboard integration remain for later phases.

## Phase 7 Risk Engine design
- **Fixed master formula (`analysis/risk_config.py`, `analysis/risk_engine.py`):**
  `R = 100 * (0.40 * S + 0.25 * L + 0.15 * E + 0.20 * P)`, where each factor `S`, `L`, `E`, `P` is normalized into `[0.0, 1.0]` before applying weights.
- **Physical ground-truth vs. faulted observations:** When fault telemetry columns (`fault_active`, `true_lateral_error_m`, `true_heading_error_rad`, `true_curvature_1pm`) are present, Severity and Likelihood evaluate physical truth (`true_lateral_error_m`, `true_heading_error_rad`) so missing-data `NaN`/`zero` fills cannot mask physical excursions, while Propagation measures active-fault/invalid-sensor fraction, error growth, sensor-vs-truth discrepancy, and RMS steering rate.
- **Strict validation (`InsufficientDataError`, `RiskValidationError`):** Rejects `SimulationStatus.ERROR`, empty/single-row telemetry (`< 2` rows), missing required columns, partial fault columns, non-increasing/negative time, negative speed, invalid booleans, `NaN` physical errors, and mismatched `ScenarioConfig` metadata.

## Phase 8 Safety Oracle design
- **Deterministic single-run interpretation (`validation/safety_oracle.py`):** Evaluates Phase 7 `RiskAssessment` outputs without altering `R` or factor scores, producing `SafetyDecision` with `SafetyOutcome` (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), full `rule_evaluations`, `triggered_rules`, and JSON `.to_dict()` serialization.
- **Threshold & factor gating (`validation/oracle_config.py`):** Gates `SimulationStatus.TERMINATED_EARLY`, master risk `R` (`< 25.0` pass, `[25.0, 60.0)` review, `>= 60.0` block), individual factors `S`, `L`, `P` (leaving `Exposure E` non-gated independently so scenario difficulty alone does not fail clean tracking), lane `departure_fraction`, and completeness checks (`curvature_available`, `min_pass_duration_s`).
- **Fail-closed & strict validation (`validation/oracle_models.py`):** `evaluate()` raises `InsufficientAssessmentError` / `OracleValidationError` on missing/corrupted/errored assessments; `evaluate_run(..., fail_closed=True)` catches Phase 7 `InsufficientDataError` / `RiskValidationError` and returns `BLOCK_RELEASE` with `data_sufficient=False`, `risk_score=None`, and `assessment=None` (`fail_closed=False` re-raises). Batch methods preserve exact input order and never silently skip failed runs.

## Phase 9 Baseline vs Candidate Comparison design
- **Dedicated `comparison/` package (`comparison/config.py`, `models.py`, `metrics.py`, `comparator.py`, `runner.py`, `run_comparison.py`):** Compares Baseline LKA and Candidate LKA fairly and deterministically under identical `ScenarioConfig`, `SimulationConfig`, `FaultInjectionConfig`, `RiskEngineConfig`, and `SafetyOracleConfig`, hashing canonical settings into `ExecutionConditions.condition_fingerprint`.
- **Fairness & controller alignment:** `ComparisonRunner` clones scenarios, aligns default controllers to `sim_config.wheelbase_m` and `sim_config.max_steering_angle_rad`, raises `UnfairComparisonError` on mismatched custom controller configs (when `require_identical_conditions=True`), and creates fresh independent `FaultInjector` instances per run. `ControllerComparator.compare_runs()` verifies matching scenario IDs, fault-column presence, initial state/errors, every `dt` interval against `SimulationConfig.time_step_s`, paired timestamps, `COMPLETED` durations matching `SimulationConfig.num_steps * SimulationConfig.time_step_s`, and consistent road geometry / `Exposure E` when `scenario=None` (allowing unequal durations on `TERMINATED_EARLY`, and routing `SimulationStatus.ERROR` runs cleanly to fail-closed `SafetyOracle` evaluation).
- **Relative performance vs. absolute safety separation:** Computes SI deltas (`candidate - baseline`) using ground-truth errors when fault columns exist, ZOH time weighting, and extracted fault-activation flags/timestamps (`fault_activated`, `first_fault_activation_time_s`). Determines `ComparisonWinner` (`candidate`, `baseline`, `tie`, `inconclusive`) strictly separately from Phase 8 `SafetyOutcome` (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), warns explicitly whenever `both_blocked=True`, omits `Exposure E` delta/invariance comparison when durations or data validity differ (`exposure_comparable=False`), surfaces regressions (preserving decisive winner metrics even below `tradeoff_rel_threshold`) and state-triggered fault activation differences without treating avoided faults as unfair, and saves optional JSON under `data/comparisons/`. No Phase 10 release gates or Phase 11 dashboard changes are included.

## Phase 10 Release Gates design
- **Dedicated `release/` package (`release/config.py`, `models.py`, `evaluator.py`, `serialization.py`, `__init__.py`):** Evaluates Phase 9 `ScenarioComparison` / `BatchComparisonSummary` inputs headlessly to produce a deterministic, immutable, JSON-serializable `ReleaseDecision` (`PASS`, `REVIEW_REQUIRED`, or `BLOCK_RELEASE`) using `ReleaseGateConfig` illustrative prototype thresholds.
- **Three orthogonal gate categories:**
  1. **Absolute candidate safety:** checks candidate telemetry validity, `SimulationStatus.ERROR`, `SimulationStatus.TERMINATED_EARLY`, and re-evaluates `candidate.risk_assessment` against Phase 8 `SafetyOracle` (taking the stricter verdict so upstream relaxed oracle settings cannot yield a false `PASS`).
  2. **Baseline-relative regressions:** checks `SafetyOutcome` shift, comparable `Exposure E` invariance (`exposure_comparable=True`), missing Baseline evidence, overall risk `R`, normalized factors (`S`, `L`, `P`), lateral tracking & lane/offroad margins, lane departure, heading tracking, steering rate/saturation, completion fraction, post-fault lateral error, and Candidate-only state-triggered fault activation, emitting per-metric `RegressionFinding` entries so overall risk improvements cannot mask individual regressions.
  3. **Scenario coverage & evidence sufficiency:** checks non-empty batch, unique scenario IDs (preventing duplicates from inflating `coverage_ratio`), missing mandatory/optional expected scenarios, `min_valid_scenarios`, and candidate/paired coverage ratios.
- **Batch outcome aggregation:** Enforces strict precedence `PASS < REVIEW_REQUIRED < BLOCK_RELEASE`, preserves all individual scenario reports, and escalates failing optional scenarios (`BLOCK_RELEASE`) to at least `REVIEW_REQUIRED`. No Phase 11 dashboard changes are included.
