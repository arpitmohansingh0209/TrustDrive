# TrustDrive – Phase 12 Handover, Demo Guide & Technical Q&A

## 1. Final Project Status

- **Project:** TrustDrive — Risk-Based Virtual Validation for Software-Defined Vehicles (LKA SIL Proof of Concept)
- **Active branch:** `phase-2-simulation`
- **Committed baseline:** Phase 10 (`5e86a0f`), Phase 11 (`0285e74`)
- **Phase 12 status:** **COMPLETE locally** (awaiting review, commit, and push; `simulator/rendering.py.backup` untouched)
- **Verification executed in Phase 12:**
  - `.\.venv\Scripts\python.exe -m pytest -q`: **441 passed in 53.28s** (395 Phase 1–10 + 46 Phase 11–12 dashboard tests)
  - `.\.venv\Scripts\python.exe -m compileall -q app.py dashboard tests`: exit code `0`
  - `git diff --check`: clean
  - Live Streamlit startup (`streamlit run app.py --server.headless true --server.port 8509`): `/_stcore/health` → `200 ok`, `/` → `200`

---

## 2. Final Dashboard Colour Palette (Refreshed High-Contrast Slate)

| Token | Hex | Role |
|---|---|---|
| `background` | `#181C22` | Main canvas & 3D viewport frame |
| `surface` | `#222831` | Sidebar, KPI cards, chart surfaces, 3D control bar |
| `elevated_surface` | `#2C3440` | Interactive buttons, outcome badges, hover states |
| `border` | `#3D4756` | Crisp 1 px card borders & chart gridlines |
| `text_primary` | `#F5F7FA` | Primary headings, KPI readouts, HUD values |
| `text_secondary` | `#B8C1CC` | Axis labels, captions, units, metadata |
| `candidate_amber` | `#FF9124` | Candidate LKA traces, solid 3D vehicle, primary action |
| `baseline_titanium` | `#CBD5E1` | Baseline LKA traces, 3D ghost vehicle |
| `status_pass` | `#2ECC71` | `PASS` verdict & healthy sensor cone |
| `status_review` | `#FACC15` | `REVIEW_REQUIRED` verdict, fault window shading & bias cues |
| `status_block` | `#F45B5B` | `BLOCK_RELEASE` verdict, off-road limits & termination markers |
| `road_asphalt` / `road_marking` | `#2D333B` / `#F3DFB0` | 3D road surface and lane edge/centreline markings |

---

## 3. Practical 5–10 Minute Live Demonstration Guide

**Pre-demo launch (from `TrustDrive/`):**
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

1. **Minute 0–1 — Project Introduction & Architecture:**
   - Explain the problem: validating software updates to a Lane Keeping Assist (LKA) controller in Software-in-the-Loop (SIL) before road testing.
   - Walk left-to-right through the pipeline: **Scenario (`S1`–`S6`) → Closed-Loop Simulation (Bicycle Model + LKA) → Fault Injection → Risk Engine (`R`) → Safety Oracle → Baseline vs Candidate Comparison → Batch Release Gate**.
2. **Minute 1–3 — Clean Curve Simulation & Baseline vs. Candidate (`S4`, `Compare`, `None`):**
   - Point out the default **`S4 — Sharp Curve – High Speed`** (`k = +0.010 1/m`, `R = 100 m`, `22.22 m/s`).
   - In the **3D Telemetry Replay** centerpiece, switch camera presets (`Chase` → `Overhead` → `Hood`) and toggle `Candidate` / `Baseline` / `Compare`: show the solid amber Candidate vehicle tracking near lane centre (`~0.014 m` steady-state offset) while the titanium Baseline ghost drifts outward (`~0.196 m` steady-state offset) because Baseline lacks curvature feedforward.
   - Scroll to **Simulation Explanation** (Expected vs. Observed KPIs + expandable `st.latex()` Mathematical Model) and the full-width **Lateral Error** and **Steering & Heading** charts showing `Candidate R ≈ 15.00` vs `Baseline R ≈ 15.90` (`winner = candidate`, both `PASS`).
3. **Minute 3–5 — Fault Injection (`Sensor Bias` on `S4`):**
   - In the sidebar, change **Fault Profile** to **`Sensor Bias`** and click **Run Simulation**.
   - Show the shaded amber window (`t ∈ [2.0 s, 4.0 s)`), the 3D dashed perceived-centreline cue (`+0.35 m` sensor bias), and the dotted `"Sensor Obs"` trace vs physical `"Physical"` truth in Chart 1—explaining why the controller steers right even though physics did not change.
4. **Minute 5–7 — Critical Dropout & Safety Oracle (`Missing Data` on `S4`):**
   - Switch **Fault Profile** to **`Missing Data`** and click **Run Simulation**.
   - Show the 3D sensor cone dropping out (`sensor_valid=False`), neutral `0.0 rad` steering fallback, and the red **Early Termination** beacon at `t = 2.98 s` (`|e_lat| = 2.31 m > 2.25 m` off-road limit).
   - Point to **Risk Breakdown** (`R ≈ 84.68`, dominant factor **Severity `S`**) and **Safety Oracle Decision** (`BLOCK_RELEASE`, explaining fail-closed physical-truth evaluation so `NaN` observations never hide an off-road crash).
5. **Minute 7–9 — Suite Release Gate (`S1`–`S6`):**
   - Switch **Workspace** to **`Suite Release Gate`**.
   - Show **`Missing Data`** → **`BLOCK_RELEASE`** (`S4`, `S6` blocked; `S3` review; `S1/S2/S5` pass).
   - Optionally switch Fault Profile to **`Sensor Bias`** → **`REVIEW_REQUIRED`** (even though individual runs `PASS` the Oracle, Phase 10 catches baseline-relative regression across `S1`–`S6`), then back to **`None (Clean)`** → **`PASS` (`6/6`)**.
6. **Minute 9–10 — Honest Prototype Limitations & Wrap-up:**
   - State clearly: simplified 2D kinematic bicycle model, constant speed, straight/constant-curvature roads only, and illustrative prototype thresholds (not ISO 26262 / SOTIF certified).

---

## 4. Technical Evaluator Q&A

- **Q: Why use Software-in-the-Loop (SIL) before vehicle testing?**
  **A:** SIL lets us run deterministic, repeatable regression tests across edge cases and injected sensor faults (`S1`–`S6` runs in ~0.3 s) to catch tracking regressions or unsafe fallbacks before hardware-in-the-loop or proving-ground trials.
- **Q: What vehicle model and controllers are implemented?**
  **A:** `simulator/vehicle_model.py` uses a rear-axle explicit-Euler `KinematicBicycleModel` (`dx = v cos ψ dt`, `dy = v sin ψ dt`, `dψ = (v/L) tan δ dt`, constant speed, clamped to `±0.5 rad`). `BaselineLKAController` uses proportional lateral + heading feedback (`δ_fb = -(0.15 e_lat + 1.2 e_heading)`). `CandidateLKAController` adds kinematic curvature feedforward (`δ_ff = atan(L·κ)`) plus feedback (`0.20`, `1.4`). Both fall back to `0.0 rad` when `sensor_valid=False`.
- **Q: How does fault injection avoid corrupting physics?**
  **A:** `FaultInjector` (`faults/injector.py`) wraps `LaneSensor` observations (`Signal Delay → Sensor Bias → Missing Data`) for the controller only, while `SimulationEngine` uses ground-truth `LaneSensor` errors for physical off-road termination and logs `true_lateral_error_m` / `true_heading_error_rad` alongside corrupted observations. Paired Baseline/Candidate runs always use independent `FaultInjector` instances.
- **Q: How is the Risk Score `R` computed, and can `NaN` telemetry cheat it?**
  **A:** `R = 100 * (0.40*S + 0.25*L + 0.15*E + 0.20*P)` (`analysis/risk_engine.py`), with `S, L, E, P ∈ [0, 1]`. When fault columns are present, Severity and Likelihood strictly evaluate physical `true_*` columns so `NaN` or `zero` dropouts never mask an off-road excursion, while Propagation captures fault duration, error growth, sensor-vs-truth discrepancy, and RMS steering rate.
- **Q: How does the Safety Oracle differ from the Risk Engine and Comparison?**
  **A:** Phase 7 computes continuous risk `R` and factor scores; Phase 8 `SafetyOracle` applies deterministic rule gates (`R < 25` PASS, `[25, 60)` REVIEW, `>= 60` BLOCK, plus factor, departure, and early-termination gates, failing closed on `ERROR`/insufficient data); Phase 9 `ControllerComparator` determines relative performance (`winner`) under verified identical `ExecutionConditions` (`condition_fingerprint`) without mixing relative wins with absolute safety.
- **Q: Why can a scenario `PASS` the Safety Oracle yet trigger `REVIEW_REQUIRED` or `BLOCK_RELEASE` in Phase 10?**
  **A:** Phase 10 `ReleaseGateEvaluator` enforces three orthogonal gates: (1) absolute candidate safety via `SafetyOracle`, (2) baseline-relative regressions across individual tracking/margin/control/fault domains (preventing overall `R` from masking a regression—e.g. under `Sensor Bias` across `S1`–`S6`), and (3) scenario coverage sufficiency (`6/6` unique scenarios).
- **Q: Is the 3D visualization running separate physics in the browser?**
  **A:** No. `dashboard/scene_3d.py` pre-computes road geometry from `simulator.road.Road` and serializes recorded `SimulationResult.telemetry` with strict JSON (`allow_nan=False`, `NaN` → `null`). Three.js (`0.147.0` / `r147`, MIT, locally vendored) only replays recorded poses and displays telemetry-grounded fault indicators.
- **Q: What are the key limitations and assumptions?**
  **A:** Constant forward speed, no tyre slip or lateral dynamics, rear-axle point off-road check (ignores vehicle body dimensions), straight and constant-curvature roads only, speed-independent controllers with neutral `0.0 rad` invalid-sensor fallback, and illustrative prototype thresholds—not automotive certification criteria.
