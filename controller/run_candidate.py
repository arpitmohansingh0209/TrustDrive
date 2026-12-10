"""Headless CLI runner for the Phase 4 candidate LKA controller.

Run from the TrustDrive folder:

    python -m controller.run_candidate
    python -m controller.run_candidate --curvature 0.01 --lateral -0.8 --heading 0.05
    python -m controller.run_candidate --save-csv
"""

import argparse
from dataclasses import replace
import sys
from typing import Optional, Sequence

from controller.candidate_lka import CandidateLKAConfig, CandidateLKAController
from simulator.engine import run_simulation
from simulator.telemetry import save_result_csv
from utils.config import DEFAULT_CONFIG
from utils.data_models import ScenarioConfig, SimulationStatus


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for running a headless candidate LKA simulation."""
    parser = argparse.ArgumentParser(
        prog="python -m controller.run_candidate",
        description=(
            "Run a headless TrustDrive simulation using CandidateLKAController "
            "(curvature feedforward + lateral/heading feedback)."
        ),
    )
    parser.add_argument(
        "--curvature",
        type=float,
        default=0.0,
        help="Road curvature in 1/m (positive = left turn, default: 0.0).",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=DEFAULT_CONFIG.default_speed_mps,
        help=f"Vehicle speed in m/s (default: {DEFAULT_CONFIG.default_speed_mps}).",
    )
    parser.add_argument(
        "--lane-width",
        type=float,
        default=DEFAULT_CONFIG.lane_width_m,
        help=f"Lane width in m (default: {DEFAULT_CONFIG.lane_width_m}).",
    )
    parser.add_argument(
        "--lateral",
        type=float,
        default=0.5,
        help="Initial lateral offset in m (positive = left of centre, default: 0.5).",
    )
    parser.add_argument(
        "--heading",
        type=float,
        default=0.0,
        help="Initial heading error in rad (positive = left of road, default: 0.0).",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_CONFIG.duration_s,
        help=f"Simulation duration in s (default: {DEFAULT_CONFIG.duration_s}).",
    )
    parser.add_argument(
        "--k-lat",
        type=float,
        default=CandidateLKAConfig.k_lat,
        help=f"Lateral error gain in rad/m (default: {CandidateLKAConfig.k_lat}).",
    )
    parser.add_argument(
        "--k-heading",
        type=float,
        default=CandidateLKAConfig.k_heading,
        help=f"Heading error gain in rad/rad (default: {CandidateLKAConfig.k_heading}).",
    )
    parser.add_argument(
        "--wheelbase",
        type=float,
        default=CandidateLKAConfig.wheelbase_m,
        help=f"Vehicle wheelbase L in m for feedforward (default: {CandidateLKAConfig.wheelbase_m}).",
    )
    parser.add_argument(
        "--save-csv",
        action="store_true",
        help="Save telemetry CSV under data/results/.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run one closed-loop simulation with CandidateLKAController without Pygame."""
    args = build_parser().parse_args(argv)

    try:
        scenario = ScenarioConfig(
            scenario_id="candidate_demo",
            road_type="curved" if args.curvature != 0.0 else "straight",
            speed=args.speed,
            lane_width=args.lane_width,
            curvature=args.curvature,
            initial_lateral_position=args.lateral,
            initial_heading=args.heading,
        )
        sim_config = replace(
            DEFAULT_CONFIG,
            duration_s=args.duration,
            wheelbase_m=args.wheelbase,
        )
        controller = CandidateLKAController(
            k_lat=args.k_lat,
            k_heading=args.k_heading,
            wheelbase_m=sim_config.wheelbase_m,
            max_steering_angle_rad=sim_config.max_steering_angle_rad,
        )
    except (TypeError, ValueError) as exc:
        print(f"Invalid settings: {exc}", file=sys.stderr)
        return 2

    result = run_simulation(scenario, controller, sim_config)
    df = result.telemetry
    final_lat = float(df["lateral_error_m"].iloc[-1])
    final_head = float(df["heading_error_rad"].iloc[-1])
    max_lat = float(df["lateral_error_m"].abs().max())
    max_steer = float(df["steering_angle_rad"].abs().max())

    print(
        f"scenario={result.scenario_id} ({scenario.road_type}, k={scenario.curvature:g}) "
        f"controller={result.controller_name} status={result.simulation_status.value} "
        f"steps={len(df) - 1} final_lat={final_lat:+.4f}m final_head={final_head:+.4f}rad "
        f"max_abs_lat={max_lat:.4f}m max_abs_steer={max_steer:.4f}rad"
    )

    if args.save_csv:
        csv_path = save_result_csv(result)
        print(f"saved_csv={csv_path}")

    return 0 if result.simulation_status is SimulationStatus.COMPLETED else 1


if __name__ == "__main__":
    sys.exit(main())
