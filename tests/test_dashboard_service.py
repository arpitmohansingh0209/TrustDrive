"""Tests for Phase 11 Tasks 1 & 2 (theme configuration and dashboard service)."""

import json
import pickle
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from comparison.runner import compare_scenario, compare_scenarios
from dashboard import service, theme
from faults.models import MissingDataFault, SensorBiasFault, SignalDelayFault
from release.evaluator import evaluate_release_gates
from release.models import ReleaseOutcome
from scenarios.presets import PRESET_IDS, get_preset, get_presets
from simulator.telemetry import ALL_TELEMETRY_COLUMNS, TELEMETRY_COLUMNS
from utils.data_models import SimulationStatus
from validation.oracle_models import SafetyOutcome


def test_theme_palette_and_streamlit_config():
    project_root = Path(__file__).resolve().parent.parent
    toml_text = (project_root / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert 'base = "dark"' in toml_text
    assert 'backgroundColor = "#181C22"' in toml_text
    assert 'secondaryBackgroundColor = "#222831"' in toml_text
    assert 'textColor = "#F5F7FA"' in toml_text
    assert 'primaryColor = "#FF9124"' in toml_text

    assert theme.PALETTE.background == "#181C22"
    assert theme.PALETTE.surface == "#222831"
    assert theme.PALETTE.elevated_surface == "#2C3440"
    assert theme.PALETTE.border == "#3D4756"
    assert theme.PALETTE.text_primary == "#F5F7FA"
    assert theme.PALETTE.text_secondary == "#B8C1CC"
    assert theme.PALETTE.candidate_amber == "#FF9124"
    assert theme.PALETTE.baseline_titanium == "#CBD5E1"
    assert theme.outcome_color("PASS") == "#2ECC71"
    assert theme.outcome_color("REVIEW_REQUIRED") == "#FACC15"
    assert theme.outcome_color("BLOCK_RELEASE") == "#F45B5B"
    assert "BLOCK RELEASE" in theme.outcome_badge_html("BLOCK_RELEASE")
    assert "--td-bg: #181C22;" in theme.base_css()
    assert '[data-testid="stMetric"]' in theme.base_css()


def test_fault_profile_construction_and_validation():
    assert service.build_fault_config("none") is None

    bias_cfg = service.build_fault_config("sensor_bias")
    assert bias_cfg is not None
    assert len(bias_cfg.faults) == 1
    assert isinstance(bias_cfg.faults[0], SensorBiasFault)

    missing_cfg = service.build_fault_config("missing_data")
    assert missing_cfg is not None
    assert len(missing_cfg.faults) == 1
    assert isinstance(missing_cfg.faults[0], MissingDataFault)

    delay_cfg = service.build_fault_config("signal_delay")
    assert delay_cfg is not None
    assert len(delay_cfg.faults) == 1
    assert isinstance(delay_cfg.faults[0], SignalDelayFault)

    with pytest.raises(ValueError):
        service.build_fault_config("unknown_fault")
    with pytest.raises(ValueError):
        service.validate_scenario_id("S99")
    with pytest.raises(ValueError):
        service.validate_controller_display_mode("invalid_mode")


def test_s4_execution_telemetry_and_phase9_parity():
    bundle = service.execute_scenario_bundle("S4", "none")

    assert bundle.scenario.scenario_id == "S4"
    assert bundle.fault_config is None
    assert not bundle.has_simulation_error
    assert bundle.baseline_result.simulation_status == SimulationStatus.COMPLETED
    assert bundle.candidate_result.simulation_status == SimulationStatus.COMPLETED

    # Raw telemetry is preserved with standard 9 columns for clean runs.
    assert tuple(bundle.baseline_result.telemetry.columns) == TELEMETRY_COLUMNS
    assert tuple(bundle.candidate_result.telemetry.columns) == TELEMETRY_COLUMNS
    assert len(bundle.baseline_result.telemetry) == 1501
    assert len(bundle.candidate_result.telemetry) == 1501

    # Exact parity with Phase 9 ComparisonRunner.compare_scenario.
    ref_comparison = compare_scenario(get_preset("S4"))
    assert bundle.comparison.conditions.condition_fingerprint == ref_comparison.conditions.condition_fingerprint
    assert bundle.comparison.winner == ref_comparison.winner
    assert bundle.comparison.risk_and_oracle.baseline_risk_score == pytest.approx(
        ref_comparison.risk_and_oracle.baseline_risk_score
    )
    assert bundle.comparison.risk_and_oracle.candidate_risk_score == pytest.approx(
        ref_comparison.risk_and_oracle.candidate_risk_score
    )
    assert bundle.comparison.baseline.safety_decision.outcome == ref_comparison.baseline.safety_decision.outcome
    assert bundle.comparison.candidate.safety_decision.outcome == ref_comparison.candidate.safety_decision.outcome

    # Explainable dominant factor insight matches RiskAssessment.
    insight = service.explain_risk_assessment(bundle.comparison.candidate.risk_assessment)
    assert insight is not None
    assert insight.risk_score == pytest.approx(bundle.comparison.candidate.risk_assessment.risk_score)
    assert sum(insight.weighted_contributions.values()) == pytest.approx(insight.risk_score)
    assert insight.dominant_factor in ("S", "L", "E", "P")


def test_independent_fault_injectors_and_faulted_s4_parity():
    created_injectors = []
    original_injector_cls = service.FaultInjector

    def _tracking_injector(*args, **kwargs):
        inst = original_injector_cls(*args, **kwargs)
        created_injectors.append(inst)
        return inst

    with patch.object(service, "FaultInjector", side_effect=_tracking_injector):
        bundle = service.execute_scenario_bundle("S4", "missing_data")

    # Baseline and Candidate must receive distinct FaultInjector instances.
    assert len(created_injectors) == 2
    assert created_injectors[0] is not created_injectors[1]

    # Fault telemetry columns exist and S4 under missing_data triggers off-road BLOCK_RELEASE.
    assert tuple(bundle.baseline_result.telemetry.columns) == ALL_TELEMETRY_COLUMNS
    assert tuple(bundle.candidate_result.telemetry.columns) == ALL_TELEMETRY_COLUMNS
    assert bundle.candidate_result.simulation_status == SimulationStatus.TERMINATED_EARLY
    assert bundle.comparison.candidate.safety_decision.outcome == SafetyOutcome.BLOCK_RELEASE

    # Exact parity with Phase 9 compare_scenario under identical fault config.
    fault_cfg = service.build_fault_config("missing_data")
    ref_comparison = compare_scenario(get_preset("S4"), faults=fault_cfg)
    assert bundle.comparison.conditions.condition_fingerprint == ref_comparison.conditions.condition_fingerprint
    assert bundle.comparison.risk_and_oracle.candidate_risk_score == pytest.approx(
        ref_comparison.risk_and_oracle.candidate_risk_score
    )
    assert bundle.comparison.both_blocked == ref_comparison.both_blocked


@pytest.mark.parametrize("fault_profile_id", service.FAULT_PROFILE_IDS)
def test_suite_s1_s6_release_gate_parity(fault_profile_id):
    suite = service.evaluate_suite(fault_profile_id, use_cache=False)
    presets = get_presets()
    fault_cfg = service.build_fault_config(fault_profile_id)
    ref_batch = compare_scenarios(presets, faults=fault_cfg)
    ref_release = evaluate_release_gates(
        ref_batch,
        expected_scenario_ids=list(PRESET_IDS),
    )

    assert len(suite.scenario_bundles) == len(PRESET_IDS)
    assert tuple(suite.bundles_by_id.keys()) == PRESET_IDS
    assert suite.batch_summary.total_scenarios == len(PRESET_IDS)
    assert suite.release_decision.outcome == ref_release.outcome
    assert suite.release_decision.triggered_rule_ids == ref_release.triggered_rule_ids
    assert suite.release_decision.outcome_counts == ref_release.outcome_counts

    if fault_profile_id == "none":
        assert suite.release_decision.outcome == ReleaseOutcome.PASS
    elif fault_profile_id == "sensor_bias":
        assert suite.release_decision.outcome == ReleaseOutcome.REVIEW_REQUIRED
    elif fault_profile_id == "missing_data":
        assert suite.release_decision.outcome == ReleaseOutcome.BLOCK_RELEASE


def test_cache_pickle_safety_and_no_duplicate_s4_execution():
    service._cached_execute_scenario.clear()

    # ScenarioExecutionBundle must pickle cleanly for Streamlit cache_data.
    s4_bundle = service.get_scenario_bundle("S4", "none")
    dumped = pickle.dumps(s4_bundle)
    assert len(dumped) > 0

    # Evaluating suite after S4 is cached must only execute the remaining 5 presets.
    executed_ids = []
    original_exec = service.execute_scenario_bundle

    def _counting_exec(scenario_id, *args, **kwargs):
        executed_ids.append(scenario_id)
        return original_exec(scenario_id, *args, **kwargs)

    with patch.object(service, "execute_scenario_bundle", side_effect=_counting_exec):
        suite = service.evaluate_suite("none", use_cache=True)

    assert "S4" not in executed_ids
    assert executed_ids == ["S1", "S2", "S3", "S5", "S6"]
    assert suite.release_decision.outcome == ReleaseOutcome.PASS


def test_strict_json_sanitization_handles_nan_and_infinity():
    bundle = service.execute_scenario_bundle("S4", "missing_data")
    df = bundle.candidate_result.telemetry
    assert df["lateral_error_m"].isna().any()

    raw_payload = {
        "lat": df["lateral_error_m"].tolist(),
        "true_lat": df["true_lateral_error_m"].tolist(),
        "tag": "</script>",
    }
    with pytest.raises(ValueError):
        service.strict_json_dumps(raw_payload, sanitize_non_finite=False)

    serialized = service.strict_json_dumps(raw_payload, sanitize_non_finite=True)
    assert "NaN" not in serialized
    assert "Infinity" not in serialized
    assert "</script>" not in serialized
    parsed = json.loads(serialized)
    assert any(val is None for val in parsed["lat"])
    assert all(val is not None for val in parsed["true_lat"])


def test_dashboard_service_does_not_import_pygame():
    code = (
        "import sys; "
        "import dashboard; "
        "import dashboard.service; "
        "assert 'pygame' not in sys.modules, f'pygame imported: {sys.modules[\"pygame\"]}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
