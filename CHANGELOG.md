# Changelog

Phase 1 cleanup and Phase 2 are kept in separate sections (and separate Git commits).

## Phase 2 – 2D driving simulator

### New files
- `simulator/road.py`, `simulator/vehicle_model.py`, `simulator/sensor.py`, `simulator/telemetry.py`,
  `simulator/engine.py`, `simulator/rendering.py`, `simulator/manual_drive.py`
- `controller/base.py`
- `tests/test_road.py`, `tests/test_vehicle_model.py`, `tests/test_sensor.py`, `tests/test_telemetry.py`,
  `tests/test_engine.py`, `tests/test_integration_phase2.py`

### Modified files
- `utils/config.py`: added `max_steering_angle_rad = 0.5` and `offroad_margin_m = 0.5` (backward compatible)
- `tests/test_config.py`: added tests for the two new fields (existing tests unchanged)
- `simulator/__init__.py`, `controller/__init__.py`: public exports (previously empty)
- `ARCHITECTURE.md`, `README.md`, `PROJECT_STATUS.md`, `HANDOVER.md`

### Deleted files
None.

### Important technical changes
- Kinematic bicycle model with explicit Euler integration, rear-axle reference, steering clamp.
- Road geometry for straight and constant-curvature roads with the Phase 1 sign conventions.
- Telemetry schema fixed (`TELEMETRY_COLUMNS`), N steps -> N + 1 rows, CSV saving under `data/results/`.
- Simplified rear-axle off-road termination: `abs(lateral_error) > lane_width/2 + offroad_margin_m`.
- Pygame is only imported by the viewer modules, lazily, so the simulation runs without it.

### Phase 2 final review and verification

- Redesigned the Pygame viewer with a cinematic night-track interface.
- Added a clickable headlight toggle and refined the vehicle HUD and speed display.
- Added finite-speed validation to `LaneSensor`.
- Added tests for NaN and infinite vehicle speeds.
- Strengthened `SimulationConfig` validation to reject NaN and infinite numeric parameters.
- Final local Windows test run: **145 passed**.
- Python compilation check completed successfully.

## Phase 1 cleanup (documentation and test gap closure)
Added after Phase 1 was verified locally; no Phase 1 source code was changed.

### New files
- `ARCHITECTURE.md`
- `CHANGELOG.md`
- `tests/test_integration_phase1.py` (config + data models + logger integration test)

### Modified files
None.

## Phase 1 – Project foundation (commit `b2ad16e`)
Package structure, `utils/config.py`, `utils/data_models.py`, `utils/logger.py`, minimal
`app.py`, unit tests, README, PROJECT_STATUS and HANDOVER.
