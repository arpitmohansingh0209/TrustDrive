# TrustDrive

Proof of concept for **risk-based virtual validation of software-defined vehicles**.

Planned workflow:
generate a driving scenario → run a Lane Keeping Assist (LKA) controller → inject a fault →
detect unsafe behaviour → compare software versions → generate a release recommendation.

> This is a simplified 2D simulation with synthetic scenarios. It is **not** a production
> automotive validation platform. All thresholds in the project are illustrative.

**Current status:** Phase 1 (project foundation). See `PROJECT_STATUS.md`.

## Units and sign conventions

Metres, seconds, metres per second, radians, curvature in 1/m.
x is forward, y is to the **left**, heading is counter-clockwise from +x.
Positive `lateral_error` / `initial_lateral_position` = left of lane centre.
Positive `heading_error` / `initial_heading` = pointing left of the lane direction.
Positive `curvature` = lane curves left. Full details are in `utils/data_models.py`.

## Windows setup

1. Install **Python 3.10, 3.11 or 3.12** from https://www.python.org/downloads/
   (tick *Add python.exe to PATH* in the installer). Newer Python versions may not
   have `pygame` wheels yet.
2. Open the `TrustDrive` folder in a terminal (PowerShell or Command Prompt).
3. Create and activate a virtual environment:

   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   ```

   If PowerShell blocks activation, run once:
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or use Command Prompt instead.
4. Install the dependencies:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```
5. Run the tests (always from the `TrustDrive` folder):

   ```powershell
   python -m pytest
   ```
6. Start the dashboard:

   ```powershell
   streamlit run app.py
   ```

## Using VS Code

1. *File → Open Folder…* and choose the `TrustDrive` folder.
2. Press `Ctrl+Shift+P` → **Python: Select Interpreter** → choose the one in `.venv`.
3. Press `Ctrl+Shift+P` → **Python: Configure Tests** → *pytest* → folder `tests`
   (or just use the terminal command above).

## Project structure

| Folder | Purpose |
|---|---|
| `simulator/` | 2D vehicle model and simulation loop (Phase 2+) |
| `controller/` | Baseline and candidate LKA controllers (same interface) |
| `scenarios/` | Scenario generation and loading |
| `faults/` | Fault injection |
| `validation/` | Safety Oracle and test requirements |
| `analysis/` | Comparison, risk scoring, release recommendation |
| `data/scenarios/` | Scenario JSON files |
| `data/results/` | Telemetry and result CSV files (git-ignored) |
| `utils/` | Config, shared data structures, logging |
| `tests/` | Pytest tests |

Dependency rule: `utils/` imports from no other TrustDrive package; other packages may
import from `utils/`. The dashboard (`app.py`) only displays results; logic lives in packages.
