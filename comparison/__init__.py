"""Baseline vs Candidate controller comparison package for TrustDrive (Phase 9)."""

import importlib
from typing import Dict, Tuple

_EXPORTS: Dict[str, Tuple[str, str]] = {
    # config
    "COMPARISON_SCHEMA_VERSION": ("comparison.config", "COMPARISON_SCHEMA_VERSION"),
    "ComparisonConfig": ("comparison.config", "ComparisonConfig"),
    "DEFAULT_COMPARISON_CONFIG": ("comparison.config", "DEFAULT_COMPARISON_CONFIG"),
    "default_comparison_path": ("comparison.config", "default_comparison_path"),
    "default_comparisons_dir": ("comparison.config", "default_comparisons_dir"),
    # models
    "BatchComparisonSummary": ("comparison.models", "BatchComparisonSummary"),
    "ComparisonValidationError": ("comparison.models", "ComparisonValidationError"),
    "ComparisonWinner": ("comparison.models", "ComparisonWinner"),
    "ControllerRunEvaluation": ("comparison.models", "ControllerRunEvaluation"),
    "ExecutionConditions": ("comparison.models", "ExecutionConditions"),
    "MetricDelta": ("comparison.models", "MetricDelta"),
    "RiskAndOracleComparison": ("comparison.models", "RiskAndOracleComparison"),
    "RunMetrics": ("comparison.models", "RunMetrics"),
    "ScenarioComparison": ("comparison.models", "ScenarioComparison"),
    "TradeOffItem": ("comparison.models", "TradeOffItem"),
    "UnfairComparisonError": ("comparison.models", "UnfairComparisonError"),
    # metrics
    "COMPARED_METRIC_SPECS": ("comparison.metrics", "COMPARED_METRIC_SPECS"),
    "compute_metric_deltas": ("comparison.metrics", "compute_metric_deltas"),
    "extract_run_metrics": ("comparison.metrics", "extract_run_metrics"),
    # comparator
    "ControllerComparator": ("comparison.comparator", "ControllerComparator"),
    "compare_runs": ("comparison.comparator", "compare_runs"),
    "compute_condition_fingerprint": ("comparison.comparator", "compute_condition_fingerprint"),
    # runner (loaded lazily so pure comparison imports stay isolated)
    "ComparisonRunner": ("comparison.runner", "ComparisonRunner"),
    "compare_scenario": ("comparison.runner", "compare_scenario"),
    "compare_scenarios": ("comparison.runner", "compare_scenarios"),
    "save_comparison_json": ("comparison.runner", "save_comparison_json"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
