"""Dashboard service & integration layer connecting Phase 1-10 TrustDrive APIs.

This module acts as the single bridge between Streamlit UI components and the
underlying simulation, controller, fault, risk, Safety Oracle, comparison, and
release-gate packages. It never modifies Phase 1-10 logic or thresholds and
never imports Pygame.
"""

from dataclasses import asdict, dataclass
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import streamlit as st

from analysis.risk_config import DEFAULT_RISK_CONFIG, RiskEngineConfig
from analysis.risk_models import FactorBreakdown, RiskAssessment
from comparison.comparator import ControllerComparator, compute_condition_fingerprint
from comparison.config import ComparisonConfig, DEFAULT_COMPARISON_CONFIG
from comparison.models import (
    BatchComparisonSummary,
    ExecutionConditions,
    ScenarioComparison,
)
from controller.baseline_lka import BaselineLKAConfig, BaselineLKAController
from controller.candidate_lka import CandidateLKAConfig, CandidateLKAController
from faults.config import DEFAULT_FAULT_CONFIG
from faults.injector import FaultInjector
from faults.models import (
    FaultInjectionConfig,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
)
from release.config import DEFAULT_RELEASE_CONFIG, ReleaseGateConfig
from release.evaluator import evaluate_release_gates
from release.models import ReleaseDecision
from scenarios.generator import validate_scenario
from scenarios.presets import PRESET_IDS, PRESET_NAMES, get_preset
from simulator.engine import SimulationEngine
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus
from validation.oracle_config import DEFAULT_ORACLE_CONFIG, SafetyOracleConfig

DEFAULT_SCENARIO_ID: str = "S4"
SUPPORTED_SCENARIO_IDS: Tuple[str, ...] = PRESET_IDS

CONTROLLER_DISPLAY_MODES: Tuple[str, ...] = ("candidate", "baseline", "compare")
CONTROLLER_DISPLAY_LABELS: Dict[str, str] = {
    "candidate": "Candidate LKA",
    "baseline": "Baseline LKA",
    "compare": "Compare (Candidate vs Baseline)",
}

FAULT_PROFILE_IDS: Tuple[str, ...] = (
    "none",
    "sensor_bias",
    "missing_data",
    "signal_delay",
)
FAULT_PROFILE_LABELS: Dict[str, str] = {
    "none": "None (Clean)",
    "sensor_bias": "Sensor Bias",
    "missing_data": "Missing Data",
    "signal_delay": "Signal Delay",
}


@dataclass(frozen=True)
class DominantRiskInsight:
    """Explainable summary of a Phase 7 RiskAssessment and top contributor."""

    risk_score: float
    dominant_factor: str
    dominant_factor_name: str
    dominant_contribution: float
    weighted_contributions: Dict[str, float]
    factor_scores: Dict[str, float]
    rationale: str


@dataclass(frozen=True)
class ScenarioExecutionBundle:
    """Complete telemetry and Phase 7-9 evaluation for one scenario pair."""

    scenario: ScenarioConfig
    fault_profile_id: str
    fault_config: Optional[FaultInjectionConfig]
    baseline_result: SimulationResult
    candidate_result: SimulationResult
    comparison: ScenarioComparison
    baseline_error: Optional[str] = None
    candidate_error: Optional[str] = None

    @property
    def has_simulation_error(self) -> bool:
        """True if either controller run ended with SimulationStatus.ERROR."""
        return (
            self.baseline_result.simulation_status == SimulationStatus.ERROR
            or self.candidate_result.simulation_status == SimulationStatus.ERROR
        )

    def result_for_role(self, role: str) -> SimulationResult:
        """Return raw SimulationResult for 'baseline' or 'candidate'."""
        normalized = validate_controller_role(role)
        return self.baseline_result if normalized == "baseline" else self.candidate_result


@dataclass(frozen=True)
class SuiteEvaluationBundle:
    """Complete S1-S6 Phase 9 batch comparison and Phase 10 release verdict."""

    fault_profile_id: str
    scenario_bundles: Tuple[ScenarioExecutionBundle, ...]
    batch_summary: BatchComparisonSummary
    release_decision: ReleaseDecision

    @property
    def bundles_by_id(self) -> Dict[str, ScenarioExecutionBundle]:
        """Mapping from scenario_id (S1-S6) to its ScenarioExecutionBundle."""
        return {bundle.scenario.scenario_id: bundle for bundle in self.scenario_bundles}


def list_preset_options() -> List[Tuple[str, str]]:
    """Return ordered (scenario_id, display_label) pairs for S1-S6."""
    return [(sc_id, f"{sc_id} — {PRESET_NAMES[sc_id]}") for sc_id in SUPPORTED_SCENARIO_IDS]


def validate_scenario_id(scenario_id: str) -> str:
    """Validate that ``scenario_id`` is one of the supported presets S1-S6."""
    if not isinstance(scenario_id, str) or not scenario_id.strip():
        raise ValueError("scenario_id must be a non-empty string")
    cleaned = scenario_id.strip()
    if cleaned not in SUPPORTED_SCENARIO_IDS:
        raise ValueError(
            f"Unsupported scenario_id {scenario_id!r}; expected one of {SUPPORTED_SCENARIO_IDS}"
        )
    return cleaned


def validate_controller_display_mode(mode: str) -> str:
    """Validate UI controller display selection ('candidate', 'baseline', or 'compare')."""
    if not isinstance(mode, str) or not mode.strip():
        raise ValueError("controller display mode must be a non-empty string")
    cleaned = mode.strip().lower()
    if cleaned not in CONTROLLER_DISPLAY_MODES:
        raise ValueError(
            f"Unsupported controller display mode {mode!r}; expected one of {CONTROLLER_DISPLAY_MODES}"
        )
    return cleaned


def validate_controller_role(role: str) -> str:
    """Validate a single controller role ('baseline' or 'candidate')."""
    if not isinstance(role, str) or not role.strip():
        raise ValueError("role must be a non-empty string")
    cleaned = role.strip().lower()
    if cleaned not in ("baseline", "candidate"):
        raise ValueError(f"role must be 'baseline' or 'candidate', got {role!r}")
    return cleaned


def validate_fault_profile_id(profile_id: str) -> str:
    """Validate that ``profile_id`` is one of the supported fault profiles."""
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise ValueError("fault_profile_id must be a non-empty string")
    cleaned = profile_id.strip().lower()
    if cleaned not in FAULT_PROFILE_IDS:
        raise ValueError(
            f"Unsupported fault profile {profile_id!r}; expected one of {FAULT_PROFILE_IDS}"
        )
    return cleaned


def build_fault_config(profile_id: str) -> Optional[FaultInjectionConfig]:
    """Construct the Phase 6 FaultInjectionConfig for a supported fault profile.

    Returns ``None`` for ``'none'`` so clean simulations record standard
    9-column telemetry without fault columns.
    """
    cleaned = validate_fault_profile_id(profile_id)
    if cleaned == "none":
        return None
    if cleaned == "sensor_bias":
        return FaultInjectionConfig(
            name="sensor_bias",
            faults=(
                SensorBiasFault(lateral_bias_m=DEFAULT_FAULT_CONFIG.lateral_bias_m),
            ),
        )
    if cleaned == "missing_data":
        return FaultInjectionConfig(
            name="missing_data",
            faults=(MissingDataFault(),),
        )
    if cleaned == "signal_delay":
        return FaultInjectionConfig(
            name="signal_delay",
            faults=(SignalDelayFault(),),
        )
    raise ValueError(f"Unhandled fault profile: {cleaned!r}")


def finite_or_none(value: Any) -> Optional[float]:
    """Convert numeric scalars to finite float, or None for NaN/Infinity."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"Expected numeric value or None, got {type(value).__name__}")
    numeric = float(value)
    if not math.isfinite(numeric):
        return None
    return 0.0 if numeric == 0.0 else numeric


def sanitize_json_value(value: Any) -> Any:
    """Recursively sanitize structures so NaN/Infinity become None for strict JSON."""
    if isinstance(value, float):
        return None if not math.isfinite(value) else (0.0 if value == 0.0 else value)
    if isinstance(value, Mapping):
        return {str(k): sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json_value(item) for item in value]
    return value


def strict_json_dumps(payload: Any, *, sanitize_non_finite: bool = False) -> str:
    """Serialize payload with allow_nan=False for JavaScript safety.

    When ``sanitize_non_finite=True``, NaN and Infinity are converted to JSON
    ``null`` before serialization; otherwise non-finite numbers raise
    ``ValueError``. Escapes ``</`` to prevent inline ``<script>`` breaks.
    """
    prepared = sanitize_json_value(payload) if sanitize_non_finite else payload
    raw = json.dumps(prepared, allow_nan=False)
    return raw.replace("</", "<\\/")


def _clone_validated_scenario(scenario: ScenarioConfig) -> ScenarioConfig:
    validated = validate_scenario(scenario)
    return ScenarioConfig.from_dict(validated.to_dict())


def _build_execution_conditions(
    scenario: ScenarioConfig,
    *,
    sim_config: SimulationConfig,
    risk_config: RiskEngineConfig,
    oracle_config: SafetyOracleConfig,
    fault_cfg: Optional[FaultInjectionConfig],
) -> ExecutionConditions:
    fault_dict = fault_cfg.to_dict() if fault_cfg is not None else None
    payload: Dict[str, Any] = {
        "scenario": scenario.to_dict(),
        "sim_config": asdict(sim_config),
        "fault_config": fault_dict,
        "risk_config": asdict(risk_config),
        "oracle_config": asdict(oracle_config),
    }
    fingerprint = compute_condition_fingerprint(payload)
    return ExecutionConditions(
        scenario_id=scenario.scenario_id,
        road_type=scenario.road_type,
        speed_mps=float(scenario.speed),
        lane_width_m=float(scenario.lane_width),
        curvature_1pm=float(scenario.curvature),
        initial_lateral_position_m=float(scenario.initial_lateral_position),
        initial_heading_rad=float(scenario.initial_heading),
        time_step_s=sim_config.time_step_s,
        duration_s=sim_config.duration_s,
        num_steps=sim_config.num_steps,
        wheelbase_m=sim_config.wheelbase_m,
        max_steering_angle_rad=sim_config.max_steering_angle_rad,
        offroad_margin_m=sim_config.offroad_margin_m,
        random_seed=sim_config.random_seed,
        faults_configured=fault_cfg is not None,
        faults_enabled_for_scenario=(
            fault_cfg.is_enabled_for_scenario(scenario.scenario_id)
            if fault_cfg is not None
            else False
        ),
        fault_profile_name=fault_cfg.name if fault_cfg is not None else None,
        fault_specs=(
            tuple(fault.to_dict() for fault in fault_cfg.faults)
            if fault_cfg is not None
            else ()
        ),
        condition_fingerprint=fingerprint,
    )


def execute_scenario_bundle(
    scenario_id: str,
    fault_profile_id: str = "none",
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
) -> ScenarioExecutionBundle:
    """Execute Baseline and Candidate once and compare them fairly (non-cached)."""
    sc_id = validate_scenario_id(scenario_id)
    fp_id = validate_fault_profile_id(fault_profile_id)
    if not isinstance(sim_config, SimulationConfig):
        raise TypeError(f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}")
    if not isinstance(risk_config, RiskEngineConfig):
        raise TypeError(f"risk_config must be a RiskEngineConfig, got {type(risk_config).__name__}")
    if not isinstance(oracle_config, SafetyOracleConfig):
        raise TypeError(
            f"oracle_config must be a SafetyOracleConfig, got {type(oracle_config).__name__}"
        )
    if not isinstance(comparison_config, ComparisonConfig):
        raise TypeError(
            f"comparison_config must be a ComparisonConfig, got {type(comparison_config).__name__}"
        )

    scenario = get_preset(sc_id)
    base_scenario = _clone_validated_scenario(scenario)
    cand_scenario = _clone_validated_scenario(scenario)
    fault_cfg = build_fault_config(fp_id)

    baseline_ctrl = BaselineLKAController(
        config=BaselineLKAConfig(max_steering_angle_rad=sim_config.max_steering_angle_rad)
    )
    candidate_ctrl = CandidateLKAController(
        config=CandidateLKAConfig(
            wheelbase_m=sim_config.wheelbase_m,
            max_steering_angle_rad=sim_config.max_steering_angle_rad,
        )
    )

    # Independent FaultInjector instances ensure stateful buffers and RNGs never leak across runs.
    baseline_injector = (
        FaultInjector(
            fault_cfg,
            time_step_s=sim_config.time_step_s,
            scenario_id=base_scenario.scenario_id,
        )
        if fault_cfg is not None
        else None
    )
    candidate_injector = (
        FaultInjector(
            fault_cfg,
            time_step_s=sim_config.time_step_s,
            scenario_id=cand_scenario.scenario_id,
        )
        if fault_cfg is not None
        else None
    )

    baseline_engine = SimulationEngine(base_scenario, sim_config, faults=baseline_injector)
    baseline_result = baseline_engine.run(baseline_ctrl)

    candidate_engine = SimulationEngine(cand_scenario, sim_config, faults=candidate_injector)
    candidate_result = candidate_engine.run(candidate_ctrl)

    conditions = _build_execution_conditions(
        base_scenario,
        sim_config=sim_config,
        risk_config=risk_config,
        oracle_config=oracle_config,
        fault_cfg=fault_cfg,
    )
    comparator = ControllerComparator(
        config=comparison_config,
        sim_config=sim_config,
        risk_config=risk_config,
        oracle_config=oracle_config,
    )
    comparison = comparator.compare_runs(
        baseline_result,
        candidate_result,
        base_scenario,
        conditions=conditions,
        baseline_controller_config=asdict(baseline_ctrl.config),
        candidate_controller_config=asdict(candidate_ctrl.config),
        baseline_failure_reason=baseline_engine.last_error,
        candidate_failure_reason=candidate_engine.last_error,
    )

    return ScenarioExecutionBundle(
        scenario=base_scenario,
        fault_profile_id=fp_id,
        fault_config=fault_cfg,
        baseline_result=baseline_result,
        candidate_result=candidate_result,
        comparison=comparison,
        baseline_error=baseline_engine.last_error,
        candidate_error=candidate_engine.last_error,
    )


@st.cache_data(show_spinner=False)
def _cached_execute_scenario(
    scenario_id: str,
    fault_profile_id: str,
    sim_config_dict: Dict[str, Any],
    risk_config_dict: Dict[str, Any],
    oracle_config_dict: Dict[str, Any],
    comparison_config_dict: Dict[str, Any],
) -> ScenarioExecutionBundle:
    """Cached wrapper keyed on every simulation/risk/oracle/comparison parameter."""
    return execute_scenario_bundle(
        scenario_id,
        fault_profile_id,
        sim_config=SimulationConfig(**sim_config_dict),
        risk_config=RiskEngineConfig(**risk_config_dict),
        oracle_config=SafetyOracleConfig(**oracle_config_dict),
        comparison_config=ComparisonConfig(**comparison_config_dict),
    )


def get_scenario_bundle(
    scenario_id: str = DEFAULT_SCENARIO_ID,
    fault_profile_id: str = "none",
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
) -> ScenarioExecutionBundle:
    """Return cached ScenarioExecutionBundle for S1-S6 and a fault profile."""
    sc_id = validate_scenario_id(scenario_id)
    fp_id = validate_fault_profile_id(fault_profile_id)
    return _cached_execute_scenario(
        sc_id,
        fp_id,
        asdict(sim_config),
        asdict(risk_config),
        asdict(oracle_config),
        asdict(comparison_config),
    )


def evaluate_suite(
    fault_profile_id: str = "none",
    *,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
    release_config: ReleaseGateConfig = DEFAULT_RELEASE_CONFIG,
    use_cache: bool = True,
) -> SuiteEvaluationBundle:
    """Evaluate S1-S6, build BatchComparisonSummary, and run Phase 10 release gates.

    Reuses cached ScenarioExecutionBundle objects when ``use_cache=True`` so
    already-run presets are not simulated twice. ReleaseDecision contains a
    non-pickleable ``MappingProxyType``, so this suite wrapper is not passed
    through ``@st.cache_data``.
    """
    fp_id = validate_fault_profile_id(fault_profile_id)
    if not isinstance(release_config, ReleaseGateConfig):
        raise TypeError(
            f"release_config must be a ReleaseGateConfig, got {type(release_config).__name__}"
        )

    runner = get_scenario_bundle if use_cache else execute_scenario_bundle
    bundles = tuple(
        runner(
            sc_id,
            fp_id,
            sim_config=sim_config,
            risk_config=risk_config,
            oracle_config=oracle_config,
            comparison_config=comparison_config,
        )
        for sc_id in SUPPORTED_SCENARIO_IDS
    )
    batch_summary = ControllerComparator.summarize_batch(
        [bundle.comparison for bundle in bundles]
    )
    release_decision = evaluate_release_gates(
        batch_summary,
        config=release_config,
        oracle_config=oracle_config,
        expected_scenario_ids=list(SUPPORTED_SCENARIO_IDS),
    )
    return SuiteEvaluationBundle(
        fault_profile_id=fp_id,
        scenario_bundles=bundles,
        batch_summary=batch_summary,
        release_decision=release_decision,
    )


def explain_risk_assessment(
    assessment: Optional[RiskAssessment],
) -> Optional[DominantRiskInsight]:
    """Extract R, S/L/E/P weighted contributions, and the dominant contributing factor."""
    if assessment is None:
        return None
    if not isinstance(assessment, RiskAssessment):
        raise TypeError(
            f"assessment must be a RiskAssessment or None, got {type(assessment).__name__}"
        )

    factor_map: Dict[str, FactorBreakdown] = {
        "S": assessment.severity,
        "L": assessment.likelihood,
        "E": assessment.exposure,
        "P": assessment.propagation,
    }
    contributions = assessment.weighted_contributions
    dominant_key = max(("S", "L", "E", "P"), key=lambda k: contributions[k])
    dominant_breakdown = factor_map[dominant_key]
    return DominantRiskInsight(
        risk_score=assessment.risk_score,
        dominant_factor=dominant_key,
        dominant_factor_name=dominant_breakdown.name,
        dominant_contribution=dominant_breakdown.weighted_contribution,
        weighted_contributions=dict(contributions),
        factor_scores=dict(assessment.factor_scores),
        rationale=dominant_breakdown.rationale,
    )
