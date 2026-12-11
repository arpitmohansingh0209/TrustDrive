# TrustDrive – Master Project Handover

## 1. Project Identity

**Project:** TrustDrive  
**Title:** Risk-Based Virtual Validation for Software-Defined Vehicles  
**Platform:** AI-assisted Software-in-the-Loop (SIL) validation platform.

## 2. Project Objective

Build a virtual vehicle validation platform for Lane Keeping Assist (LKA).

The platform should simulate vehicle behaviour, generate driving scenarios, inject faults, evaluate safety risks and determine whether a scenario is safe for release.

Expected validation outcomes:
- PASS
- REVIEW REQUIRED
- BLOCK RELEASE

## 3. Technology Stack

- Python
- NumPy
- Pandas
- Matplotlib
- Pygame
- Streamlit
- Pytest

## 4. Development Environment

- OS: Windows
- IDE: VS Code
- Python: 3.12 (recommended)
- Environment: Project-specific `.venv`
- Version control: Git

Never install project dependencies into the existing Anaconda environment.

## 5. Current Project Status

- **Active branch:** `phase-2-simulation`
- **Latest commit:** `28f5672` (`Phase 9: Harden comparison reliability`; prior `b8b7de5 Phase 9: Implement baseline vs candidate comparison`)
- **Completed & committed phases:**
  - **Phase 1 – Project Foundation & Cleanup:** COMPLETE (`b2ad16e`).
  - **Phase 2 – 2D Driving Simulator:** COMPLETE (`d5b5156`, `3a010bc`, `685ab89`).
  - **Phase 3 – Baseline LKA Controller:** COMPLETE (`7d5841e`).
  - **Phase 4 – Candidate LKA Controller:** COMPLETE (`423c7f5`).
  - **Phase 5 – Scenario Generator:** COMPLETE (`60437d6`).
  - **Phase 6 – Fault Injection:** COMPLETE (`1f91a0d`).
  - **Phase 7 – Risk Engine:** COMPLETE (`23362f4`).
  - **Phase 8 – Safety Oracle:** COMPLETE (`147af68`).
  - **Phase 9 – Baseline vs Candidate Comparison:** COMPLETE (`b8b7de5`, `28f5672`).
- **Phase 10 – Release Gates:** IMPLEMENTED AND LOCALLY VERIFIED (`release/`, `tests/test_release_gates.py`, `data/releases/.gitkeep`, `.gitignore`, `tests/test_health.py`, and docs are currently **local and uncommitted** above `28f5672`).
- **Pending phases (not yet implemented):**
  - **Phase 11:** Streamlit dashboard integration (`app.py` currently remains the minimal Phase 1 placeholder, **PENDING**).
  - **Phase 12:** Final end-to-end validation, calibration, documentation, and demo polish (**PENDING**).

**Verification executed after Phase 10 implementation and review fixes:**
- `.\.venv\Scripts\python.exe -m pytest -q`: **395 passed** (including **10 passed** in `tests/test_release_gates.py`).
- `.\.venv\Scripts\python.exe -m compileall -q ...`: exit code `0`.
- `git diff --check`: clean (no whitespace/conflict errors).
- Pre-existing untracked backup file `simulator/rendering.py.backup` remains untouched.

> **Important disclaimer:** TrustDrive is a simplified 2D software-in-the-loop proof of concept using synthetic scenarios and illustrative prototype thresholds/tolerances. It is **not** certified and **not** production-ready.

## 6. Existing Architecture

- `utils/` – `config.py` (`SimulationConfig`, `DEFAULT_CONFIG`), `data_models.py`, `logger.py`.
- `simulator/` – `road.py`, `vehicle_model.py`, `sensor.py`, `telemetry.py` (`TELEMETRY_COLUMNS` + `FAULT_TELEMETRY_COLUMNS`), `engine.py`, lazy Pygame `rendering.py` / `manual_drive.py`.
- `controller/` – `base.py`, `_common.py`, `baseline_lka.py` + `run_baseline.py`, `candidate_lka.py` + `run_candidate.py`.
- `scenarios/` – `presets.py` (`S1`–`S6`), `generator.py` (540-combo grid + seeded random), `serialization.py`.
- `faults/` – `config.py`, `models.py` (`SensorBiasFault`, `MissingDataFault`, `SignalDelayFault`, `FaultInjectionConfig`), `injector.py`, `sensor.py`.
- `analysis/` – `risk_config.py` (`R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)`), `risk_models.py`, `risk_engine.py`.
- `validation/` – `oracle_config.py`, `oracle_models.py` (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), `safety_oracle.py`.
- `comparison/` – `config.py`, `models.py`, `metrics.py`, `comparator.py` (pure comparison + fairness), `runner.py`, `run_comparison.py`, lazy `__init__.py`.
- `release/` – `config.py`, `models.py`, `evaluator.py`, `serialization.py`, `__init__.py` (Phase 10 batch release gates).
- `tests/` – Automated pytest suite (395 tests passing).
- `data/` – Scenario JSONs (`data/scenarios/`), telemetry CSVs (`data/results/`), optional comparison JSONs (`data/comparisons/`), optional release JSONs (`data/releases/`).
- `app.py` – Minimal Phase 1 Streamlit page (dashboard integration deferred to Phase 11).

See `ARCHITECTURE.md` for complete dependency isolation rules, coordinate conventions, equations, and Phase 1–10 design details.

### Known limitations
- **Simulation & vehicle physics:** Constant forward speed; rear-axle kinematic bicycle model; no tyre slip, vehicle body dimensions, or actuator dynamics; straight and constant-curvature roads only; simplified rear-axle off-road check (`|lateral_error| > lane_width/2 + offroad_margin_m`).
- **Controllers:** Both Baseline LKA and Candidate LKA are speed-independent (speed validated only) and fall back to `0.0` rad neutral steering when `sensor_valid=False` (which does not guarantee safety).
- **Risk, Oracle, Comparison, and Release Gates:** Thresholds, factor weights/scales, comparison tolerances (`risk_tie_tolerance=0.5`, `tradeoff_rel_threshold=0.05`), and Phase 10 `ReleaseGateConfig` defaults are illustrative prototype settings—not automotive standards or certification criteria.
- **Serialization & CLI gaps:** `comparison/` and `release/` provide strict JSON serialization (`.to_dict()` / `save_comparison_json()` / `save_release_json()`) without typed `from_dict()` / `load_*_json()` deserialization yet; `release/` does not provide a standalone CLI script; `comparison/run_comparison.py` has no `--faults` flag and ignores `--scenario-id` when combined with `--preset` or `--all-presets`.
- **Pending UI integration:** `app.py` is still the Phase 1 stub; dashboard integration belongs to Phase 11.

## 7. Important Development Rules

1. Develop strictly phase by phase.
2. Never skip a phase or silently implement future-phase features.
3. Inspect existing code before modifying it.
4. Reuse existing data models and configuration.
5. Maintain consistent naming and interfaces across modules.
6. Avoid duplicate classes and unnecessary files.
7. Write meaningful unit and integration tests.
8. Never remove working functionality to fix an unrelated issue.
9. Update README, PROJECT_STATUS and CHANGELOG when appropriate.
10. Provide a clear handover after every phase.
11. Do not mark a phase complete until its acceptance criteria are verified.
12. Do not claim tests passed unless they were actually executed.

## 8. Hardware Scope

TrustDrive is currently a software-only virtual validation platform.

Do not introduce physical hardware implementation into the current scope.

## 9. Next Step

1. Review and commit the local Phase 10 release gate implementation on branch `phase-2-simulation` (keep `simulator/rendering.py.backup` untouched and outside Phase commits).
2. Upcoming pending phases (do not implement until specifications are planned and approved):
   - **Phase 11:** Streamlit dashboard integration in `app.py` (**PENDING**).
   - **Phase 12:** Final end-to-end validation, empirical threshold calibration, documentation, and demo polish (**PENDING**).

Keep phase commits clean and separated per phase.

## 10. AI Handover Instructions

Before starting any new phase:

1. Read this HANDOVER.md.
2. Read PROJECT_STATUS.md.
3. Read README.md.
4. Inspect the existing source code.
5. Understand previous phase interfaces.
6. Identify dependencies and integration requirements.
7. Present the implementation plan.
8. Wait for approval before expanding scope.

The goal is a reliable, modular and fully integrated TrustDrive platform, not disconnected code generated independently for each phase.