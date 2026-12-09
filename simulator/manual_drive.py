"""Manual driving test for the Pygame viewer.

Run from the TrustDrive folder:

    python -m simulator.manual_drive
    python -m simulator.manual_drive --curvature 0.01 --speed 15

Keys: LEFT / A = steer left, RIGHT / D = steer right, SPACE = pause,
R = reset, S = save telemetry CSV to data/results/, ESC = quit.

The steering command ramps towards the limit while a key is held and back to
zero when released (see `update_steering_command`). The simulation advances one
fixed time step per frame at about 1 / time_step_s frames per second.
This is for simulator testing only; it is not an LKA controller.
"""

import argparse
import dataclasses
import sys
from typing import Optional, Sequence

from utils.config import DEFAULT_CONFIG
from utils.data_models import ScenarioConfig

STEERING_RATE_RAD_S = 1.5   # how fast the keyboard steering command changes (illustrative)


def update_steering_command(current_rad: float, direction: int, dt_s: float,
                            rate_rad_s: float, max_rad: float) -> float:
    """Move the steering command towards the key target by at most rate*dt.

    Args:
        current_rad: Present command (rad).
        direction: +1 = left key held, -1 = right key held, 0 = no key.
        dt_s: Time step (s).
        rate_rad_s: Maximum change rate (rad/s).
        max_rad: Steering limit (rad); the target is direction * max_rad.
    """
    target = direction * max_rad
    max_change = rate_rad_s * dt_s
    if current_rad < target:
        return min(current_rad + max_change, target)
    return max(current_rad - max_change, target)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m simulator.manual_drive",
                                     description="Drive the TrustDrive simulator with the keyboard.")
    parser.add_argument("--curvature", type=float, default=0.0,
                        help="road curvature in 1/m (positive = left turn, default 0)")
    parser.add_argument("--speed", type=float, default=DEFAULT_CONFIG.default_speed_mps,
                        help="vehicle speed in m/s")
    parser.add_argument("--lane-width", type=float, default=DEFAULT_CONFIG.lane_width_m,
                        help="lane width in m")
    parser.add_argument("--lateral", type=float, default=0.0,
                        help="initial lateral position in m (left = +)")
    parser.add_argument("--heading", type=float, default=0.0,
                        help="initial heading relative to the road in rad (left = +)")
    parser.add_argument("--duration", type=float, default=300.0,
                        help="maximum run time in seconds")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Open the viewer and drive manually. Returns a process exit code."""
    args = build_parser().parse_args(argv)

    from simulator.engine import SimulationEngine
    from simulator.telemetry import default_result_path, save_telemetry_csv

    try:
        scenario = ScenarioConfig(
            scenario_id="manual_drive",
            road_type="curved" if args.curvature != 0 else "straight",
            speed=args.speed, lane_width=args.lane_width, curvature=args.curvature,
            initial_lateral_position=args.lateral, initial_heading=args.heading)
        config = dataclasses.replace(DEFAULT_CONFIG, duration_s=args.duration)
        engine = SimulationEngine(scenario, config)
    except (TypeError, ValueError) as exc:
        print(f"Invalid settings: {exc}", file=sys.stderr)
        return 2

    try:
        import pygame
    except ImportError:
        print("Pygame is not installed. Run: python -m pip install -r requirements.txt",
              file=sys.stderr)
        return 1
    from simulator.rendering import Renderer

    renderer = Renderer(engine)
    clock = pygame.time.Clock()
    fps = max(1, int(round(1.0 / config.time_step_s)))
    steering = 0.0
    paused = False
    message: Optional[str] = None
    running = True
    try:
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_SPACE:
                        paused = not paused
                    elif event.key == pygame.K_r:
                        engine.reset()
                        steering = 0.0
                        message = "reset"
                    elif event.key == pygame.K_s:
                        path = default_result_path(scenario.scenario_id, "manual")
                        try:
                            save_telemetry_csv(engine.telemetry_dataframe(), path)
                            message = f"saved {path.name}"
                        except OSError as exc:
                            message = f"save failed: {exc}"
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if renderer.handle_click(event.pos):
                        message = "headlights ON" if renderer.headlights_enabled else "headlights OFF"

            keys = pygame.key.get_pressed()
            direction = ((1 if keys[pygame.K_LEFT] or keys[pygame.K_a] else 0)
                         - (1 if keys[pygame.K_RIGHT] or keys[pygame.K_d] else 0))
            steering = update_steering_command(steering, direction, config.time_step_s,
                                               STEERING_RATE_RAD_S, config.max_steering_angle_rad)
            if not paused and not engine.is_finished:
                engine.step(steering)
            renderer.draw(steering, paused, message)
            clock.tick(fps)
    finally:
        renderer.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
