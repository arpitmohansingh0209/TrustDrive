"""Headless CLI runner for Phase 9 Baseline vs Candidate comparison.

Run from the TrustDrive folder:

    python -m comparison.run_comparison --preset S4
    python -m comparison.run_comparison --all-presets
    python -m comparison.run_comparison --scenario-file data/scenarios/presets.json --scenario-id S3
    python -m comparison.run_comparison --preset S4 --save-json --overwrite
"""

import argparse
from dataclasses import replace
from pathlib import Path
import sys
from typing import Optional, Sequence

from comparison.runner import (
    ComparisonRunner,
    save_comparison_json,
)
from scenarios.presets import PRESET_IDS, get_preset, get_presets
from utils.config import DEFAULT_CONFIG


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m comparison.run_comparison",
        description=(
            "Run a fair, headless Baseline vs Candidate LKA comparison under "
            "identical simulation, risk, and Safety Oracle settings."
        ),
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument(
        "--preset",
        choices=PRESET_IDS,
        default=None,
        help="Run comparison on one Phase 5 preset scenario (e.g. S4).",
    )
    source_group.add_argument(
        "--all-presets",
        action="store_true",
        help="Run comparison across all six Phase 5 presets (S1-S6).",
    )
    source_group.add_argument(
        "--scenario-file",
        type=str,
        default=None,
        help="Path to a Phase 5 scenario JSON file.",
    )
    parser.add_argument(
        "--scenario-id",
        type=str,
        default=None,
        help="Optional scenario_id filter when using --scenario-file.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_CONFIG.duration_s,
        help=f"Simulation duration in seconds (default: {DEFAULT_CONFIG.duration_s}).",
    )
    parser.add_argument(
        "--save-json",
        action="store_true",
        help="Save comparison result JSON under data/comparisons/.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Explicit JSON output path (implies --save-json).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing comparison JSON file.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        sim_config = replace(DEFAULT_CONFIG, duration_s=args.duration)
        runner = ComparisonRunner(sim_config=sim_config)
        if args.scenario_file is not None:
            result = runner.compare_scenario_file(
                Path(args.scenario_file), scenario_id=args.scenario_id
            )
        elif args.all_presets:
            result = runner.compare_scenarios(get_presets())
        else:
            preset_id = args.preset or "S4"
            result = runner.compare_scenario(get_preset(preset_id))
    except (TypeError, ValueError, FileNotFoundError) as exc:
        print(f"Comparison error: {exc}", file=sys.stderr)
        return 2

    if hasattr(result, "overall_summary"):
        print(result.overall_summary)
        for comp in result.comparisons:
            print(f"  - {comp.explanation}")
    else:
        print(result.explanation)

    if args.save_json or args.output is not None:
        try:
            saved_path = save_comparison_json(
                result,
                path=args.output,
                overwrite=args.overwrite,
            )
        except (OSError, ValueError, TypeError) as exc:
            print(f"Failed to save JSON: {exc}", file=sys.stderr)
            return 2
        print(f"saved_json={saved_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
