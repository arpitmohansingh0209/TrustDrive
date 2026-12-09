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

**Phase 1 – Project Foundation: COMPLETE**

Implemented:
- Project package structure.
- SimulationConfig and DEFAULT_CONFIG.
- Shared data models.
- Logging utility.
- Minimal Streamlit dashboard.
- Unit and integration tests.

Local verification:
- Real pytest execution passed all tests.
- Streamlit dashboard launched successfully.
- Git checkpoint created.

Git checkpoint: `b2ad16e`

## 6. Existing Architecture

- `simulator/` – Vehicle simulation.
- `controller/` – Vehicle control logic.
- `scenarios/` – Scenario generation.
- `faults/` – Fault injection.
- `validation/` – Safety validation.
- `analysis/` – Results analysis.
- `utils/` – Shared configuration, models and logging.
- `tests/` – Automated tests.
- `data/` – Scenario and result storage.
- `app.py` – Streamlit interface.

Phase 1 implemented code primarily in `utils/`. Other packages are currently foundations for future phases.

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

## 9. Phase 2 – Expected Direction

**Vehicle Model and Simulation Loop**

Expected responsibilities:
- Implement the kinematic vehicle model.
- Implement the simulation time loop.
- Update vehicle states over simulation time.
- Reuse Phase 1 data models and configuration.
- Add appropriate unit and integration tests.

Expected existing models to reuse:
- VehicleState
- Observation
- SimulationResult
- SimulationConfig

Do not begin implementation until the Phase 2 specification and acceptance criteria are agreed upon.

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