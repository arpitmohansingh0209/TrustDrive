"""Tests for simulator.road: geometry, sign conventions, projection."""

import math

import numpy as np
import pytest

from simulator.road import Road, wrap_angle

R = 100.0
K = 1.0 / R      # +0.01 1/m = left turn


def test_wrap_angle():
    assert abs(wrap_angle(3 * math.pi / 2) + math.pi / 2) < 1e-12
    assert abs(wrap_angle(-3 * math.pi / 2) - math.pi / 2) < 1e-12
    assert abs(wrap_angle(0.3) - 0.3) < 1e-12
    assert abs(wrap_angle(2 * math.pi)) < 1e-12
    out = wrap_angle(np.array([0.0, 4.0]))
    assert out.shape == (2,) and abs(out[1] - (4.0 - 2 * math.pi)) < 1e-12


def test_road_validation():
    with pytest.raises(ValueError):
        Road(lane_width_m=0.0)
    with pytest.raises(ValueError):
        Road(lane_width_m=-3.5)
    with pytest.raises(ValueError):
        Road(lane_width_m=3.5, curvature_1pm=float("nan"))
    with pytest.raises(TypeError):
        Road(lane_width_m="wide")


def test_straight_road_properties():
    road = Road(3.5)
    assert road.is_straight and road.radius_m == math.inf
    x, y = road.centreline_xy(np.array([0.0, 10.0, 25.0]))
    assert list(x) == [0.0, 10.0, 25.0] and list(y) == [0.0, 0.0, 0.0]
    assert float(road.heading_at(12.0)) == 0.0


def test_curved_road_centreline_is_a_circle_starting_at_origin():
    road = Road(3.5, K)
    assert abs(road.radius_m - R) < 1e-9
    x0, y0 = road.centreline_xy(0.0)
    assert float(x0) == 0.0 and float(y0) == 0.0
    s = np.linspace(0, 300, 50)
    x, y = road.centreline_xy(s)
    distance_to_centre = np.hypot(x - 0.0, y - R)          # centre is at (0, +R) for left turn
    assert np.allclose(distance_to_centre, R)
    # Left turn: the road bends towards +y and the tangent heading increases.
    assert y[5] > 0 and float(road.heading_at(10.0)) > 0


def test_right_turn_road_bends_to_negative_y():
    road = Road(3.5, -K)
    x, y = road.centreline_xy(50.0)
    assert float(y) < 0 and float(road.heading_at(50.0)) < 0


def test_straight_boundaries_are_half_a_lane_width_either_side():
    road = Road(3.5)
    _, y_left = road.boundary_xy(np.array([0.0, 20.0]), "left")
    _, y_right = road.boundary_xy(np.array([0.0, 20.0]), "right")
    assert np.allclose(y_left, 1.75) and np.allclose(y_right, -1.75)
    with pytest.raises(ValueError):
        road.boundary_xy(0.0, "middle")


def test_curved_boundaries_have_correct_radii():
    road = Road(4.0, K)
    s = np.linspace(0, 200, 30)
    xl, yl = road.boundary_xy(s, "left")
    xr, yr = road.boundary_xy(s, "right")
    # Left turn: the left boundary is the INNER edge (closer to the centre at (0, R)).
    assert np.allclose(np.hypot(xl, yl - R), R - 2.0)
    assert np.allclose(np.hypot(xr, yr - R), R + 2.0)


def test_straight_lane_errors_and_signs():
    road = Road(3.5)
    assert road.lane_errors(10.0, 0.5, 0.0) == (0.5, 0.0)            # left of centre -> +
    lateral, heading_error = road.lane_errors(10.0, -0.7, -0.1)      # right of centre, pointing right
    assert lateral == -0.7 and abs(heading_error + 0.1) < 1e-12
    assert abs(road.lane_errors(0.0, 0.0, 0.2)[1] - 0.2) < 1e-12     # pointing left -> +


def test_heading_error_wraps():
    road = Road(3.5)
    _, heading_error = road.lane_errors(0.0, 0.0, 3.0 + 0.5)
    assert abs(heading_error - (3.5 - 2 * math.pi)) < 1e-12


def test_curved_lane_errors_signs_left_turn():
    road = Road(3.5, K)
    assert abs(road.lane_errors(0.0, 2.0, 0.0)[0] - 2.0) < 1e-9      # inside of the bend = left = +
    assert abs(road.lane_errors(0.0, -2.0, 0.0)[0] + 2.0) < 1e-9     # outside of the bend = right = -
    # A point exactly on the centreline has zero errors when its heading follows the road.
    theta = 0.7
    x, y = R * math.sin(theta), R * (1 - math.cos(theta))
    lateral, heading_error = road.lane_errors(x, y, theta)
    assert abs(lateral) < 1e-9 and abs(heading_error) < 1e-9
    # Driving straight (heading 0) at that spot means pointing RIGHT of the road direction.
    assert road.lane_errors(x, y, 0.0)[1] < 0


def test_curved_lane_errors_signs_right_turn():
    road = Road(3.5, -K)
    assert abs(road.lane_errors(0.0, 2.0, 0.0)[0] - 2.0) < 1e-9      # outside of the bend = left = +
    assert abs(road.lane_errors(0.0, -2.0, 0.0)[0] + 2.0) < 1e-9
    theta = -0.4
    x, y = -R * math.sin(theta), -R * (1 - math.cos(theta))          # right-turn circle, centre (0, -R)
    lateral, heading_error = road.lane_errors(x, y, theta)
    assert abs(lateral) < 1e-9 and abs(heading_error) < 1e-9


def test_project_returns_arc_length():
    road = Road(3.5, K)
    theta = 0.5
    s, lateral, heading = road.project(R * math.sin(theta), R * (1 - math.cos(theta)))
    assert abs(s - R * theta) < 1e-9 and abs(lateral) < 1e-9 and abs(heading - theta) < 1e-9
    assert Road(3.5).project(12.0, 1.0) == (12.0, 1.0, 0.0)


@pytest.mark.parametrize("args", [(float("nan"), 0.0, 0.0), (0.0, float("inf"), 0.0),
                                  (0.0, 0.0, float("nan"))])
def test_non_finite_pose_rejected(args):
    for road in (Road(3.5), Road(3.5, K)):
        with pytest.raises(ValueError):
            road.lane_errors(*args)


def test_centre_of_curvature_is_rejected():
    with pytest.raises(ValueError):
        Road(3.5, K).project(0.0, R)
