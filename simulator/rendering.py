"""Pygame top-down viewer. DRAWING ONLY: it never changes the simulation.

The view is north-up (world +x to the right, world +y up the screen) and follows
the vehicle's rear axle, so what you see is exactly the mathematical state of
the SimulationEngine: no rotation or smoothing is applied to the picture.

`Camera` is plain Python (no Pygame) so its maths can be tested anywhere.
`Renderer` imports Pygame only when it is created, so importing this module
never needs Pygame or a display.

Vehicle drawing dimensions below are for DISPLAY ONLY (illustrative). The
simulation itself uses just the rear-axle point and the wheelbase.
"""

import math
from typing import List, Optional, Tuple

from simulator.engine import SimulationEngine

# Display-only vehicle body dimensions (m).
VEHICLE_WIDTH_M = 1.8
REAR_OVERHANG_M = 0.9
FRONT_OVERHANG_M = 0.9

# Display colours (R, G, B).
COLOUR_GRASS = (46, 110, 56)
COLOUR_ROAD = (70, 70, 74)
COLOUR_BOUNDARY = (240, 240, 240)
COLOUR_CENTRELINE = (240, 200, 40)
COLOUR_VEHICLE = (50, 120, 230)
COLOUR_VEHICLE_OUTLINE = (255, 255, 255)
COLOUR_HEADING = (255, 90, 60)
COLOUR_TEXT = (255, 255, 255)
COLOUR_WARNING = (255, 120, 120)

# How much road (in metres of arc length) is drawn behind / ahead of the vehicle.
_ROAD_BEHIND_M = 80.0
_ROAD_AHEAD_M = 160.0
_ROAD_SAMPLES = 160
_DASH_M = 3.0


class Camera:
    """World (metres, y up) to screen (pixels, y down) transform centred on a point."""

    def __init__(self, width_px: int, height_px: int, pixels_per_metre: float = 6.0) -> None:
        if width_px <= 0 or height_px <= 0:
            raise ValueError("screen size must be positive")
        if not pixels_per_metre > 0:
            raise ValueError("pixels_per_metre must be > 0")
        self.width_px = int(width_px)
        self.height_px = int(height_px)
        self.pixels_per_metre = float(pixels_per_metre)
        self.centre_x_m = 0.0
        self.centre_y_m = 0.0

    def follow(self, x_m: float, y_m: float) -> None:
        """Centre the view on a world point."""
        self.centre_x_m = float(x_m)
        self.centre_y_m = float(y_m)

    def world_to_screen(self, x_m: float, y_m: float) -> Tuple[int, int]:
        """Convert a world point to integer pixel coordinates."""
        px = self.width_px / 2.0 + (x_m - self.centre_x_m) * self.pixels_per_metre
        py = self.height_px / 2.0 - (y_m - self.centre_y_m) * self.pixels_per_metre
        return int(round(px)), int(round(py))


def vehicle_corners(x_m: float, y_m: float, heading_rad: float,
                    wheelbase_m: float) -> List[Tuple[float, float]]:
    """World coordinates of the 4 body corners; (x, y) is the REAR AXLE."""
    back = -REAR_OVERHANG_M
    front = wheelbase_m + FRONT_OVERHANG_M
    half = VEHICLE_WIDTH_M / 2.0
    cos_h, sin_h = math.cos(heading_rad), math.sin(heading_rad)
    corners = []
    for cx, cy in ((back, half), (front, half), (front, -half), (back, -half)):
        corners.append((x_m + cx * cos_h - cy * sin_h, y_m + cx * sin_h + cy * cos_h))
    return corners


class Renderer:
    """Draws a SimulationEngine in a Pygame window.

    Args:
        engine: The engine to display (read-only use).
        width_px, height_px: Window size.
        pixels_per_metre: Zoom.
    """

    def __init__(self, engine: SimulationEngine, width_px: int = 1000, height_px: int = 700,
                 pixels_per_metre: float = 6.0, caption: str = "TrustDrive simulator") -> None:
        import pygame  # imported here so the rest of the package never needs Pygame

        self._pg = pygame
        self._engine = engine
        self._camera = Camera(width_px, height_px, pixels_per_metre)
        pygame.init()
        pygame.display.set_caption(caption)
        self._screen = pygame.display.set_mode((width_px, height_px))
        try:
            self._font = pygame.font.SysFont("consolas,couriernew,monospace", 16)
        except Exception:  # font lookup can fail on unusual systems
            self._font = pygame.font.Font(None, 20)

    @property
    def screen(self):
        """The Pygame display surface."""
        return self._screen

    def close(self) -> None:
        self._pg.quit()

    # ---- drawing -----------------------------------------------------------
    def _screen_points(self, xs, ys) -> List[Tuple[int, int]]:
        return [self._camera.world_to_screen(float(x), float(y)) for x, y in zip(xs, ys)]

    def _draw_road(self, s_vehicle_m: float) -> None:
        import numpy as np

        pg, road, screen = self._pg, self._engine.road, self._screen
        s = np.linspace(s_vehicle_m - _ROAD_BEHIND_M, s_vehicle_m + _ROAD_AHEAD_M, _ROAD_SAMPLES)
        left = self._screen_points(*road.boundary_xy(s, "left"))
        right = self._screen_points(*road.boundary_xy(s, "right"))
        pg.draw.polygon(screen, COLOUR_ROAD, left + right[::-1])           # road surface
        pg.draw.lines(screen, COLOUR_BOUNDARY, False, left, 3)              # left boundary
        pg.draw.lines(screen, COLOUR_BOUNDARY, False, right, 3)             # right boundary

        # Dashed centreline, aligned to absolute arc length so dashes do not "swim".
        first = math.floor(s[0] / (2 * _DASH_M)) * (2 * _DASH_M)
        dash_start = first
        while dash_start < s[-1]:
            pair = np.array([dash_start, dash_start + _DASH_M])
            points = self._screen_points(*road.centreline_xy(pair))
            pg.draw.line(screen, COLOUR_CENTRELINE, points[0], points[1], 2)
            dash_start += 2 * _DASH_M

    def _draw_vehicle(self) -> None:
        pg, state = self._pg, self._engine.state
        wheelbase = self._engine.config.wheelbase_m
        corners = [self._camera.world_to_screen(x, y)
                   for x, y in vehicle_corners(state.x, state.y, state.heading, wheelbase)]
        pg.draw.polygon(self._screen, COLOUR_VEHICLE, corners)
        pg.draw.polygon(self._screen, COLOUR_VEHICLE_OUTLINE, corners, 2)
        # Heading arrow from the rear axle along the vehicle's heading.
        rear = self._camera.world_to_screen(state.x, state.y)
        tip = self._camera.world_to_screen(state.x + (wheelbase + 1.5) * math.cos(state.heading),
                                           state.y + (wheelbase + 1.5) * math.sin(state.heading))
        pg.draw.line(self._screen, COLOUR_HEADING, rear, tip, 3)
        pg.draw.circle(self._screen, COLOUR_HEADING, rear, 4)               # rear axle point

    def _draw_hud(self, steering_cmd_rad: Optional[float], paused: bool,
                  message: Optional[str]) -> None:
        engine = self._engine
        state = engine.state
        observation = engine.observe()
        limit = engine.config.max_steering_angle_rad
        steering = engine.last_steering_rad if steering_cmd_rad is None else steering_cmd_rad
        status = "running" if engine.status is None else engine.status.value
        lines = [
            f"time     : {engine.time_s:7.2f} s   (step {engine.step_count})",
            f"speed    : {state.speed:6.2f} m/s  ({state.speed * 3.6:5.1f} km/h)",
            f"heading  : {state.heading:+7.3f} rad  ({math.degrees(state.heading):+7.1f} deg)",
            f"lat error: {observation.lateral_error:+7.3f} m    (left = +)",
            f"hdg error: {observation.heading_error:+7.3f} rad",
            f"steering : {steering:+7.3f} rad  (limit +-{limit:.2f})",
            f"status   : {status}" + ("  [PAUSED]" if paused else ""),
        ]
        if message:
            lines.append(message)
        for index, text in enumerate(lines):
            colour = COLOUR_WARNING if (index == 6 and engine.status is not None) else COLOUR_TEXT
            surface = self._font.render(text, True, colour)
            self._screen.blit(surface, (12, 10 + index * 20))
        help_text = "LEFT/RIGHT or A/D steer | SPACE pause | R reset | S save CSV | ESC quit"
        self._screen.blit(self._font.render(help_text, True, COLOUR_TEXT),
                          (12, self._camera.height_px - 26))

    def draw(self, steering_cmd_rad: Optional[float] = None, paused: bool = False,
             message: Optional[str] = None) -> None:
        """Draw one frame from the engine's current state and show it."""
        state = self._engine.state
        s_vehicle, _, _ = self._engine.road.project(state.x, state.y)
        self._camera.follow(state.x, state.y)
        self._screen.fill(COLOUR_GRASS)
        self._draw_road(s_vehicle)
        self._draw_vehicle()
        self._draw_hud(steering_cmd_rad, paused, message)
        self._pg.display.flip()
