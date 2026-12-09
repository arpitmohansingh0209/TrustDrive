"""Cinematic night-track Pygame viewer for TrustDrive.

DRAWING ONLY: this renderer never changes simulation state or physics.
The camera remains north-up and follows the vehicle's rear axle.
"""

import math
from typing import List, Optional, Tuple

from simulator.engine import SimulationEngine


# Display-only vehicle dimensions (metres).
VEHICLE_WIDTH_M = 1.8
REAR_OVERHANG_M = 0.9
FRONT_OVERHANG_M = 0.9

# Window/layout.
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 800
SIDEBAR_WIDTH = 310
BOTTOM_BAR_HEIGHT = 48

# Cinematic proving-ground palette.
BG_OUTSIDE = (10, 13, 17)
BG_VIEW = (15, 19, 24)
BG_PANEL = (20, 24, 29)
BG_PANEL_ALT = (25, 29, 34)
COLOUR_ASPHALT = (43, 47, 51)
COLOUR_ASPHALT_LIGHT = (49, 53, 57)
COLOUR_SHOULDER = (31, 35, 38)
COLOUR_EDGE = (171, 153, 112)
COLOUR_LANE = (211, 185, 119)
COLOUR_AMBER = (218, 151, 72)
COLOUR_AMBER_DIM = (113, 79, 43)
COLOUR_TEXT = (226, 222, 211)
COLOUR_MUTED = (139, 139, 133)
COLOUR_GREEN = (119, 169, 125)
COLOUR_RED = (190, 91, 78)
COLOUR_BLUE = (92, 139, 163)
# Cartoon race-car styling (display only; original design, not a character replica).
COLOUR_CAR = (202, 43, 36)
COLOUR_CAR_LIGHT = (244, 91, 66)
COLOUR_GLASS = (28, 51, 69)
COLOUR_TYRE = (8, 10, 12)
COLOUR_WHITE = (245, 240, 224)
COLOUR_RACE_YELLOW = (245, 190, 52)
COLOUR_EYE_BLUE = (55, 155, 220)
COLOUR_SMILE = (55, 22, 20)

_ROAD_BEHIND_M = 55.0
_ROAD_AHEAD_M = 105.0
_ROAD_SAMPLES = 180
_DASH_M = 3.0


class Camera:
    """World (metres, y up) to screen (pixels, y down) transform."""

    def __init__(self, width_px: int, height_px: int,
                 pixels_per_metre: float = 10.0) -> None:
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
        self.centre_x_m = float(x_m)
        self.centre_y_m = float(y_m)

    def world_to_screen(self, x_m: float, y_m: float) -> Tuple[int, int]:
        px = self.width_px / 2.0 + (x_m - self.centre_x_m) * self.pixels_per_metre
        py = self.height_px / 2.0 - (y_m - self.centre_y_m) * self.pixels_per_metre
        return int(round(px)), int(round(py))


def vehicle_corners(x_m: float, y_m: float, heading_rad: float,
                    wheelbase_m: float) -> List[Tuple[float, float]]:
    """World coordinates of display-only body corners; (x, y) is rear axle."""
    back = -REAR_OVERHANG_M
    front = wheelbase_m + FRONT_OVERHANG_M
    half = VEHICLE_WIDTH_M / 2.0
    cos_h, sin_h = math.cos(heading_rad), math.sin(heading_rad)
    corners = []
    for cx, cy in ((back, half), (front, half), (front, -half), (back, -half)):
        corners.append((x_m + cx * cos_h - cy * sin_h,
                        y_m + cx * sin_h + cy * cos_h))
    return corners


class Renderer:
    """Cinematic night-track drawing interface for SimulationEngine."""
    def handle_click(self, position):
        if (self._headlight_button_rect is not None
                and self._headlight_button_rect.collidepoint(position)):
            self.headlights_enabled = not self.headlights_enabled
            return True
        return False
    
    def __init__(self, engine: SimulationEngine, width_px: int = WINDOW_WIDTH,
                 height_px: int = WINDOW_HEIGHT, pixels_per_metre: float = 10.0,
                 caption: str = "TrustDrive | Night Test") -> None:
        import pygame

        self.headlights_enabled = False
        self._headlight_button_rect = None
        self._pg = pygame
        self._engine = engine
        self.width = int(width_px)
        self.height = int(height_px)
        self.sidebar_width = min(SIDEBAR_WIDTH, max(260, self.width // 3))
        self.sidebar_x = self.width - self.sidebar_width
        self.view_width = self.sidebar_x
        self.bottom_bar_height = BOTTOM_BAR_HEIGHT
        self._camera = Camera(self.view_width, self.height, pixels_per_metre)

        pygame.init()
        pygame.display.set_caption(caption)
        self._screen = pygame.display.set_mode((self.width, self.height))

        self._font_tiny = pygame.font.SysFont("consolas", 11)
        self._font_small = pygame.font.SysFont("consolas", 12)
        self._font = pygame.font.SysFont("consolas", 14)
        self._font_bold = pygame.font.SysFont("consolas", 15, bold=True)
        self._font_title = pygame.font.SysFont("arial", 19, bold=True)
        self._font_value = pygame.font.SysFont("consolas", 25, bold=True)

        # Soft headlight overlay, composed each frame in screen space.
        self._light_layer = pygame.Surface((self.view_width, self.height), pygame.SRCALPHA)

    @property
    def screen(self):
        return self._screen

    def close(self) -> None:
        self._pg.quit()

    def _text(self, value: str, position: Tuple[int, int], colour=COLOUR_TEXT,
              font=None) -> None:
        if font is None:
            font = self._font
        self._screen.blit(font.render(str(value), True, colour), position)

    def _screen_points(self, xs, ys):
        return [self._camera.world_to_screen(float(x), float(y))
                for x, y in zip(xs, ys)]

    def _local_to_world(self, x: float, y: float, state):
        c, s = math.cos(state.heading), math.sin(state.heading)
        return state.x + x * c - y * s, state.y + x * s + y * c

    def _draw_environment(self) -> None:
        pg = self._pg
        self._screen.fill(BG_OUTSIDE)
        pg.draw.rect(self._screen, BG_VIEW,
                     (0, 0, self.view_width, self.height - self.bottom_bar_height))
        # Very restrained vignette-like bands at the viewport edges.
        pg.draw.rect(self._screen, (12, 15, 19), (0, 0, self.view_width, 54))
        pg.draw.rect(self._screen, (12, 15, 19),
                     (0, self.height - self.bottom_bar_height - 18,
                      self.view_width, 18))

    def _draw_road(self, s_vehicle_m: float) -> None:
        import numpy as np
        pg, road = self._pg, self._engine.road
        s = np.linspace(s_vehicle_m - _ROAD_BEHIND_M,
                        s_vehicle_m + _ROAD_AHEAD_M, _ROAD_SAMPLES)
        left = self._screen_points(*road.boundary_xy(s, "left"))
        right = self._screen_points(*road.boundary_xy(s, "right"))
        road_poly = left + right[::-1]

        # Dark shoulder, asphalt, then fine road-edge lines.
        pg.draw.lines(self._screen, COLOUR_SHOULDER, False, left, 15)
        pg.draw.lines(self._screen, COLOUR_SHOULDER, False, right, 15)
        pg.draw.polygon(self._screen, COLOUR_ASPHALT, road_poly)

        # Sparse road-surface flecks follow the road geometry.
        texture_s = np.arange(s[0], s[-1], 4.5)
        tx, ty = road.centreline_xy(texture_s)
        nx, ny = road.centreline_xy(texture_s + 0.2)
        offset = min(0.75, self._engine.config.lane_width_m * 0.22)
        for i, (cx, cy, fx, fy) in enumerate(zip(tx, ty, nx, ny)):
            dx, dy = float(fx - cx), float(fy - cy)
            length = math.hypot(dx, dy) or 1.0
            normal_x, normal_y = -dy / length, dx / length
            side = -1.0 if i % 2 else 1.0
            px = float(cx) + normal_x * offset * side
            py = float(cy) + normal_y * offset * side
            point = self._camera.world_to_screen(px, py)
            shade = 61 + (i % 3) * 4
            pg.draw.circle(self._screen, (shade, shade, shade), point, 1)

        pg.draw.lines(self._screen, COLOUR_EDGE, False, left, 2)
        pg.draw.lines(self._screen, COLOUR_EDGE, False, right, 2)

        # Broken centreline with a warm, aged-paint colour.
        dash_start = math.floor(s[0] / (2 * _DASH_M)) * (2 * _DASH_M)
        while dash_start < s[-1]:
            pair = np.array([dash_start, dash_start + _DASH_M])
            points = self._screen_points(*road.centreline_xy(pair))
            pg.draw.line(self._screen, COLOUR_LANE, points[0], points[1], 3)
            dash_start += 2 * _DASH_M

        # Small amber reflectors along both road edges; deterministic and subtle.
        reflector_start = math.floor(s[0] / 12.0) * 12.0
        while reflector_start < s[-1]:
            sample = np.array([reflector_start])
            for side in ("left", "right"):
                rx, ry = road.boundary_xy(sample, side)
                point = self._camera.world_to_screen(float(rx[0]), float(ry[0]))
                pg.draw.circle(self._screen, COLOUR_AMBER_DIM, point, 2)
            reflector_start += 12.0

    def _draw_headlights(self) -> None:
        if not self.headlights_enabled:
            return
        pg, state = self._pg, self._engine.state
        wheelbase = self._engine.config.wheelbase_m
        half = VEHICLE_WIDTH_M * 0.38
        front = wheelbase + FRONT_OVERHANG_M * 0.72
        near_left = self._camera.world_to_screen(*self._local_to_world(front, half, state))
        near_right = self._camera.world_to_screen(*self._local_to_world(front, -half, state))
        far_left = self._camera.world_to_screen(*self._local_to_world(front + 18.0, 5.2, state))
        far_right = self._camera.world_to_screen(*self._local_to_world(front + 18.0, -5.2, state))
        self._light_layer.fill((0, 0, 0, 0))
        pg.draw.polygon(self._light_layer, (236, 190, 119, 20),
                        [near_left, far_left, far_right, near_right])
        pg.draw.circle(self._light_layer, (239, 190, 119, 26), near_left, 18)
        pg.draw.circle(self._light_layer, (239, 190, 119, 26), near_right, 18)
        self._screen.blit(self._light_layer, (0, 0))

    def _draw_vehicle(self) -> None:
        """Draw a playful red race car; all styling is display-only."""
        pg, state = self._pg, self._engine.state
        wheelbase = self._engine.config.wheelbase_m
        corners_world = vehicle_corners(state.x, state.y, state.heading, wheelbase)
        corners = [self._camera.world_to_screen(x, y) for x, y in corners_world]

        # Shadow and glossy red body.
        shadow = [(x + 3, y + 4) for x, y in corners]
        pg.draw.polygon(self._screen, (5, 7, 9), shadow)
        pg.draw.polygon(self._screen, COLOUR_CAR, corners)
        pg.draw.polygon(self._screen, COLOUR_CAR_LIGHT, corners, 1)

        half = VEHICLE_WIDTH_M / 2.0

        def screen_local(x: float, y: float):
            return self._camera.world_to_screen(
                *self._local_to_world(x, y, state)
            )

        # Dark windshield.
        glass_local = ((0.20, half * 0.72), (wheelbase * 0.68, half * 0.72),
                       (wheelbase * 0.68, -half * 0.72), (0.20, -half * 0.72))
        glass = [screen_local(x, y) for x, y in glass_local]
        pg.draw.polygon(self._screen, COLOUR_GLASS, glass)
        pg.draw.lines(self._screen, (112, 145, 158), True, glass, 1)

        # Two expressive eyes on the windshield, looking towards the nose.
        eye_x = wheelbase * 0.57
        eye_y = half * 0.34
        eye_radius = max(3, int(self._camera.pixels_per_metre * 0.22))
        pupil_radius = max(1, eye_radius // 2)
        for side in (-1, 1):
            ex, ey = screen_local(eye_x, side * eye_y)
            pg.draw.circle(self._screen, (250, 248, 235), (ex, ey), eye_radius)
            # Pupils sit slightly forward, so the car appears focused on the road.
            px, py = screen_local(eye_x + 0.08, side * eye_y + 0.035)
            pg.draw.circle(self._screen, COLOUR_EYE_BLUE, (px, py), pupil_radius)
            pg.draw.circle(self._screen, (12, 24, 35), (px, py), max(1, pupil_radius - 1))

        # Yellow lightning-bolt graphics along both sides of the hood.
        bolt_local = ((0.48, 0.67), (0.92, 0.67), (0.78, 0.42),
                      (1.42, 0.42), (0.82, 0.12), (0.94, 0.48),
                      (0.48, 0.48))
        for side in (-1, 1):
            bolt = [screen_local(x, side * y) for x, y in bolt_local]
            pg.draw.polygon(self._screen, COLOUR_RACE_YELLOW, bolt)

        # Small original race number on the bonnet (not the character's number).
        number_font = self._pg.font.SysFont("arial", 10, bold=True)
        number_pos = screen_local(wheelbase * 0.88, 0.0)
        number_surface = number_font.render("27", True, (255, 246, 220))
        number_rect = number_surface.get_rect(center=number_pos)
        self._screen.blit(number_surface, number_rect)

        # Four display-only racing tyres.
        for wx, wy in ((-0.10, half), (-0.10, -half),
                       (wheelbase, half), (wheelbase, -half)):
            px, py = screen_local(wx, wy)
            pg.draw.circle(self._screen, COLOUR_TYRE, (px, py), 5)
            pg.draw.circle(self._screen, (75, 78, 80), (px, py), 2)

        # Friendly curved smile on the front bumper.
        smile_points = [
            screen_local(wheelbase + 0.78, -0.43),
            screen_local(wheelbase + 0.86, -0.25),
            screen_local(wheelbase + 0.89, 0.0),
            screen_local(wheelbase + 0.86, 0.25),
            screen_local(wheelbase + 0.78, 0.43),
        ]
        pg.draw.lines(self._screen, COLOUR_SMILE, False, smile_points, 2)

        # Headlamp markers and rear lamps.
        for wx, wy in ((wheelbase + 0.65, half * 0.55),
                       (wheelbase + 0.65, -half * 0.55)):
            point = screen_local(wx, wy)
            pg.draw.circle(self._screen, (255, 225, 164), point, 3)
        for wx, wy in ((-0.72, half * 0.55), (-0.72, -half * 0.55)):
            point = screen_local(wx, wy)
            pg.draw.circle(self._screen, (177, 65, 55), point, 3)

        # Retain rear-axle and heading reference for simulator readability.
        rear = self._camera.world_to_screen(state.x, state.y)
        tip = self._camera.world_to_screen(
            state.x + (wheelbase + 1.5) * math.cos(state.heading),
            state.y + (wheelbase + 1.5) * math.sin(state.heading))
        pg.draw.line(self._screen, COLOUR_AMBER, rear, tip, 2)
        pg.draw.circle(self._screen, COLOUR_WHITE, rear, 2)

    def _draw_view_header(self) -> None:
        pg = self._pg
        pg.draw.rect(self._screen, (17, 21, 25), (0, 0, self.view_width, 54))
        self._text("TRUSTDRIVE", (22, 14), COLOUR_TEXT, self._font_title)
        self._text("PROVING GROUND  /  LANE TEST", (166, 20), COLOUR_MUTED,
                   self._font_tiny)
        label = "NORTH-UP CAMERA"
        label_surface = self._font_tiny.render(label, True, COLOUR_MUTED)
        self._screen.blit(label_surface,
                          (self.view_width - label_surface.get_width() - 20, 21))
        pg.draw.line(self._screen, (55, 55, 51), (0, 53), (self.view_width, 53), 1)

    def _draw_instrument(self, x: int, y: int, label: str, value: str,
                         unit: str, accent=COLOUR_TEXT) -> None:
        # Flat instrument rows deliberately avoid the generic rounded-card look.
        self._text(label.upper(), (x, y), COLOUR_MUTED, self._font_tiny)
        self._text(value, (x, y + 18), accent, self._font_value)
        if unit:
            unit_surface = self._font_tiny.render(unit, True, COLOUR_MUTED)
            self._screen.blit(unit_surface, (self.sidebar_x + self.sidebar_width - 22 - unit_surface.get_width(), y + 31))
        self._pg.draw.line(self._screen, (48, 49, 47),
                           (x, y + 57), (self.sidebar_x + self.sidebar_width - 22, y + 57), 1)

    def _draw_sidebar(self, steering_cmd_rad: Optional[float], paused: bool,
                      message: Optional[str]) -> None:
        pg, engine = self._pg, self._engine
        state = engine.state
        observation = engine.observe()
        x = self.sidebar_x
        pg.draw.rect(self._screen, BG_PANEL, (x, 0, self.sidebar_width, self.height))
        pg.draw.line(self._screen, (56, 54, 48), (x, 0), (x, self.height), 1)

        self._text("SESSION INSTRUMENTS", (x + 22, 24), COLOUR_TEXT, self._font_bold)
        self._text("MANUAL VEHICLE VALIDATION", (x + 22, 48), COLOUR_MUTED, self._font_tiny)

        if paused:
            status, status_colour = "PAUSED", COLOUR_AMBER
        elif engine.status is not None:
            status, status_colour = engine.status.value.upper(), COLOUR_RED
        else:
            status, status_colour = "LIVE", COLOUR_GREEN

        pg.draw.line(self._screen, COLOUR_AMBER_DIM, (x + 22, 78),
                     (x + self.sidebar_width - 22, 78), 2)
        pg.draw.circle(self._screen, status_colour, (x + 29, 101), 4)
        self._text(status, (x + 42, 93), status_colour, self._font_bold)
        self._text("SIMULATION STATUS", (x + 112, 96), COLOUR_MUTED, self._font_tiny)

        left = x + 22
        y = 132
        self._draw_instrument(left, y, "Road speed", f"{state.speed * 3.6:.1f}", "KM/H", COLOUR_AMBER)
        y += 72
        lat_colour = COLOUR_RED if abs(observation.lateral_error) > 0.3 else COLOUR_TEXT
        self._draw_instrument(left, y, "Lateral deviation", f"{observation.lateral_error:+.3f}", "M", lat_colour)
        y += 72
        self._draw_instrument(left, y, "Heading error", f"{observation.heading_error:+.3f}", "RAD")
        y += 72
        steering = engine.last_steering_rad if steering_cmd_rad is None else steering_cmd_rad
        self._draw_instrument(left, y, "Steering command", f"{steering:+.3f}", "RAD", COLOUR_BLUE)
        y += 72
        self._draw_instrument(left, y, "Vehicle heading", f"{math.degrees(state.heading):+.1f}", "DEG")

        info_y = y + 82
        self._text("RUN DATA", (left, info_y), COLOUR_AMBER, self._font_tiny)
        info_y += 25
        self._text(f"ELAPSED       {engine.time_s:8.2f} s", (left, info_y), COLOUR_TEXT, self._font_small)
        info_y += 23
        self._text(f"FRAME         {engine.step_count:8d}", (left, info_y), COLOUR_TEXT, self._font_small)
        info_y += 23
        self._text(f"STEER LIMIT   +/-{engine.config.max_steering_angle_rad:.2f} rad",
                   (left, info_y), COLOUR_MUTED, self._font_tiny)

        if message:
            msg_y = self.height - self.bottom_bar_height - 48
            pg.draw.line(self._screen, COLOUR_AMBER_DIM, (left, msg_y),
                         (self.sidebar_x + self.sidebar_width - 22, msg_y), 1)
            self._text(message[:34], (left, msg_y + 12), COLOUR_AMBER, self._font_tiny)
        button_rect = self._pg.Rect(
            left,
            self.height - 65,
            self.sidebar_width - 44,
            38
        )
        self._headlight_button_rect = button_rect

        button_colour = COLOUR_AMBER_DIM if self.headlights_enabled else BG_PANEL_ALT
        self._pg.draw.rect(self._screen, button_colour, button_rect, border_radius=4)
        self._pg.draw.rect(self._screen, COLOUR_AMBER, button_rect, 1)

        button_text = "HEADLIGHTS  :  ON" if self.headlights_enabled else "HEADLIGHTS  :  OFF"
        text_surface = self._font_small.render(button_text, True, COLOUR_TEXT)
        self._screen.blit(text_surface, text_surface.get_rect(center=button_rect.center))

    def _draw_bottom_bar(self) -> None:
        pg = self._pg
        y = self.height - self.bottom_bar_height
        pg.draw.rect(self._screen, (17, 20, 23), (0, y, self.view_width, self.bottom_bar_height))
        pg.draw.line(self._screen, (56, 54, 48), (0, y), (self.view_width, y), 1)

        # Four evenly spaced groups prevent the previous SAVE/ESC overlap.
        groups = [
            (18, "A / LEFT", "STEER"),
            (225, "D / RIGHT", "STEER"),
            (455, "SPACE", "PAUSE"),
            (625, "R", "RESET"),
            (755, "S", "SAVE CSV"),
            (self.view_width - 118, "ESC", "EXIT"),
        ]
        for gx, key, action in groups:
            self._text(key, (gx, y + 9), COLOUR_AMBER, self._font_tiny)
            key_width = self._font_tiny.size(key)[0]
            self._text(action, (gx + key_width + 7, y + 9), COLOUR_MUTED, self._font_tiny)

    def _draw_hud(self, steering_cmd_rad: Optional[float], paused: bool,
                  message: Optional[str]) -> None:
        self._draw_view_header()
        self._draw_sidebar(steering_cmd_rad, paused, message)
        self._draw_bottom_bar()

    def draw(self, steering_cmd_rad: Optional[float] = None,
             paused: bool = False, message: Optional[str] = None) -> None:
        """Draw one frame from the engine's current state."""
        state = self._engine.state
        s_vehicle, _, _ = self._engine.road.project(state.x, state.y)
        self._camera.follow(state.x, state.y)
        self._draw_environment()

        pg = self._pg
        old_clip = self._screen.get_clip()
        self._screen.set_clip((0, 54, self.view_width,
                               self.height - self.bottom_bar_height - 54))
        self._draw_road(s_vehicle)
        self._draw_headlights()
        self._draw_vehicle()
        self._screen.set_clip(old_clip)

        self._draw_hud(steering_cmd_rad, paused, message)
        pg.display.flip()
