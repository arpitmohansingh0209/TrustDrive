# TrustDrive – Architecture

Target workflow: generate scenario → run LKA controller → inject fault → detect unsafe
behaviour → compare software versions → release recommendation (PASS / REVIEW REQUIRED /
BLOCK RELEASE). Simplified 2D simulation, synthetic scenarios, illustrative thresholds only.

## Modules (state after Phase 1)

| Package | State | Responsibility |
|---|---|---|
| `utils/config.py` | implemented | `SimulationConfig` (frozen dataclass), `DEFAULT_CONFIG` |
| `utils/data_models.py` | implemented | `VehicleState`, `ScenarioConfig`, `Observation`, `SimulationStatus`, `SimulationResult` |
| `utils/logger.py` | implemented | `configure_logging()`, `get_logger()` under the `trustdrive` namespace |
| `simulator/`, `controller/`, `scenarios/`, `faults/`, `validation/`, `analysis/` | empty packages | later phases |
| `app.py` | minimal | Streamlit page; display only, no business logic |
| `data/scenarios`, `data/results` | folders | JSON scenarios in, CSV telemetry/results out (results git-ignored) |

## Dependency rules
- `utils` imports from no other TrustDrive package (standard library + pandas only).
- Every other package may import from `utils`. Avoid import cycles; verify with fresh-process imports.
- `app.py` is never imported by other modules.
- The Safety Oracle (`validation/`) must judge telemetry only, never controller internals.

## Conventions (documented in `utils/data_models.py`)
Metres, seconds, m/s, radians, curvature in 1/m. x forward, y LEFT, heading counter-clockwise from +x.
Positive `lateral_error` / `initial_lateral_position` = left of lane centre. Positive `heading_error` /
`initial_heading` = pointing left of the lane direction. Positive `curvature` = lane curves left.
