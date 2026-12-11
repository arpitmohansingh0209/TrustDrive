# TrustDrive

Proof of concept for **risk-based virtual validation of software-defined vehicles**.

Planned workflow:
generate a driving scenario → run a Lane Keeping Assist (LKA) controller → inject a fault →
detect unsafe behaviour → compare software versions → generate a release recommendation.

> This is a simplified 2D simulation with synthetic scenarios. It is **not** a production
> automotive validation platform. All thresholds in the project are illustrative.

**Current status:** Phases 1–12 complete (software-only SIL proof of concept; see `PROJECT_STATUS.md` and `PHASE_12_HANDOVER.md`).
Developer docs: `ARCHITECTURE.md`, `CHANGELOG.md`, `HANDOVER.md`, `PHASE_12_HANDOVER.md`.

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


## Running the simulator (Phase 2)

Run all commands from the `TrustDrive` folder with the virtual environment active.

```powershell
python -m simulator.manual_drive                        # straight road
python -m simulator.manual_drive --curvature 0.01       # left-turning road (positive = left)
python -m simulator.manual_drive --curvature -0.01 --speed 15 --lateral 0.5
```

Keys: **LEFT / A** steer left, **RIGHT / D** steer right, **SPACE** pause, **R** reset,
**S** save telemetry CSV to `data/results/`, **ESC** quit. The window shows a redesigned night-track interface, road, two lane boundaries,
the dashed centreline, the vehicle, and a HUD with speed, heading, lateral error,
heading error, steering and run status. The sidebar includes a clickable headlight toggle. A run ends early when the rear axle leaves the road by more than
`lane_width/2 + offroad_margin_m` (simplified rear-axle check; vehicle body size is ignored).

Use the simulator without a window (no Pygame needed):

```python
from controller.base import Controller
from simulator import run_simulation
from utils.data_models import ScenarioConfig

class Straight(Controller):          # your own controller must implement this interface
    name = "straight"
    def steer(self, observation, speed_mps):
        return 0.0                   # steering angle in radians, positive = left

result = run_simulation(ScenarioConfig("demo", "straight", 20.0, 3.5), Straight())
print(result.simulation_status, result.telemetry.tail())
```

Telemetry columns: `time_s, x_m, y_m, heading_rad, speed_mps, lateral_error_m, heading_error_rad, sensor_valid,
steering_angle_rad`. Save with `simulator.save_result_csv(result)`.

## Running the baseline LKA controller (Phase 3)

`controller/baseline_lka.py` provides `BaselineLKAController` (implementing `controller.base.Controller`) and `BaselineLKAConfig`. It is a speed-independent, two-term proportional feedback controller using lateral and heading errors to compute bounded corrective steering in radians:

```text
steering = clamp(-(k_lat * lateral_error + k_heading * wrap_angle(heading_error)),
                 -max_steering_angle_rad, +max_steering_angle_rad)
```

Default tuned gains are `k_lat = 0.15` rad/m, `k_heading = 1.2` rad/rad, and `max_steering_angle_rad = 0.5` rad. `speed_mps` is validated by the controller (negative and non-finite values are rejected), but speed is currently not used in the steering calculation. If `observation.sensor_valid` is `False`, the controller uses a neutral steering fallback of `0.0` rad (neutral steering does not guarantee vehicle safety).

Run a headless baseline simulation from the `TrustDrive` folder (no Pygame needed):

```powershell
python -m controller.run_baseline
python -m controller.run_baseline --curvature 0.01 --lateral -0.8 --heading 0.05
python -m controller.run_baseline --save-csv
```

## Running the candidate LKA controller (Phase 4)

`controller/candidate_lka.py` provides `CandidateLKAController` (implementing `controller.base.Controller`) and `CandidateLKAConfig`. It is a speed-independent, classical curvature-aware feedback controller combining kinematic curvature feedforward with lateral-error and heading-error proportional feedback (SI units, radians; positive steering = left, positive curvature = left turn):

```text
delta_ff = atan(wheelbase_m * curvature)
delta_fb = -(k_lat * lateral_error + k_heading * wrap_angle(heading_error))
steering = clamp(delta_ff + delta_fb, -max_steering_angle_rad, +max_steering_angle_rad)
```

Default configuration values are `k_lat = 0.20` rad/m, `k_heading = 1.4` rad/rad, `wheelbase_m = 2.7` m (`DEFAULT_CONFIG.wheelbase_m`), `max_steering_angle_rad = 0.5` rad (`DEFAULT_CONFIG.max_steering_angle_rad`), and `name = "candidate_lka"`. `speed_mps` is validated on every call (negative and non-finite values are rejected) but is not used in the steering calculation. If `observation.sensor_valid` is `False`, the controller uses a neutral steering fallback of `0.0` rad (neutral steering does not guarantee vehicle safety).

Run a headless candidate simulation from the `TrustDrive` folder (no Pygame needed):

```powershell
python -m controller.run_candidate
python -m controller.run_candidate --curvature 0.01 --lateral -0.8 --heading 0.05
python -m controller.run_candidate --save-csv
```

## Generating scenarios (Phase 5)

`scenarios/` provides three reproducible scenario-generation modes (`presets`, `grid`, and seeded `random`) using `straight` and constant-curvature `curved` roads, strict validation, and versioned JSON save/load under `data/scenarios/`.

```powershell
python -m scenarios.generator --mode presets
python -m scenarios.generator --mode presets --preset-id S4
python -m scenarios.generator --mode grid
python -m scenarios.generator --mode random --count 20 --seed 42
python -m scenarios.generator --mode presets --save
python -m scenarios.generator --mode random --count 20 --seed 42 --save --overwrite
```

Programmatic save/load and controller reuse:

```python
from controller import BaselineLKAController, CandidateLKAController
from scenarios import generate_random_scenarios, load_scenarios, save_scenarios
from simulator import run_simulation

scenarios = generate_random_scenarios(count=20, seed=42)
path = save_scenarios(scenarios, "data/scenarios/random_scenarios.json",
                      generation_mode="random", seed=42, overwrite=True)
loaded = load_scenarios(path)

baseline_result = run_simulation(loaded[0], BaselineLKAController())
candidate_result = run_simulation(loaded[0], CandidateLKAController())
```

## Fault injection (Phase 6)

`faults/` provides configurable, repeatable sensor fault injection separated from vehicle physics and compatible with both `BaselineLKAController` and `CandidateLKAController`:

- **Sensor Bias (`SensorBiasFault`):** adds configurable offsets (`lateral_bias_m`, `heading_bias_rad`, `curvature_bias_1pm`).
- **Missing Data (`MissingDataFault`):** marks observations invalid (`sensor_valid=False`) with `"nan"`, `"zero"`, or `"hold_last"` fill modes and optional seeded intermittent `dropout_probability`.
- **Signal Delay (`SignalDelayFault`):** delays observations by `delay_s` seconds (quantized to integer simulation steps).

Centralized defaults live in `faults/config.py` (`DEFAULT_FAULT_CONFIG`). Faults support time, step, lateral/heading error, distance, and curvature activation conditions (`FaultActivation`), configurable `duration_s`, and per-scenario enable/disable (`FaultInjectionConfig`):

```python
from controller import CandidateLKAController
from faults import FaultInjectionConfig, MissingDataFault, SensorBiasFault, SignalDelayFault
from scenarios import get_preset
from simulator import run_simulation

scenario = get_preset("S3")
fault_cfg = FaultInjectionConfig(
    scenario_ids=("S3",),
    faults=(
        SensorBiasFault(lateral_bias_m=0.35, start_time_s=2.0, duration_s=2.0),
        SignalDelayFault(delay_s=0.10, start_time_s=6.0, duration_s=2.0),
        MissingDataFault(fill_mode="nan", start_time_s=10.0, duration_s=1.0),
    ),
)
result = run_simulation(scenario, CandidateLKAController(), faults=fault_cfg)
```

When `faults` is passed to `SimulationEngine` or `run_simulation`, `result.telemetry` includes `FAULT_TELEMETRY_COLUMNS` (`fault_active`, `active_faults`, `fault_activated`, `fault_deactivated`, `true_lateral_error_m`, `true_heading_error_rad`, `true_curvature_1pm`) alongside the 9 standard `TELEMETRY_COLUMNS`. When `faults=None`, telemetry uses the 9 standard columns unchanged.

## Risk Engine (Phase 7)

`analysis/` provides a deterministic, explainable Risk Engine computing the fixed master risk formula:

```text
R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)
```

where **Severity (S)**, **Likelihood (L)**, **Exposure (E)**, and **Propagation (P)** are each normalized into `[0.0, 1.0]` using configurable prototype assumptions (`RiskEngineConfig`). Invalid, missing, or `ERROR` telemetry raises `InsufficientDataError` / `RiskValidationError` rather than producing misleading scores:

```python
from analysis import evaluate_risk
from controller import CandidateLKAController
from scenarios import get_preset
from simulator import run_simulation

scenario = get_preset("S3")
result = run_simulation(scenario, CandidateLKAController())
assessment = evaluate_risk(result, scenario)
print(assessment.risk_score, assessment.factor_scores)
print(assessment.explanation)
```

## Safety Oracle (Phase 8)

`validation/` interprets Phase 7 `RiskAssessment` outputs using configurable prototype thresholds (`SafetyOracleConfig`) to produce deterministic, explainable safety decisions (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`):

```python
from controller import CandidateLKAController
from scenarios import get_preset
from simulator import run_simulation
from validation import evaluate_run_safety

scenario = get_preset("S3")
result = run_simulation(scenario, CandidateLKAController())
decision = evaluate_run_safety(result, scenario)
print(decision.outcome.value, decision.triggered_rule_ids)
print(decision.explanation)
```

## Baseline vs Candidate Comparison (Phase 9)

`comparison/` evaluates Baseline and Candidate LKA controllers under identical scenario, simulation, fault, risk, and Safety Oracle configurations, comparing SI metrics, risk scores, Safety Oracle outcomes, and trade-offs headlessly:

```python
from comparison import compare_scenario, save_comparison_json
from scenarios import get_preset

result = compare_scenario(get_preset("S4"))
print(result.winner.value, result.risk_and_oracle.risk_score_delta)
print(result.explanation)
# save_comparison_json(result)  # optional persistence under data/comparisons/
```

CLI runner:

```powershell
python -m comparison.run_comparison --preset S4
python -m comparison.run_comparison --all-presets
python -m comparison.run_comparison --preset S4 --save-json --overwrite
```

## Batch Release Gates (Phase 10)

`release/` consumes Phase 9 comparison batches headlessly to produce a deterministic suite-level `ReleaseDecision` (`PASS`, `REVIEW_REQUIRED`, or `BLOCK_RELEASE`), combining independent Phase 8 Safety Oracle verification, baseline-relative regression checks across every domain, and scenario coverage rules:

```python
from comparison import compare_scenarios
from release import evaluate_release_gates, save_release_json
from scenarios import get_presets

presets = get_presets()
batch = compare_scenarios(presets)
decision = evaluate_release_gates(
    batch,
    expected_scenario_ids=[p.scenario_id for p in presets],
)
print(decision.outcome.value, decision.triggered_rule_ids)
print(decision.explanation)
# save_release_json(decision)  # optional persistence under data/releases/
```

## Interactive Dashboard (Phase 11 & Phase 12)

Launch the Streamlit dashboard from the `TrustDrive` folder with `.venv` active:

```powershell
streamlit run app.py
```

Two workspace views are provided:
- **Scenario Lab & 3D Replay:** Select scenarios `S1`–`S6`, choose controller display (`Candidate LKA`, `Baseline LKA`, or `Compare`), select a fault profile (`None (Clean)`, `Sensor Bias`, `Missing Data`, `Signal Delay`), and click **Run Simulation**. Includes a telemetry-driven offline Three.js (`0.147.0` / `r147`) 3D replay viewport, a 7-part **Simulation Explanation** (with verified `st.latex()` equations), full-width Altair charts (Lateral Error Envelope, Steering & Heading Response, Risk `S/L/E/P` Breakdown), and a **Scenario & Fault Guide**.
- **Suite Release Gate (`S1`–`S6`):** Evaluates all six preset scenarios under the active fault profile via Phase 9 `ControllerComparator.summarize_batch()` and Phase 10 `evaluate_release_gates()`, surfacing the aggregate verdict (`PASS`, `REVIEW_REQUIRED`, `BLOCK_RELEASE`), coverage accounting, regressions, and scenario drill-down.

## Using VS Code

1. *File → Open Folder…* and choose the `TrustDrive` folder.
2. Press `Ctrl+Shift+P` → **Python: Select Interpreter** → choose the one in `.venv`.
3. Press `Ctrl+Shift+P` → **Python: Configure Tests** → *pytest* → folder `tests`
   (or just use the terminal command above).

## Project structure

| Folder | Purpose |
|---|---|
| `simulator/` | Road, vehicle model, sensor, telemetry, engine, Pygame viewer (Phase 2) |
| `controller/` | `Controller` interface (Phase 2), `BaselineLKAController` + CLI runner (Phase 3), and `CandidateLKAController` + CLI runner (Phase 4) |
| `scenarios/` | Scenario generation and loading (Phase 5) |
| `faults/` | Sensor fault injection: bias, missing data, delay (Phase 6) |
| `validation/` | Safety Oracle (`PASS` / `REVIEW_REQUIRED` / `BLOCK_RELEASE`, Phase 8) |
| `analysis/` | Risk Engine (Phase 7) |
| `comparison/` | Baseline vs Candidate comparison, fairness guards, and CLI runner (Phase 9) |
| `release/` | Batch release gates, regression checks, coverage rules, and JSON serialization (Phase 10) |
| `dashboard/` | Streamlit UI theme, service bridge, offline 3D scene builder, Altair charts, guides, and views (Phases 11–12) |
| `.streamlit/` | Streamlit dark high-contrast theme configuration |
| `data/scenarios/` | Scenario JSON files |
| `data/results/` | Telemetry and result CSV files (git-ignored) |
| `data/comparisons/` | Optional comparison JSON outputs (git-ignored) |
| `data/releases/` | Optional release gate JSON outputs (git-ignored) |
| `utils/` | Config, shared data structures, logging |
| `tests/` | Pytest tests |

Dependency rule: `utils/` imports from no other TrustDrive package; other packages may
import from `utils/`. The dashboard (`app.py`) only displays results; logic lives in packages.
