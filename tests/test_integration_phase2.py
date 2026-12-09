"""Phase 2 integration tests: scenario -> engine -> telemetry -> CSV, plus viewer helpers.

No test here needs a keyboard or a visible window. The Pygame test is skipped
automatically if Pygame is not installed, and uses SDL's "dummy" video driver.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from controller.base import Controller
from simulator import (TELEMETRY_COLUMNS, SimulationEngine, default_result_path,
                       run_simulation, save_result_csv)
from simulator.manual_drive import build_parser, main, update_steering_command
from simulator.rendering import Camera, vehicle_corners
from tests.test_engine import ConstantSteering
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationStatus

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class SimpleFeedback(Controller):
    """Test double only (NOT the Phase 3 LKA controller): steers against the errors."""

    @property
    def name(self):
        return "simple_feedback_test_double"

    def steer(self, observation, speed_mps):
        return -(observation.heading_error + math.atan(observation.lateral_error / max(speed_mps, 1.0)))


def test_json_scenario_to_csv_pipeline(tmp_path):
    # 1. scenario stored as JSON (Phase 1 model), loaded back
    scenario = ScenarioConfig("integration_straight", "straight", 20.0, 3.5,
                              initial_lateral_position=1.0, initial_heading=0.05)
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario.to_dict()), encoding="utf-8")
    loaded = ScenarioConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))

    # 2. closed-loop run through the pluggable controller interface
    result = run_simulation(loaded, SimpleFeedback(), SimulationConfig(duration_s=20.0))
    assert result.simulation_status is SimulationStatus.COMPLETED
    df = result.telemetry
    assert list(df.columns) == list(TELEMETRY_COLUMNS)
    assert abs(df["lateral_error_m"].iloc[-1]) < 0.01          # the test double recentres the vehicle
    assert df["steering_angle_rad"].abs().max() <= DEFAULT_CONFIG.max_steering_angle_rad

    # 3. CSV saved and reloaded
    csv_path = save_result_csv(result, tmp_path / "results")
    assert csv_path == default_result_path("integration_straight", result.controller_name,
                                           tmp_path / "results")
    reloaded = pd.read_csv(csv_path)
    assert list(reloaded.columns) == list(TELEMETRY_COLUMNS) and len(reloaded) == len(df)
    assert abs(reloaded["x_m"].iloc[-1] - df["x_m"].iloc[-1]) < 1e-9


def test_curved_road_pipeline_completes_without_leaving_the_lane():
    scenario = ScenarioConfig("integration_curve", "curved", 15.0, 3.5, curvature=0.005,
                              initial_lateral_position=-0.8)
    result = run_simulation(scenario, SimpleFeedback(), SimulationConfig(duration_s=20.0))
    assert result.simulation_status is SimulationStatus.COMPLETED
    assert result.telemetry["lateral_error_m"].abs().max() < 1.75


def test_uncontrolled_vehicle_is_terminated_early_end_to_end():
    scenario = ScenarioConfig("integration_drift", "straight", 20.0, 3.5, initial_heading=0.2)
    result = run_simulation(scenario, ConstantSteering(0.0), SimulationConfig(duration_s=20.0))
    assert result.simulation_status is SimulationStatus.TERMINATED_EARLY
    assert result.telemetry["time_s"].iloc[-1] < 20.0


def test_simulator_package_does_not_import_pygame_or_streamlit():
    code = ("import sys; import simulator, simulator.engine, controller; "
            "bad = [m for m in ('pygame', 'streamlit') if m in sys.modules]; "
            "sys.exit(1 if bad else 0)")
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT))
    assert completed.returncode == 0


def test_camera_transform():
    camera = Camera(1000, 700, pixels_per_metre=6.0)
    camera.follow(10.0, 5.0)
    assert camera.world_to_screen(10.0, 5.0) == (500, 350)          # followed point is the screen centre
    assert camera.world_to_screen(11.0, 5.0) == (506, 350)          # +x goes right
    assert camera.world_to_screen(10.0, 6.0) == (500, 344)          # +y (left of the road) goes UP the screen
    with pytest.raises(ValueError):
        Camera(0, 700)
    with pytest.raises(ValueError):
        Camera(100, 100, pixels_per_metre=0.0)


def test_vehicle_corners_use_rear_axle_reference():
    corners = vehicle_corners(0.0, 0.0, 0.0, wheelbase_m=2.7)
    xs = [c[0] for c in corners]
    assert min(xs) < 0.0 < 2.7 < max(xs)                            # rear overhang behind, nose ahead
    rotated = vehicle_corners(0.0, 0.0, math.pi / 2, wheelbase_m=2.7)   # pointing along +y
    assert max(c[1] for c in rotated) > 3.0


def test_keyboard_steering_helper_is_rate_limited():
    value = update_steering_command(0.0, +1, 0.02, 1.5, 0.5)
    assert abs(value - 0.03) < 1e-12                                # rate * dt, not a jump to the limit
    assert update_steering_command(0.49, +1, 0.02, 1.5, 0.5) == 0.5 # never beyond the limit
    assert update_steering_command(0.0, -1, 0.02, 1.5, 0.5) < 0     # right key -> negative
    assert abs(update_steering_command(0.2, 0, 0.02, 1.5, 0.5) - 0.17) < 1e-12   # returns to zero


def test_manual_drive_argument_handling():
    args = build_parser().parse_args(["--curvature", "0.01", "--speed", "12"])
    assert args.curvature == 0.01 and args.speed == 12.0
    assert main(["--lane-width", "-1"]) == 2                        # invalid settings: exit code 2, no window


def test_headless_renderer_draws_the_engine_state():
    pygame = pytest.importorskip("pygame")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")               # no real window
    from simulator.rendering import Renderer

    scenario = ScenarioConfig("render_t", "curved", 10.0, 3.5, curvature=0.01)
    engine = SimulationEngine(scenario, SimulationConfig(duration_s=2.0))
    renderer = Renderer(engine, width_px=400, height_px=300)
    try:
        for _ in range(5):
            engine.step(0.05)
            renderer.draw(0.05)
        assert renderer.screen.get_size() == (400, 300)
        # The vehicle is drawn at the screen centre (the camera follows the rear axle area).
        assert renderer.screen.get_at((200, 150)) != pygame.Color(46, 110, 56)   # not plain grass
    finally:
        renderer.close()
