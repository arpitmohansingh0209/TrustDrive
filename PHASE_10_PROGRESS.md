# Phase 10 Progress – Release Gates

## Phase 10 objectives

Implement a deterministic, explainable, headless batch-level release gate package (`release/`) consuming Phase 9 `comparison/` outputs to decide `PASS`, `REVIEW_REQUIRED`, or `BLOCK_RELEASE` across a validation suite, enforcing the core principle that a candidate controller must satisfy absolute safety and evidence requirements and can never pass merely by outperforming the baseline.

## Starting state

- **Branch:** `phase-2-simulation`
- **Starting commit:** `28f5672` (`Phase 9: Harden comparison reliability`; prior `b8b7de5 Phase 9: Implement baseline vs candidate comparison`)
- **Pre-existing untracked file (left untouched):** `simulator/rendering.py.backup`
- Phases 1–9 source packages (`utils/`, `simulator/`, `controller/`, `scenarios/`, `faults/`, `analysis/`, `validation/`, `comparison/`) and `app.py` remain untouched.

## Architecture and package isolation

- Dedicated top-level `release/` package:
  - `release/config.py`: `RELEASE_SCHEMA_VERSION = 1`, frozen validated `ReleaseGateConfig`, `DEFAULT_RELEASE_CONFIG`, `default_releases_dir()`, `default_release_path()`.
  - `release/models.py`: `ReleaseValidationError`, `ReleaseOutcome` (`PASS < REVIEW_REQUIRED < BLOCK_RELEASE`), `GateRuleResult`, `RegressionFinding`, `CoverageSummary`, `ScenarioGateReport`, and `ReleaseDecision` (immutable sequences, `MappingProxyType` `outcome_counts`, strict precedence verification).
  - `release/evaluator.py`: `ReleaseGateEvaluator` and `evaluate_release_gates()` implementing Category A (absolute candidate safety + Phase 8 `SafetyOracle` re-verification), Category B (baseline-relative regression gates), Category C (scenario coverage & evidence sufficiency), and strict batch aggregation.
  - `release/serialization.py`: `release_decision_to_json()` (`allow_nan=False`) and `save_release_json()` under `data/releases/` with `overwrite=False` default.
  - `release/__init__.py`: clean public exports.
- Dependency direction: `release -> comparison.models -> validation / analysis / utils`, with zero imports of `simulator`, `controller`, `faults`, `scenarios`, `comparison.runner`, `pygame`, or `streamlit` (verified by fresh-subprocess import isolation test).

## Release gate categories & outcome precedence

1. **Category A — Absolute Candidate Safety Gates:**
   - `ABS_CAND_DATA_SUFFICIENT` (`BLOCK_RELEASE`): candidate telemetry, risk score, and Phase 8 decision must be sufficient.
   - `ABS_CAND_SIM_ERROR` (`BLOCK_RELEASE`): `SimulationStatus.ERROR` blocks release.
   - `ABS_CAND_EARLY_TERMINATION` (`BLOCK_RELEASE`): `SimulationStatus.TERMINATED_EARLY` blocks release.
   - `ABS_CAND_ORACLE_BLOCK` (`BLOCK_RELEASE`) / `ABS_CAND_ORACLE_REVIEW` (`REVIEW_REQUIRED`): re-evaluates `candidate.risk_assessment` through configured Phase 8 `SafetyOracle` so lax upstream oracle settings cannot leak `PASS`, while never downgrading an upstream `BLOCK_RELEASE`.
2. **Category B — Baseline-Relative Regression Gates:**
   - `REG_ORACLE_OUTCOME_SHIFT` (`REVIEW_REQUIRED`), `REG_EXPOSURE_INVARIANCE` (`REVIEW_REQUIRED`, checked only when `exposure_comparable=True`), `REG_BASELINE_EVIDENCE_INCONCLUSIVE` (`REVIEW_REQUIRED` when Candidate is valid and Baseline errored).
   - Multi-domain metric gates with explicit review/block bands: `REG_RISK_SCORE_*`, `REG_SEVERITY_FACTOR_*`, `REG_LIKELIHOOD_FACTOR_*`, `REG_PROPAGATION_FACTOR_*`, `REG_LATERAL_*` (including `rms_lateral_error_m`, `max_abs_lateral_error_m`, `final_abs_lateral_error_m`, `min_lane_margin_m`, and `min_offroad_margin_m`), `REG_LANE_DEPARTURE_*`, `REG_HEADING_*`, `REG_STEERING_RATE_*`, `REG_STEERING_SATURATION_*`, `REG_COMPLETION_*`, `REG_POST_FAULT_LATERAL_*`, and `REG_FAULT_ACTIVATION_REGRESSION` (`REVIEW_REQUIRED` on Candidate-only state-triggered fault activation).
   - Individual metric regressions are evaluated independently and preserved as `RegressionFinding` entries so improvements in overall risk `R` never mask regressions in lateral tracking, heading, steering, or completion.
3. **Category C — Coverage & Evidence Sufficiency Gates:**
   - `COV_EMPTY_BATCH` (`BLOCK_RELEASE`), `COV_DUPLICATE_SCENARIO` (`BLOCK_RELEASE` by default; duplicate entries are preserved in `scenario_reports` without inflating unique-scenario `coverage_ratio`), `COV_MISSING_MANDATORY_SCENARIO` (`BLOCK_RELEASE`), `COV_MISSING_OPTIONAL_SCENARIO` (`REVIEW_REQUIRED`), `COV_MIN_VALID_SCENARIOS` (`BLOCK_RELEASE`), `COV_CANDIDATE_COVERAGE_BLOCK` (`BLOCK_RELEASE`), and `COV_EVIDENCE_INCOMPLETE_REVIEW` (`REVIEW_REQUIRED`).
4. **Precedence & Optional Scenario Policy:**
   - Strict ordering: `PASS < REVIEW_REQUIRED < BLOCK_RELEASE`.
   - Mandatory scenarios contribute their full `scenario_outcome`; optional scenarios failing with `BLOCK_RELEASE` escalate the overall batch outcome to at least `REVIEW_REQUIRED` so failures can never silently yield `PASS`.

## Prototype defaults and rationale

- `ReleaseGateConfig` defaults are illustrative proof-of-concept values (not automotive certification criteria):
  - Coverage: `min_valid_scenarios=1`, `min_coverage_ratio=1.0`, `block_below_coverage_ratio=0.5`, `block_on_missing_mandatory_scenarios=True`, `block_on_duplicate_scenarios=True`, `require_baseline_evidence_for_pass=True`, `require_exposure_invariance=True`.
  - Relative regression bands (`review / block`): `risk = 0.5 / 5.0` pts (review aligns with Phase 9 `risk_tie_tolerance=0.5`), `factors = 0.02 / 0.10`, `lateral = 0.05 / 0.25` m, `heading = 0.01 / 0.05` rad, `steering_rate = 0.02 / 0.10` rad/s, `departure = 0.01 / 0.05`, `saturation = 0.02 / 0.10`, `completion = 0.01 / 0.10`, `exposure_invariance_tolerance = 1e-6`.

## Integration verification & tests

- **Clean `S1`–`S6` Phase 9 batch (`compare_scenarios(get_presets())`):** evaluates deterministically to `ReleaseOutcome.PASS` (`6/6`, coverage `100.0%`), while transparently surfacing `S5`'s sub-threshold trade-offs (`rms_steering_rate_rps +0.0128 rad/s`, `max_abs_heading_error_rad +0.0056 rad`, `factor_S +0.0026`, `factor_P +0.0012`). Tightening `max_steering_rate_regression_review_rps=0.01` escalates `S1`–`S6` to `REVIEW_REQUIRED` on `S5`.
- **Faulted `S4` scenarios:** `SensorBiasFault(curvature_bias_1pm=0.02)` triggers `REVIEW_REQUIRED` (`REG_RISK_SCORE_REVIEW`, `REG_PROPAGATION_FACTOR_REVIEW`, `REG_STEERING_RATE_REVIEW`, `REG_POST_FAULT_LATERAL_REVIEW`); `MissingDataFault(fill_mode="nan")` produces `winner == CANDIDATE` with `both_blocked=True`, which Phase 10 strictly blocks (`BLOCK_RELEASE`: `ABS_CAND_EARLY_TERMINATION`, `ABS_CAND_ORACLE_BLOCK`).
- **Tests (`tests/test_release_gates.py`, `10` comprehensive tests):** config/path validation, model invariants and non-finite rejection, empty batch, comparative winner vs. absolute safety failure (including lax upstream oracle re-verification), `ERROR`/early termination, precedence and optional vs. mandatory scenarios, regression masking prevention across every domain (including margin drops and fault activation asymmetry), coverage gates, real Phase 9 `S1`–`S6`/fault integration + determinism + JSON persistence, and subprocess import isolation.

## Files created and modified

### Created
- `release/__init__.py`
- `release/config.py`
- `release/models.py`
- `release/evaluator.py`
- `release/serialization.py`
- `data/releases/.gitkeep`
- `tests/test_release_gates.py`
- `PHASE_10_PROGRESS.md`

### Modified
- `tests/test_health.py` (added `"release"` package and `"data/releases"` path checks)
- `.gitignore` (ignore generated files under `data/releases/` while keeping `.gitkeep`)
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`, `HANDOVER.md`

## Known limitations

- Illustrative prototype thresholds (`ReleaseGateConfig`) require empirical calibration in Phase 12 rather than representing automotive standards.
- Phase 10 provides strict JSON serialization (`release_decision_to_json`, `save_release_json`) without typed JSON deserialization (`from_dict` / `load_release_json`) or a standalone CLI module.
- `app.py` (Phase 11 Streamlit dashboard) remains out of scope and unmodified.
