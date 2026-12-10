# Phase 8 Progress – Safety Oracle

## Phase 8 objectives

Implement a modular, deterministic, explainable Safety Oracle in `validation/` that interprets Phase 7 `RiskAssessment` results and produces explicit safety decisions (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`) with configurable thresholds, auditable rule evaluations, strict invariant validation, fail-closed handling for unscorable simulation runs, and zero modifications to Phase 7 risk scoring or controller internals.

## Starting state

- **Branch:** `phase-2-simulation`
- **Starting commit:** `23362f4` (`Phase 7: Implement risk engine`)
- **Pre-existing untracked file (left untouched):** `simulator/rendering.py.backup`

## Architecture and dependency isolation

- `validation/oracle_config.py`, `validation/oracle_models.py`, `validation/safety_oracle.py`, and `validation/__init__.py` depend only on `analysis/` (`RiskAssessment`, `FactorBreakdown`, `FactorName`, `TelemetrySummary`, `RiskEngine`, `InsufficientDataError`, `RiskValidationError`, `risk_config` constants/validators), `utils/` (`SimulationStatus`, `SimulationResult`, `ScenarioConfig`), and the Python standard library.
- `validation` never imports `simulator`, `controller`, `faults`, `scenarios`, `pygame`, or `streamlit`.
- Phase 7 (`analysis/`) and Phases 1–6 (`utils`, `simulator`, `controller`, `scenarios`, `faults`) were not modified.

## Decision methodology and prototype defaults

> **Note:** All thresholds and gating rules in `SafetyOracleConfig` (`DEFAULT_ORACLE_CONFIG`) are **illustrative prototype defaults** for TrustDrive's simplified 2D simulation, not validated automotive safety limits or certification criteria.

1. **Outcomes & precedence (`SafetyOutcome`):**
   - `PASS` < `REVIEW_REQUIRED` < `BLOCK_RELEASE`.
   - When `data_sufficient=True` and no review/block rule fires (`triggered_rules == ()`), `outcome` is explicitly `PASS`.
   - When one or more rules fire, `outcome` equals the highest-precedence `target_outcome` among `triggered_rules`, while preserving all triggered rules in canonical order.
2. **Illustrative default gates (`DEFAULT_ORACLE_CONFIG`):**
   - **Simulation status:** `SimulationStatus.TERMINATED_EARLY` triggers `STATUS_TERMINATED_EARLY` → `BLOCK_RELEASE` (`block_on_terminated_early=True`).
   - **Master risk score `R`:** `R < 25.0` (pass), `25.0 <= R < 60.0` (`RISK_SCORE_REVIEW`), `R >= 60.0` (`RISK_SCORE_BLOCK`).
   - **Individual factor gates:**
     - Severity `S`: `>= 0.35` (`SEVERITY_REVIEW`), `>= 0.70` (`SEVERITY_BLOCK`).
     - Likelihood `L`: `>= 0.25` (`LIKELIHOOD_REVIEW`), `>= 0.60` (`LIKELIHOOD_BLOCK`).
     - Propagation `P`: `>= 0.25` (`PROPAGATION_REVIEW`), `>= 0.60` (`PROPAGATION_BLOCK`).
     - Exposure `E` is **not** gated independently so scenario difficulty alone does not penalize clean tracking.
   - **Lane departure:** `departure_fraction > 0.0` (`LANE_DEPARTURE_REVIEW`), `>= 0.10` (`LANE_DEPARTURE_BLOCK`).
   - **Data completeness:** `COMPLETED` runs with `duration_s < 1.0` s trigger `SHORT_EVALUATION_WINDOW` (`REVIEW_REQUIRED`), and `curvature_available == 0.0` triggers `UNMEASURED_CURVATURE` (`REVIEW_REQUIRED`), preventing silent `PASS` under incomplete context.
3. **Invalid, missing, and fail-closed handling:**
   - `SafetyOracle.evaluate(assessment)` raises `InsufficientAssessmentError` on `None`, `SimulationStatus.ERROR`, `< min_samples`, `duration_s <= 0`, or missing required `raw_metrics` (`departure_fraction`, `curvature_available`), `TypeError` on wrong types, and `OracleValidationError` on inconsistent/corrupted values.
   - `SafetyOracle.evaluate_run(result, scenario=None, *, risk_engine=None, fail_closed=True)` bridges Phase 7 and Phase 8:
     - `fail_closed=True` catches `InsufficientDataError` / `RiskValidationError` and returns `SafetyDecision(outcome=BLOCK_RELEASE, data_sufficient=False, risk_score=None, factor_scores=None, assessment=None, ...)` with the exact Phase 7 failure reason.
     - `fail_closed=False` re-raises the original Phase 7 exception.
   - `evaluate_batch()` and `evaluate_runs_batch()` evaluate sequentially in exact input order and never silently skip failed runs.

## Threshold validation on S1–S6 clean runs

Evaluated with `DEFAULT_CONFIG` (`duration_s=30.0` s) across all 12 preset/controller pairs (`S1`–`S6` × `baseline_lka`, `candidate_lka`):

- All **12/12** clean runs scored `R <= 15.9023`, `S <= 0.1312`, `L <= 0.0281`, `P <= 0.0108`, `departure_fraction == 0.0`, `curvature_available == 1`, and returned **`PASS`** with zero unexpected reviews or blocks.

## Files created and modified

### Created
- `validation/oracle_config.py`
- `validation/oracle_models.py`
- `validation/safety_oracle.py`
- `tests/test_safety_oracle.py`
- `PHASE_8_PROGRESS.md`

### Modified
- `validation/__init__.py`
- `ARCHITECTURE.md`, `PROJECT_STATUS.md`, `README.md`, `CHANGELOG.md`, `PHASE_COMMANDS.md`

## Known limitations

- Single-run safety decisions only; cross-controller comparison, suite-level release aggregation, and Streamlit dashboard integration (`app.py`) remain for subsequent work / Phase 9.
- Prototype thresholds are illustrative proof-of-concept settings and require domain calibration if operational requirements change.
