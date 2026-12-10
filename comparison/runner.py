"""Paired scenario execution runner and JSON persistence for Phase 9.

Loads validated Phase 5 scenarios, guarantees identical simulation conditions,
controller limits, and fault injection configurations for Baseline and
Candidate LKA runs, evaluates both via Phase 7 Risk Engine and Phase 8 Safety
Oracle, and returns structured, serializable comparison results.
"""

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple, Union

from analysis.risk_config import DEFAULT_RISK_CONFIG, RiskEngineConfig
from comparison.comparator import ControllerComparator, compute_condition_fingerprint
from comparison.config import (
    ComparisonConfig,
    DEFAULT_COMPARISON_CONFIG,
    default_comparison_path,
)
from comparison.models import (
    BatchComparisonSummary,
    ComparisonValidationError,
    ExecutionConditions,
    ScenarioComparison,
    UnfairComparisonError,
)
from controller.base import Controller
from controller.baseline_lka import BaselineLKAConfig, BaselineLKAController
from controller.candidate_lka import CandidateLKAConfig, CandidateLKAController
from faults.injector import FaultInjector
from faults.models import FaultInjectionConfig, FaultInput, normalize_fault_config
from scenarios.generator import validate_scenario
from scenarios.serialization import load_scenario_bundle
from simulator.engine import SimulationEngine
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig
from validation.oracle_config import DEFAULT_ORACLE_CONFIG, SafetyOracleConfig

_LIMIT_TOL: float = 1e-9

ControllerFactory = Callable[[SimulationConfig], Controller]


def _clone_scenario(scenario: ScenarioConfig) -> ScenarioConfig:
    """Validate and return an independent copy of ``scenario``."""
    validated = validate_scenario(scenario)
    return ScenarioConfig.from_dict(validated.to_dict())


def _normalize_faults_for_runner(
    faults: Optional[Union[FaultInput, FaultInjector]],
    sim_config: SimulationConfig,
    scenario_id: str,
) -> Optional[FaultInjectionConfig]:
    if faults is None:
        return None
    if isinstance(faults, FaultInjector):
        if abs(faults.time_step_s - sim_config.time_step_s) > 1e-12:
            raise UnfairComparisonError(
                f"FaultInjector time_step_s ({faults.time_step_s}) does not match "
                f"SimulationConfig.time_step_s ({sim_config.time_step_s})"
            )
        if faults.scenario_id is not None and faults.scenario_id != scenario_id:
            raise UnfairComparisonError(
                f"FaultInjector is bound to scenario_id={faults.scenario_id!r}, "
                f"cannot run on {scenario_id!r}"
            )
        return faults.config
    return normalize_fault_config(faults)


def _extract_controller_config(controller: Controller) -> Optional[Dict[str, Any]]:
    cfg = getattr(controller, "config", None)
    if cfg is not None:
        try:
            return dict(asdict(cfg))
        except TypeError:
            pass
    return {"name": controller.name}


def _validate_custom_controller_alignment(
    *,
    role: str,
    controller: Controller,
    sim_config: SimulationConfig,
    strict: bool,
) -> None:
    if not isinstance(controller, Controller):
        raise TypeError(
            f"{role} controller must implement controller.base.Controller, "
            f"got {type(controller).__name__}"
        )
    if not strict:
        return

    cfg = getattr(controller, "config", None)
    max_steer = getattr(cfg, "max_steering_angle_rad", None) if cfg is not None else getattr(
        controller, "max_steering_angle_rad", None
    )
    if max_steer is not None and abs(float(max_steer) - sim_config.max_steering_angle_rad) > _LIMIT_TOL:
        raise UnfairComparisonError(
            f"{role} controller max_steering_angle_rad ({max_steer}) does not match "
            f"SimulationConfig.max_steering_angle_rad ({sim_config.max_steering_angle_rad})."
        )

    wheelbase = getattr(cfg, "wheelbase_m", None) if cfg is not None else getattr(
        controller, "wheelbase_m", None
    )
    if wheelbase is not None and abs(float(wheelbase) - sim_config.wheelbase_m) > _LIMIT_TOL:
        raise UnfairComparisonError(
            f"{role} controller wheelbase_m ({wheelbase}) does not match "
            f"SimulationConfig.wheelbase_m ({sim_config.wheelbase_m})."
        )


def _default_baseline_factory(sim_config: SimulationConfig) -> BaselineLKAController:
    return BaselineLKAController(
        config=BaselineLKAConfig(max_steering_angle_rad=sim_config.max_steering_angle_rad)
    )


def _default_candidate_factory(sim_config: SimulationConfig) -> CandidateLKAController:
    return CandidateLKAController(
        config=CandidateLKAConfig(
            wheelbase_m=sim_config.wheelbase_m,
            max_steering_angle_rad=sim_config.max_steering_angle_rad,
        )
    )


class ComparisonRunner:
    """Executes fair, deterministic Baseline vs Candidate comparisons on scenarios."""

    def __init__(
        self,
        *,
        sim_config: SimulationConfig = DEFAULT_CONFIG,
        risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
        oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
        comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
        baseline_factory: Optional[ControllerFactory] = None,
        candidate_factory: Optional[ControllerFactory] = None,
    ) -> None:
        if not isinstance(sim_config, SimulationConfig):
            raise TypeError(
                f"sim_config must be a SimulationConfig, got {type(sim_config).__name__}"
            )
        if not isinstance(risk_config, RiskEngineConfig):
            raise TypeError(
                f"risk_config must be a RiskEngineConfig, got {type(risk_config).__name__}"
            )
        if not isinstance(oracle_config, SafetyOracleConfig):
            raise TypeError(
                f"oracle_config must be a SafetyOracleConfig, got {type(oracle_config).__name__}"
            )
        if not isinstance(comparison_config, ComparisonConfig):
            raise TypeError(
                f"comparison_config must be a ComparisonConfig, got {type(comparison_config).__name__}"
            )
        if baseline_factory is not None and not callable(baseline_factory):
            raise TypeError("baseline_factory must be callable or None")
        if candidate_factory is not None and not callable(candidate_factory):
            raise TypeError("candidate_factory must be callable or None")

        self._sim_config = sim_config
        self._risk_config = risk_config
        self._oracle_config = oracle_config
        self._comparison_config = comparison_config
        self._baseline_factory = baseline_factory or _default_baseline_factory
        self._candidate_factory = candidate_factory or _default_candidate_factory
        self._comparator = ControllerComparator(
            config=comparison_config,
            sim_config=sim_config,
            risk_config=risk_config,
            oracle_config=oracle_config,
        )

    @property
    def sim_config(self) -> SimulationConfig:
        return self._sim_config

    @property
    def comparator(self) -> ControllerComparator:
        return self._comparator

    def compare_scenario(
        self,
        scenario: ScenarioConfig,
        *,
        faults: Optional[Union[FaultInput, FaultInjector]] = None,
        baseline_controller: Optional[Controller] = None,
        candidate_controller: Optional[Controller] = None,
    ) -> ScenarioComparison:
        """Run Baseline and Candidate under identical conditions on one scenario."""
        base_scenario = _clone_scenario(scenario)
        cand_scenario = _clone_scenario(scenario)
        fault_cfg = _normalize_faults_for_runner(
            faults, self._sim_config, base_scenario.scenario_id
        )

        b_ctrl = (
            baseline_controller
            if baseline_controller is not None
            else self._baseline_factory(self._sim_config)
        )
        c_ctrl = (
            candidate_controller
            if candidate_controller is not None
            else self._candidate_factory(self._sim_config)
        )
        strict = self._comparison_config.require_identical_conditions
        _validate_custom_controller_alignment(
            role="baseline", controller=b_ctrl, sim_config=self._sim_config, strict=strict
        )
        _validate_custom_controller_alignment(
            role="candidate", controller=c_ctrl, sim_config=self._sim_config, strict=strict
        )

        # Verify custom controllers agree with each other on steering limits too.
        if strict:
            b_cfg = _extract_controller_config(b_ctrl) or {}
            c_cfg = _extract_controller_config(c_ctrl) or {}
            if (
                "max_steering_angle_rad" in b_cfg
                and "max_steering_angle_rad" in c_cfg
                and abs(
                    float(b_cfg["max_steering_angle_rad"])
                    - float(c_cfg["max_steering_angle_rad"])
                )
                > _LIMIT_TOL
            ):
                raise UnfairComparisonError(
                    "Baseline and Candidate controllers have different max_steering_angle_rad."
                )

        b_injector = (
            FaultInjector(
                fault_cfg,
                time_step_s=self._sim_config.time_step_s,
                scenario_id=base_scenario.scenario_id,
            )
            if fault_cfg is not None
            else None
        )
        c_injector = (
            FaultInjector(
                fault_cfg,
                time_step_s=self._sim_config.time_step_s,
                scenario_id=cand_scenario.scenario_id,
            )
            if fault_cfg is not None
            else None
        )

        b_engine = SimulationEngine(base_scenario, self._sim_config, faults=b_injector)
        b_result = b_engine.run(b_ctrl)

        c_engine = SimulationEngine(cand_scenario, self._sim_config, faults=c_injector)
        c_result = c_engine.run(c_ctrl)

        conditions = self._build_conditions(base_scenario, fault_cfg)
        return self._comparator.compare_runs(
            b_result,
            c_result,
            base_scenario,
            conditions=conditions,
            baseline_controller_config=_extract_controller_config(b_ctrl),
            candidate_controller_config=_extract_controller_config(c_ctrl),
            baseline_failure_reason=b_engine.last_error,
            candidate_failure_reason=c_engine.last_error,
        )

    def compare_scenarios(
        self,
        scenarios: Iterable[ScenarioConfig],
        *,
        faults: Optional[Union[FaultInput, FaultInjector]] = None,
    ) -> BatchComparisonSummary:
        """Compare Baseline and Candidate sequentially across validated scenarios."""
        if isinstance(scenarios, (str, bytes, Mapping)):
            raise TypeError("scenarios must be an iterable of ScenarioConfig")

        validated_list: List[ScenarioConfig] = []
        seen_ids = set()
        for item in scenarios:
            sc = _clone_scenario(item)
            if sc.scenario_id in seen_ids:
                raise ComparisonValidationError(
                    f"Duplicate scenario_id in comparison batch: {sc.scenario_id!r}"
                )
            seen_ids.add(sc.scenario_id)
            validated_list.append(sc)

        if not validated_list:
            raise ComparisonValidationError("scenarios must contain at least one scenario")

        comparisons = [
            self.compare_scenario(sc, faults=faults) for sc in validated_list
        ]
        return self._comparator.summarize_batch(comparisons)

    def compare_scenario_file(
        self,
        path: Union[str, Path],
        *,
        scenario_id: Optional[str] = None,
        faults: Optional[Union[FaultInput, FaultInjector]] = None,
    ) -> Union[ScenarioComparison, BatchComparisonSummary]:
        """Load a Phase 5 scenario JSON file and compare one or all scenarios."""
        bundle = load_scenario_bundle(path)
        if not bundle.scenarios:
            raise ComparisonValidationError(f"Scenario bundle {path} contains no scenarios")
        if scenario_id is not None:
            for sc in bundle.scenarios:
                if sc.scenario_id == scenario_id:
                    return self.compare_scenario(sc, faults=faults)
            raise ComparisonValidationError(
                f"scenario_id {scenario_id!r} not found in {path}"
            )
        return self.compare_scenarios(bundle.scenarios, faults=faults)

    def _build_conditions(
        self,
        scenario: ScenarioConfig,
        fault_cfg: Optional[FaultInjectionConfig],
    ) -> ExecutionConditions:
        fault_dict = fault_cfg.to_dict() if fault_cfg is not None else None
        payload: Dict[str, Any] = {
            "scenario": scenario.to_dict(),
            "sim_config": asdict(self._sim_config),
            "fault_config": fault_dict,
            "risk_config": asdict(self._risk_config),
            "oracle_config": asdict(self._oracle_config),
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
            time_step_s=self._sim_config.time_step_s,
            duration_s=self._sim_config.duration_s,
            num_steps=self._sim_config.num_steps,
            wheelbase_m=self._sim_config.wheelbase_m,
            max_steering_angle_rad=self._sim_config.max_steering_angle_rad,
            offroad_margin_m=self._sim_config.offroad_margin_m,
            random_seed=self._sim_config.random_seed,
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


def compare_scenario(
    scenario: ScenarioConfig,
    *,
    faults: Optional[Union[FaultInput, FaultInjector]] = None,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
    baseline_controller: Optional[Controller] = None,
    candidate_controller: Optional[Controller] = None,
) -> ScenarioComparison:
    """Convenience function to compare Baseline and Candidate on one scenario."""
    return ComparisonRunner(
        sim_config=sim_config,
        risk_config=risk_config,
        oracle_config=oracle_config,
        comparison_config=comparison_config,
    ).compare_scenario(
        scenario,
        faults=faults,
        baseline_controller=baseline_controller,
        candidate_controller=candidate_controller,
    )


def compare_scenarios(
    scenarios: Iterable[ScenarioConfig],
    *,
    faults: Optional[Union[FaultInput, FaultInjector]] = None,
    sim_config: SimulationConfig = DEFAULT_CONFIG,
    risk_config: RiskEngineConfig = DEFAULT_RISK_CONFIG,
    oracle_config: SafetyOracleConfig = DEFAULT_ORACLE_CONFIG,
    comparison_config: ComparisonConfig = DEFAULT_COMPARISON_CONFIG,
) -> BatchComparisonSummary:
    """Convenience function to compare Baseline and Candidate across scenarios."""
    return ComparisonRunner(
        sim_config=sim_config,
        risk_config=risk_config,
        oracle_config=oracle_config,
        comparison_config=comparison_config,
    ).compare_scenarios(scenarios, faults=faults)


def save_comparison_json(
    comparison: Union[ScenarioComparison, BatchComparisonSummary],
    path: Optional[Union[str, Path]] = None,
    *,
    comparisons_dir: Optional[Union[str, Path]] = None,
    overwrite: bool = False,
) -> Path:
    """Persist a ``ScenarioComparison`` or ``BatchComparisonSummary`` under ``data/comparisons/``."""
    if not isinstance(overwrite, bool):
        raise TypeError(f"overwrite must be a bool, got {type(overwrite).__name__}")
    if isinstance(comparison, ScenarioComparison):
        default_name = f"comparison_{comparison.scenario_id}"
    elif isinstance(comparison, BatchComparisonSummary):
        default_name = "comparison_batch"
    else:
        raise TypeError(
            "comparison must be a ScenarioComparison or BatchComparisonSummary, "
            f"got {type(comparison).__name__}"
        )

    if path is not None:
        if not isinstance(path, (str, Path)):
            raise TypeError(f"path must be a str or Path, got {type(path).__name__}")
        target = Path(path)
    else:
        target = default_comparison_path(default_name, comparisons_dir=comparisons_dir)

    if target.exists() and not overwrite:
        raise FileExistsError(
            f"Comparison file already exists: {target}. Pass overwrite=True to replace it."
        )

    payload = comparison.to_dict()
    serialized = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialized, encoding="utf-8")
    return target
