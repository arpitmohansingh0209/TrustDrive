"""Comprehensive unit and integration tests for Phase 7 Risk Engine."""

import dataclasses
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from analysis import (
    DEFAULT_RISK_CONFIG,
    MASTER_FORMULA_STR,
    RISK_SCORE_SCALE,
    WEIGHT_EXPOSURE,
    WEIGHT_LIKELIHOOD,
    WEIGHT_PROPAGATION,
    WEIGHT_SEVERITY,
    FactorBreakdown,
    FactorName,
    InsufficientDataError,
    RiskAssessment,
    RiskEngine,
    RiskEngineConfig,
    RiskValidationError,
    TelemetrySummary,
    evaluate_risk,
)
from analysis.risk_engine import _time_weighted_interval_mean, _time_weighted_mean
from controller import BaselineLKAController, CandidateLKAController
from faults import (
    FaultInjectionConfig,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
)
from scenarios import generate_random_scenarios, get_preset
from simulator import (
    ALL_TELEMETRY_COLUMNS,
    TELEMETRY_COLUMNS,
    run_simulation,
    save_result_csv,
)
from utils.config import DEFAULT_CONFIG, SimulationConfig
from utils.data_models import ScenarioConfig, SimulationResult, SimulationStatus

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHORT = SimulationConfig(duration_s=5.0)


def _make_telemetry_df(
    n_rows: int = 11,
    *,
    dt: float = 0.02,
    speed: float = 20.0,
    lat: float = 0.0,
    head: float = 0.0,
    steering: float = 0.0,
    sensor_valid: bool = True,
    include_fault_cols: bool = False,
    fault_active: bool = False,
    true_lat: float = 0.0,
    true_head: float = 0.0,
    true_curv: float = 0.0,
) -> pd.DataFrame:
    rows = []
    for k in range(n_rows):
        row = {
            "time_s": k * dt,
            "x_m": k * dt * speed,
            "y_m": lat,
            "heading_rad": head,
            "speed_mps": speed,
            "lateral_error_m": lat,
            "heading_error_rad": head,
            "sensor_valid": sensor_valid,
            "steering_angle_rad": steering,
        }
        if include_fault_cols:
            row.update(
                {
                    "fault_active": fault_active,
                    "active_faults": "f1" if fault_active else "",
                    "fault_activated": "",
                    "fault_deactivated": "",
                    "true_lateral_error_m": true_lat,
                    "true_heading_error_rad": true_head,
                    "true_curvature_1pm": true_curv,
                }
            )
        rows.append(row)
    cols = list(ALL_TELEMETRY_COLUMNS if include_fault_cols else TELEMETRY_COLUMNS)
    return pd.DataFrame(rows, columns=cols)


# ---- 1. Master formula & configuration tests --------------------------------


def test_master_formula_weights_and_exact_calculation():
    assert WEIGHT_SEVERITY == 0.40
    assert WEIGHT_LIKELIHOOD == 0.25
    assert WEIGHT_EXPOSURE == 0.15
    assert WEIGHT_PROPAGATION == 0.20
    assert math.isclose(
        WEIGHT_SEVERITY + WEIGHT_LIKELIHOOD + WEIGHT_EXPOSURE + WEIGHT_PROPAGATION,
        1.0,
        rel_tol=0.0,
        abs_tol=1e-12,
    )
    assert RISK_SCORE_SCALE == 100.0

    scenario = get_preset("S3")
    result = run_simulation(scenario, CandidateLKAController(), config=SHORT)
    assessment = evaluate_risk(result, scenario, sim_config=SHORT)

    expected = 100.0 * (
        0.40 * assessment.s
        + 0.25 * assessment.l
        + 0.15 * assessment.e
        + 0.20 * assessment.p
    )
    assert math.isclose(assessment.risk_score, expected, abs_tol=1e-12)
    assert math.isclose(
        sum(assessment.weighted_contributions.values()),
        assessment.risk_score,
        abs_tol=1e-12,
    )
    assert assessment.formula == MASTER_FORMULA_STR
    for val in assessment.factor_scores.values():
        assert 0.0 <= val <= 1.0
    assert 0.0 <= assessment.risk_score <= 100.0


def test_risk_config_validation_and_immutability():
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_RISK_CONFIG.severity_heading_ref_rad = 1.0

    with pytest.raises(ValueError):
        RiskEngineConfig(min_samples=1)
    with pytest.raises(TypeError):
        RiskEngineConfig(min_samples=True)
    with pytest.raises(ValueError):
        RiskEngineConfig(severity_lateral_weight=0.8, severity_heading_weight=0.3)
    with pytest.raises(ValueError):
        RiskEngineConfig(
            likelihood_warning_weight=0.5,
            likelihood_departure_weight=0.3,
            likelihood_rms_weight=0.2,
            likelihood_control_pressure_weight=0.1,
        )
    with pytest.raises(ValueError):
        RiskEngineConfig(
            exposure_speed_weight=0.5,
            exposure_curvature_weight=0.5,
            exposure_narrowness_weight=0.1,
        )
    with pytest.raises(ValueError):
        RiskEngineConfig(
            propagation_fault_presence_weight=0.5,
            propagation_amplification_weight=0.3,
            propagation_sensor_discrepancy_weight=0.2,
            propagation_control_instability_weight=0.1,
        )
    with pytest.raises(ValueError):
        RiskEngineConfig(exposure_lane_width_min_m=3.8, exposure_lane_width_max_m=3.7)
    with pytest.raises(ValueError):
        RiskEngineConfig(severity_heading_ref_rad=0.0)


def test_custom_risk_config_changes_scores_deterministically():
    scenario = get_preset("S4")
    result = run_simulation(scenario, BaselineLKAController(), config=SHORT)

    strict_cfg = RiskEngineConfig(
        likelihood_warning_lane_ratio=0.05,
        severity_heading_ref_rad=0.10,
    )
    default_eval = evaluate_risk(result, scenario, sim_config=SHORT)
    strict_eval = evaluate_risk(result, scenario, risk_config=strict_cfg, sim_config=SHORT)

    assert strict_eval.s >= default_eval.s
    assert strict_eval.l >= default_eval.l
    assert strict_eval.risk_score >= default_eval.risk_score


# ---- 2. Serialization & explainability --------------------------------------


def test_assessment_json_serialization_and_determinism():
    scenario = get_preset("S3")
    fault_cfg = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.35, start_time_s=1.0, duration_s=2.0),)
    )
    result = run_simulation(
        scenario, CandidateLKAController(), config=SHORT, faults=fault_cfg
    )

    a1 = evaluate_risk(result, scenario, sim_config=SHORT)
    a2 = evaluate_risk(result, scenario, sim_config=SHORT)
    assert a1 == a2
    assert a1.to_dict() == a2.to_dict()

    payload = json.loads(json.dumps(a1.to_dict()))
    assert payload["scenario_id"] == "S3"
    assert payload["controller_name"] == "candidate_lka"
    assert set(payload["factors"]) == {"S", "L", "E", "P"}
    assert "prototype" in " ".join(payload["assumptions"]).lower()
    assert "S3" in payload["explanation"]


def test_evaluate_without_scenario_config_records_explicit_assumptions():
    scenario = get_preset("S1")
    result = run_simulation(scenario, CandidateLKAController(), config=SHORT)

    with_scenario = evaluate_risk(result, scenario, sim_config=SHORT)
    without_scenario = evaluate_risk(result, None, sim_config=SHORT)

    assert without_scenario.summary.used_scenario_config is False
    assert with_scenario.summary.used_scenario_config is True
    assert math.isclose(without_scenario.risk_score, with_scenario.risk_score, abs_tol=1e-12)
    assert any("ScenarioConfig not supplied" in note for note in without_scenario.assumptions)


# ---- 3. Invalid, missing, and insufficient input handling -------------------


def test_rejects_wrong_types_and_mismatched_scenario():
    scenario = get_preset("S1")
    result = run_simulation(scenario, CandidateLKAController(), config=SHORT)

    with pytest.raises(TypeError):
        evaluate_risk("not_a_result")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        evaluate_risk(result, scenario="S1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        RiskEngine(risk_config="bad")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        RiskEngine(sim_config="bad")  # type: ignore[arg-type]

    other_scenario = get_preset("S2")
    with pytest.raises(RiskValidationError, match="does not match"):
        evaluate_risk(result, other_scenario, sim_config=SHORT)


def test_rejects_error_status_empty_and_short_telemetry():
    df_ok = _make_telemetry_df(5)
    err_result = SimulationResult(
        "S1", "candidate_lka", df_ok, SimulationStatus.ERROR
    )
    with pytest.raises(InsufficientDataError, match="ERROR"):
        evaluate_risk(err_result)

    empty_result = SimulationResult(
        "S1", "candidate_lka", pd.DataFrame(columns=list(TELEMETRY_COLUMNS))
    )
    with pytest.raises(InsufficientDataError, match="at least 2"):
        evaluate_risk(empty_result)

    one_row_result = SimulationResult("S1", "candidate_lka", _make_telemetry_df(1))
    with pytest.raises(InsufficientDataError, match="at least 2"):
        evaluate_risk(one_row_result)


def test_rejects_missing_and_corrupted_telemetry_columns():
    df_missing = _make_telemetry_df(5).drop(columns=["steering_angle_rad"])
    with pytest.raises(InsufficientDataError, match="missing required column"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_missing))

    df_partial_fault = _make_telemetry_df(5, include_fault_cols=True).drop(
        columns=["true_lateral_error_m"]
    )
    with pytest.raises(InsufficientDataError, match="Partial fault telemetry"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_partial_fault))

    df_bad_time = _make_telemetry_df(5)
    df_bad_time.loc[2, "time_s"] = df_bad_time.loc[1, "time_s"]
    with pytest.raises(RiskValidationError, match="strictly increasing"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_bad_time))

    df_neg_time = _make_telemetry_df(5)
    df_neg_time.loc[0, "time_s"] = -0.02
    with pytest.raises(RiskValidationError, match=">= 0"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_neg_time))

    df_neg_speed = _make_telemetry_df(5)
    df_neg_speed.loc[1, "speed_mps"] = -5.0
    with pytest.raises(RiskValidationError, match="speed_mps"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_neg_speed))

    df_nan_lat = _make_telemetry_df(5)
    df_nan_lat.loc[2, "lateral_error_m"] = math.nan
    with pytest.raises(InsufficientDataError, match="NaN"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_nan_lat))

    df_inf_steer = _make_telemetry_df(5)
    df_inf_steer.loc[2, "steering_angle_rad"] = math.inf
    with pytest.raises(RiskValidationError, match="infinite"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_inf_steer))

    df_nan_while_valid = _make_telemetry_df(5, include_fault_cols=True)
    df_nan_while_valid.loc[2, "lateral_error_m"] = math.nan
    df_nan_while_valid.loc[2, "sensor_valid"] = True
    with pytest.raises(RiskValidationError, match="sensor_valid"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_nan_while_valid))

    df_bad_bool = _make_telemetry_df(5)
    df_bad_bool["sensor_valid"] = ["True", "False", "maybe", "True", "True"]
    with pytest.raises(RiskValidationError, match="invalid boolean"):
        evaluate_risk(SimulationResult("S1", "candidate_lka", df_bad_bool))

    scenario_curved = get_preset("S3")
    df_wrong_curv = _make_telemetry_df(5, include_fault_cols=True, true_curv=0.0)
    with pytest.raises(RiskValidationError, match="true_curvature_1pm"):
        evaluate_risk(
            SimulationResult("S3", "candidate_lka", df_wrong_curv), scenario_curved
        )

def test_rejects_invalid_sensor_without_ground_truth_telemetry():
    df = _make_telemetry_df(5, sensor_valid=True)

    # One sensor reading is invalid, but ground-truth columns are unavailable.
    df.loc[2, "sensor_valid"] = False

    result = SimulationResult(
        "S1",
        "candidate_lka",
        df,
    )

    with pytest.raises(
        InsufficientDataError,
        match="ground-truth fault telemetry is unavailable",
    ):
        evaluate_risk(result)


# ---- 4. Physical monotonicity & Phase 2-6 integration -----------------------


def test_ideal_centered_run_has_zero_s_l_p_and_low_exposure():
    s1 = get_preset("S1")
    result = run_simulation(s1, CandidateLKAController(), config=SHORT)
    assessment = evaluate_risk(result, s1, sim_config=SHORT)

    assert assessment.s == 0.0
    assert assessment.l == 0.0
    assert assessment.p == 0.0
    assert 0.0 < assessment.e < 0.25
    assert assessment.risk_score == pytest.approx(100.0 * 0.15 * assessment.e)


def test_exposure_orders_operating_difficulty():
    s1 = get_preset("S1")  # 8.33 m/s, straight, 3.5 m
    s2 = get_preset("S2")  # 27.78 m/s, straight, 3.5 m
    s4 = get_preset("S4")  # 22.22 m/s, 0.010 1/m, 3.5 m
    s5 = get_preset("S5")  # 13.89 m/s, straight, 3.0 m

    e_s1 = evaluate_risk(run_simulation(s1, CandidateLKAController(), config=SHORT), s1, sim_config=SHORT).e
    e_s2 = evaluate_risk(run_simulation(s2, CandidateLKAController(), config=SHORT), s2, sim_config=SHORT).e
    e_s4 = evaluate_risk(run_simulation(s4, CandidateLKAController(), config=SHORT), s4, sim_config=SHORT).e
    e_s5 = evaluate_risk(run_simulation(s5, CandidateLKAController(), config=SHORT), s5, sim_config=SHORT).e

    assert e_s1 < e_s5 < e_s2 < e_s4


def test_fault_injection_bias_delay_and_nan_missing_data_scoring():
    s3 = get_preset("S3")
    clean_res = run_simulation(s3, CandidateLKAController(), config=SHORT)
    clean_risk = evaluate_risk(clean_res, s3, sim_config=SHORT)

    bias_fault = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.45, start_time_s=1.0, duration_s=3.0),)
    )
    bias_res = run_simulation(s3, CandidateLKAController(), config=SHORT, faults=bias_fault)
    bias_risk = evaluate_risk(bias_res, s3, sim_config=SHORT)
    assert bias_risk.p > clean_risk.p
    assert bias_risk.risk_score > clean_risk.risk_score

    delay_fault = FaultInjectionConfig(
        faults=(SignalDelayFault(delay_s=0.20, start_time_s=1.0, duration_s=3.0),)
    )
    delay_res = run_simulation(s3, CandidateLKAController(), config=SHORT, faults=delay_fault)
    delay_risk = evaluate_risk(delay_res, s3, sim_config=SHORT)
    assert delay_risk.p > clean_risk.p
    assert delay_risk.risk_score > clean_risk.risk_score

    nan_missing_fault = FaultInjectionConfig(
        faults=(
            MissingDataFault(
                fill_mode="nan", start_time_s=1.0, duration_s=2.5
            ),
        )
    )
    missing_res = run_simulation(
        s3, CandidateLKAController(), config=SHORT, faults=nan_missing_fault
    )
    assert missing_res.telemetry["lateral_error_m"].isna().any()
    missing_risk = evaluate_risk(missing_res, s3, sim_config=SHORT)
    assert missing_risk.summary.fault_columns_present is True
    assert missing_risk.summary.sensor_invalid_fraction > 0.0
    assert missing_risk.p > clean_risk.p
    assert missing_risk.risk_score > clean_risk.risk_score


def test_terminated_early_offroad_run_scores_high_severity_and_likelihood():
    s4 = get_preset("S4")
    severe_dropout = FaultInjectionConfig(
        faults=(MissingDataFault(fill_mode="nan", start_time_s=0.2, duration_s=None),)
    )
    result = run_simulation(
        s4, CandidateLKAController(), config=SHORT, faults=severe_dropout
    )
    assert result.simulation_status == SimulationStatus.TERMINATED_EARLY

    assessment = evaluate_risk(result, s4, sim_config=SHORT)
    assert assessment.s >= DEFAULT_RISK_CONFIG.severity_offroad_floor
    assert assessment.l >= DEFAULT_RISK_CONFIG.likelihood_offroad_floor
    assert assessment.risk_score >= 60.0


def test_csv_round_trip_and_batch_evaluation(tmp_path):
    scenarios = generate_random_scenarios(count=3, seed=42)
    faults = FaultInjectionConfig(
        faults=(SensorBiasFault(lateral_bias_m=0.35, start_time_s=1.0, duration_s=2.0),)
    )
    pairs = [
        (run_simulation(sc, BaselineLKAController(), config=SHORT, faults=faults), sc)
        for sc in scenarios
    ]
    engine = RiskEngine(sim_config=SHORT)
    batch = engine.evaluate_batch(pairs)
    assert len(batch) == 3

    with pytest.raises(TypeError):
        engine.evaluate_batch("invalid")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        engine.evaluate_batch([(pairs[0][0],)])  # type: ignore[list-item]

    csv_path = save_result_csv(pairs[0][0], results_dir=tmp_path)
    reloaded_df = pd.read_csv(csv_path)
    reloaded_res = SimulationResult(
        scenario_id=pairs[0][0].scenario_id,
        controller_name=pairs[0][0].controller_name,
        telemetry=reloaded_df,
        simulation_status=pairs[0][0].simulation_status,
    )
    reloaded_risk = engine.evaluate(reloaded_res, pairs[0][1])
    assert math.isclose(reloaded_risk.risk_score, batch[0].risk_score, abs_tol=1e-9)

    sliced_df = pairs[0][0].telemetry.iloc[5:].copy()
    sliced_res = SimulationResult(
        scenario_id=pairs[0][0].scenario_id,
        controller_name=pairs[0][0].controller_name,
        telemetry=sliced_df,
        simulation_status=pairs[0][0].simulation_status,
    )
    sliced_risk = engine.evaluate(sliced_res, pairs[0][1])
    assert 0.0 <= sliced_risk.risk_score <= 100.0


def test_curve_tracking_and_fill_modes_reflected_in_risk_scores():
    s4 = get_preset("S4")
    base_res = run_simulation(s4, BaselineLKAController(), config=SHORT)
    cand_res = run_simulation(s4, CandidateLKAController(), config=SHORT)

    base_risk = evaluate_risk(base_res, s4, sim_config=SHORT)
    cand_risk = evaluate_risk(cand_res, s4, sim_config=SHORT)
    assert base_risk.e == pytest.approx(cand_risk.e)
    assert base_risk.s > cand_risk.s
    assert base_risk.l > cand_risk.l
    assert base_risk.risk_score > cand_risk.risk_score

    s3 = get_preset("S3")
    for fill_mode in ("zero", "hold_last"):
        fault = FaultInjectionConfig(
            faults=(MissingDataFault(fill_mode=fill_mode, start_time_s=1.0, duration_s=1.5),)
        )
        res = run_simulation(s3, CandidateLKAController(), config=SHORT, faults=fault)
        risk = evaluate_risk(res, s3, sim_config=SHORT)
        assert risk.summary.sensor_invalid_fraction > 0.0
        assert risk.p > 0.0


def test_analysis_package_independence_from_ui_and_controllers():
    from analysis import REQUIRED_TELEMETRY_COLUMNS

    assert REQUIRED_TELEMETRY_COLUMNS == TELEMETRY_COLUMNS
    code = (
        "import sys; "
        "import analysis; "
        "forbidden = {'pygame', 'streamlit', 'simulator', 'controller', 'faults', 'scenarios', 'validation'}; "
        "loaded = forbidden.intersection(sys.modules); "
        "assert not loaded, f'Forbidden imports loaded: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


# ---- 5. Phase 7 final correction & validation tests -------------------------


def test_time_weighted_helpers_validation_errors():
    # Valid constant and non-uniform calls
    assert _time_weighted_interval_mean([2.0, 4.0], [1.0, 3.0]) == pytest.approx(3.5)
    assert _time_weighted_mean([2.0, 4.0, 100.0], [1.0, 3.0]) == pytest.approx(3.5)

    # Non-1D inputs
    with pytest.raises(ValueError, match="1-dimensional"):
        _time_weighted_interval_mean([[1.0, 2.0]], [[0.1, 0.1]])
    with pytest.raises(ValueError, match="1-dimensional"):
        _time_weighted_interval_mean([1.0, 2.0], [[0.1, 0.1]])
    with pytest.raises(ValueError, match="1-dimensional"):
        _time_weighted_mean(np.array(1.0), np.array([0.1]))
    with pytest.raises(ValueError, match="1-dimensional"):
        _time_weighted_mean([1.0, 2.0], [[0.1]])

    # Empty arrays
    with pytest.raises(ValueError, match="non-empty"):
        _time_weighted_interval_mean([], [])
    with pytest.raises(ValueError, match="non-empty"):
        _time_weighted_mean([1.0], [])

    # Mismatched dimensions
    with pytest.raises(ValueError, match="shape"):
        _time_weighted_interval_mean([1.0, 2.0], [0.1])
    with pytest.raises(ValueError, match="samples length"):
        _time_weighted_mean([1.0, 2.0], [0.1, 0.1])

    # Non-finite values (including final terminal sample in _time_weighted_mean)
    with pytest.raises(ValueError, match="finite"):
        _time_weighted_interval_mean([1.0, math.nan], [0.1, 0.1])
    with pytest.raises(ValueError, match="finite"):
        _time_weighted_interval_mean([1.0, math.inf], [0.1, 0.1])
    with pytest.raises(ValueError, match="finite"):
        _time_weighted_interval_mean([1.0, 2.0], [0.1, math.nan])
    with pytest.raises(ValueError, match="finite"):
        _time_weighted_mean([1.0, 2.0, math.nan], [0.1, 0.1])
    with pytest.raises(ValueError, match="finite"):
        _time_weighted_mean([1.0, 2.0, 3.0], [0.1, math.inf])

    # Zero or negative intervals
    with pytest.raises(ValueError, match="strictly positive"):
        _time_weighted_interval_mean([1.0, 2.0, 3.0], [0.1, 0.0, 0.1])
    with pytest.raises(ValueError, match="strictly positive"):
        _time_weighted_interval_mean([1.0, 2.0, 3.0], [0.5, -0.1, 0.2])
    with pytest.raises(ValueError, match="strictly positive"):
        _time_weighted_mean([1.0, 2.0, 3.0], [0.5, 0.0])


def test_non_uniform_timestep_zoh_metrics_and_peak_inclusion():
    # t = [0.0, 0.1, 0.9, 1.0] -> dt = [0.1, 0.8, 0.1], total = 1.0 s.
    # Final sample (k=3) has zero duration for ZOH averages but defines peaks.
    df = pd.DataFrame(
        {
            "time_s": [0.0, 0.1, 0.9, 1.0],
            "x_m": [0.0, 1.0, 17.0, 20.0],
            "y_m": [0.0, 0.0, 0.0, 0.0],
            "heading_rad": [0.0, 0.0, 0.0, 0.0],
            "speed_mps": [10.0, 20.0, 30.0, 50.0],
            "lateral_error_m": [0.0, 1.0, 0.2, 2.0],
            "heading_error_rad": [0.0, 0.2, 0.02, 0.3],
            "sensor_valid": [True, False, True, False],
            "steering_angle_rad": [0.0, 0.1, 0.5, 0.5],
            "fault_active": [False, True, False, True],
            "active_faults": ["", "f1", "", "f1"],
            "fault_activated": ["", "f1", "", "f1"],
            "fault_deactivated": ["", "", "f1", ""],
            "true_lateral_error_m": [0.0, 1.8, 0.2, 2.1],
            "true_heading_error_rad": [0.0, 0.15, 0.02, 0.35],
            "true_curvature_1pm": [0.0, 0.0, 0.0, 0.0],
        }
    )
    scenario = ScenarioConfig("S_ZOH", "straight", speed=20.0, lane_width=3.5, curvature=0.0)
    sim_cfg = SimulationConfig(duration_s=1.0, max_steering_angle_rad=0.5)
    res = SimulationResult("S_ZOH", "candidate_lka", df, SimulationStatus.COMPLETED)
    assessment = evaluate_risk(res, scenario, sim_config=sim_cfg)

    # ZOH mean speed: (10*0.1 + 20*0.8 + 30*0.1) / 1.0 = 20.0 (50.0 at k=3 excluded)
    assert assessment.summary.mean_speed_mps == pytest.approx(20.0)
    assert assessment.summary.distance_m == pytest.approx(20.0)

    # Peaks include k=3
    assert assessment.summary.max_abs_lateral_error_m == pytest.approx(2.1)
    assert assessment.summary.max_abs_heading_error_rad == pytest.approx(0.35)

    # Warning (> 0.5 * 1.75 = 0.875) & departure (> 1.75): only k=1 (dt=0.8) exceeds
    assert assessment.likelihood.raw_metrics["warning_fraction"] == pytest.approx(0.8)
    assert assessment.likelihood.raw_metrics["departure_fraction"] == pytest.approx(0.8)

    # RMS lateral error: sqrt((0^2*0.1 + 1.8^2*0.8 + 0.2^2*0.1) / 1.0)
    expected_rms_lat = math.sqrt((1.8**2) * 0.8 + (0.2**2) * 0.1)
    assert assessment.summary.rms_lateral_error_m == pytest.approx(expected_rms_lat)

    # Heading warning (> 0.10 rad): only k=1 (dt=0.8); steering sat (>= 0.475): only k=2 (dt=0.1)
    assert assessment.likelihood.raw_metrics["heading_warning_fraction"] == pytest.approx(0.8)
    assert assessment.likelihood.raw_metrics["steering_saturation_fraction"] == pytest.approx(0.1)

    # Fault active and sensor invalid: only k=1 (dt=0.8)
    assert assessment.summary.fault_active_fraction == pytest.approx(0.8)
    assert assessment.summary.sensor_invalid_fraction == pytest.approx(0.8)

    # Discrepancy: k=0 -> 0, k=1 -> invalid (1.0), k=2 -> obs==true (0.0) => 0.8
    assert assessment.propagation.raw_metrics["mean_lateral_discrepancy"] == pytest.approx(0.8)
    assert assessment.propagation.raw_metrics["mean_heading_discrepancy"] == pytest.approx(0.8)
    assert assessment.propagation.raw_metrics["mean_sensor_discrepancy"] == pytest.approx(0.8)

    # Steering rates on intervals: |0.1-0|/0.1 = 1.0, |0.5-0.1|/0.8 = 0.5, |0.5-0.5|/0.1 = 0.0
    expected_rms_steer_rate = math.sqrt((1.0**2) * 0.1 + (0.5**2) * 0.8 + (0.0**2) * 0.1)
    assert assessment.summary.rms_steering_rate_rps == pytest.approx(expected_rms_steer_rate)


def test_heading_only_sensor_bias_increases_propagation_and_risk():
    with pytest.raises(ValueError):
        RiskEngineConfig(
            propagation_lateral_discrepancy_weight=0.7,
            propagation_heading_discrepancy_weight=0.4,
        )
    with pytest.raises(ValueError):
        RiskEngineConfig(propagation_heading_discrepancy_ref_rad=0.0)

    # 1. Exact deterministic heading-only discrepancy check (zero lateral bias)
    df_clean = _make_telemetry_df(6, include_fault_cols=True, fault_active=False)
    df_head_bias = _make_telemetry_df(
        6,
        include_fault_cols=True,
        fault_active=True,
        head=0.075,
        true_head=0.0,
        lat=0.0,
        true_lat=0.0,
    )
    sc = ScenarioConfig("S_HEAD", "straight", speed=20.0, lane_width=3.5, curvature=0.0)
    clean_eval = evaluate_risk(SimulationResult("S_HEAD", "candidate_lka", df_clean), sc)
    bias_eval = evaluate_risk(SimulationResult("S_HEAD", "candidate_lka", df_head_bias), sc)

    assert clean_eval.propagation.raw_metrics["mean_heading_discrepancy"] == pytest.approx(0.0)
    assert bias_eval.propagation.raw_metrics["mean_lateral_discrepancy"] == pytest.approx(0.0)
    assert bias_eval.propagation.raw_metrics["mean_heading_discrepancy"] == pytest.approx(0.5)
    assert bias_eval.propagation.raw_metrics["mean_sensor_discrepancy"] == pytest.approx(
        DEFAULT_RISK_CONFIG.propagation_heading_discrepancy_weight * 0.5
    )
    assert bias_eval.p > clean_eval.p
    assert bias_eval.risk_score > clean_eval.risk_score

    # 2. Closed-loop simulation with heading-only SensorBiasFault
    s1 = get_preset("S1")
    sim_clean = run_simulation(s1, CandidateLKAController(), config=SHORT)
    sim_heading_fault = run_simulation(
        s1,
        CandidateLKAController(),
        config=SHORT,
        faults=FaultInjectionConfig(
            faults=(
                SensorBiasFault(
                    lateral_bias_m=0.0,
                    heading_bias_rad=0.10,
                    start_time_s=1.0,
                    duration_s=2.0,
                ),
            )
        ),
    )
    risk_clean = evaluate_risk(sim_clean, s1, sim_config=SHORT)
    risk_fault = evaluate_risk(sim_heading_fault, s1, sim_config=SHORT)
    assert risk_fault.propagation.raw_metrics["mean_heading_discrepancy"] > 0.0
    assert risk_fault.propagation.raw_metrics["mean_sensor_discrepancy"] > 0.0
    assert risk_fault.p > risk_clean.p
    assert risk_fault.risk_score > risk_clean.risk_score


def test_curvature_sources_transparency_and_mismatch_rejection():
    # Case 1: ScenarioConfig curvature supplied (both curved and measured zero)
    s4 = get_preset("S4")
    res_s4 = run_simulation(s4, CandidateLKAController(), config=SHORT)
    eval_sc = evaluate_risk(res_s4, s4, sim_config=SHORT)
    assert eval_sc.exposure.raw_metrics["curvature_available"] == 1.0
    assert "source: scenario_config" in eval_sc.exposure.rationale
    assert not any("Road curvature unavailable" in a for a in eval_sc.assumptions)
    assert "road curvature was unavailable" not in eval_sc.explanation

    # Case 2: ScenarioConfig=None, ground-truth curvature telemetry available (non-zero & measured zero)
    df_curved = _make_telemetry_df(11, include_fault_cols=True, true_curv=0.008)
    eval_ft_curved = evaluate_risk(SimulationResult("S_FT", "candidate_lka", df_curved), None)
    assert eval_ft_curved.summary.curvature_1pm == pytest.approx(0.008)
    assert eval_ft_curved.exposure.raw_metrics["curvature_available"] == 1.0
    assert eval_ft_curved.exposure.components["curvature_demand"] > 0.0
    assert "source: fault_telemetry" in eval_ft_curved.exposure.rationale
    assert not any("Road curvature unavailable" in a for a in eval_ft_curved.assumptions)
    assert "road curvature was unavailable" not in eval_ft_curved.explanation

    df_measured_zero = _make_telemetry_df(11, include_fault_cols=True, true_curv=0.0)
    eval_ft_zero = evaluate_risk(
        SimulationResult("S_FT0", "candidate_lka", df_measured_zero), None
    )
    assert eval_ft_zero.summary.curvature_1pm == pytest.approx(0.0)
    assert eval_ft_zero.exposure.raw_metrics["curvature_available"] == 1.0
    assert "source: fault_telemetry" in eval_ft_zero.exposure.rationale
    assert not any("Road curvature unavailable" in a for a in eval_ft_zero.assumptions)
    assert "road curvature was unavailable" not in eval_ft_zero.explanation

    # Case 3: Neither ScenarioConfig nor true_curvature_1pm available -> fallback assumed zero
    df_no_curv = _make_telemetry_df(11, include_fault_cols=False)
    eval_fallback = evaluate_risk(
        SimulationResult("S_NOCURV", "candidate_lka", df_no_curv), None
    )
    assert eval_fallback.summary.curvature_1pm == pytest.approx(0.0)
    assert eval_fallback.exposure.raw_metrics["curvature_available"] == 0.0
    assert eval_fallback.exposure.components["curvature_demand"] == pytest.approx(0.0)
    assert "unavailable" in eval_fallback.exposure.rationale.lower()
    assert any("Road curvature unavailable" in a for a in eval_fallback.assumptions)
    assert "road curvature was unavailable" in eval_fallback.explanation

    # Mismatch rejection in both directions
    sc_zero = ScenarioConfig("S_ZERO", "straight", speed=20.0, lane_width=3.5, curvature=0.0)
    df_nonzero_curv = _make_telemetry_df(5, include_fault_cols=True, true_curv=0.005)
    with pytest.raises(RiskValidationError, match="true_curvature_1pm"):
        evaluate_risk(SimulationResult("S_ZERO", "candidate_lka", df_nonzero_curv), sc_zero)


def test_factor_breakdown_and_risk_assessment_consistency_validation():
    def _make_summary() -> TelemetrySummary:
        return TelemetrySummary(
            sample_count=10,
            duration_s=0.18,
            distance_m=3.6,
            mean_speed_mps=20.0,
            lane_width_m=3.5,
            offroad_limit_m=2.25,
            curvature_1pm=0.0,
            max_abs_lateral_error_m=0.1,
            rms_lateral_error_m=0.05,
            max_abs_heading_error_rad=0.01,
            rms_steering_rate_rps=0.02,
            fault_columns_present=False,
            fault_active_fraction=0.0,
            sensor_invalid_fraction=0.0,
            used_scenario_config=True,
        )

    s_bd = FactorBreakdown(
        factor=FactorName.SEVERITY,
        name="Severity",
        score=0.5,
        weight=WEIGHT_SEVERITY,
        weighted_contribution=100.0 * WEIGHT_SEVERITY * 0.5,
        components={"lateral_excursion": 0.5},
        raw_metrics={"max_abs_lateral_error_m": 0.5},
        rationale="Valid severity",
    )
    l_bd = FactorBreakdown(
        factor=FactorName.LIKELIHOOD,
        name="Likelihood",
        score=0.2,
        weight=WEIGHT_LIKELIHOOD,
        weighted_contribution=100.0 * WEIGHT_LIKELIHOOD * 0.2,
        components={"warning_exceedance": 0.2},
        raw_metrics={"warning_fraction": 0.2},
        rationale="Valid likelihood",
    )
    e_bd = FactorBreakdown(
        factor=FactorName.EXPOSURE,
        name="Exposure",
        score=0.4,
        weight=WEIGHT_EXPOSURE,
        weighted_contribution=100.0 * WEIGHT_EXPOSURE * 0.4,
        components={"speed_demand": 0.4},
        raw_metrics={"mean_speed_mps": 20.0},
        rationale="Valid exposure",
    )
    p_bd = FactorBreakdown(
        factor=FactorName.PROPAGATION,
        name="Propagation",
        score=0.1,
        weight=WEIGHT_PROPAGATION,
        weighted_contribution=100.0 * WEIGHT_PROPAGATION * 0.1,
        components={"fault_presence": 0.1},
        raw_metrics={"fault_or_invalid_fraction": 0.1},
        rationale="Valid propagation",
    )
    expected_r = 100.0 * (
        WEIGHT_SEVERITY * 0.5
        + WEIGHT_LIKELIHOOD * 0.2
        + WEIGHT_EXPOSURE * 0.4
        + WEIGHT_PROPAGATION * 0.1
    )

    valid = RiskAssessment(
        scenario_id="S1",
        controller_name="candidate_lka",
        simulation_status=SimulationStatus.COMPLETED,
        risk_score=expected_r,
        severity=s_bd,
        likelihood=l_bd,
        exposure=e_bd,
        propagation=p_bd,
        summary=_make_summary(),
        assumptions=("Prototype assumption",),
        explanation="Valid assessment",
        formula=MASTER_FORMULA_STR,
    )
    assert valid.to_dict()["formula"] == MASTER_FORMULA_STR

    # 1. Incorrect weighted contribution
    with pytest.raises(RiskValidationError, match="weighted_contribution"):
        FactorBreakdown(
            factor=FactorName.SEVERITY,
            name="Severity",
            score=0.5,
            weight=WEIGHT_SEVERITY,
            weighted_contribution=25.0,
            components={},
            raw_metrics={},
            rationale="Mismatch",
        )

    # 2. Incorrect final risk score
    with pytest.raises(RiskValidationError, match="risk_score"):
        RiskAssessment(
            scenario_id="S1",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            risk_score=expected_r + 1.0,
            severity=s_bd,
            likelihood=l_bd,
            exposure=e_bd,
            propagation=p_bd,
            summary=_make_summary(),
            assumptions=("Prototype assumption",),
            explanation="Bad score",
        )

    # 3. Incorrect factor weight
    wrong_weight_s = FactorBreakdown(
        factor=FactorName.SEVERITY,
        name="Severity",
        score=0.5,
        weight=0.50,
        weighted_contribution=100.0 * 0.50 * 0.5,
        components={},
        raw_metrics={},
        rationale="Wrong weight",
    )
    with pytest.raises(RiskValidationError, match="weight"):
        RiskAssessment(
            scenario_id="S1",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            risk_score=expected_r,
            severity=wrong_weight_s,
            likelihood=l_bd,
            exposure=e_bd,
            propagation=p_bd,
            summary=_make_summary(),
            assumptions=("Prototype assumption",),
            explanation="Bad weight",
        )

    # 4. Incorrect factor identity
    wrong_id_s = FactorBreakdown(
        factor=FactorName.LIKELIHOOD,
        name="Likelihood",
        score=0.5,
        weight=WEIGHT_SEVERITY,
        weighted_contribution=100.0 * WEIGHT_SEVERITY * 0.5,
        components={},
        raw_metrics={},
        rationale="Wrong factor identity",
    )
    with pytest.raises(RiskValidationError, match="factor"):
        RiskAssessment(
            scenario_id="S1",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            risk_score=expected_r,
            severity=wrong_id_s,
            likelihood=l_bd,
            exposure=e_bd,
            propagation=p_bd,
            summary=_make_summary(),
            assumptions=("Prototype assumption",),
            explanation="Bad factor identity",
        )

    # 5. Incorrect formula string
    with pytest.raises(RiskValidationError, match="formula"):
        RiskAssessment(
            scenario_id="S1",
            controller_name="candidate_lka",
            simulation_status=SimulationStatus.COMPLETED,
            risk_score=expected_r,
            severity=s_bd,
            likelihood=l_bd,
            exposure=e_bd,
            propagation=p_bd,
            summary=_make_summary(),
            assumptions=("Prototype assumption",),
            explanation="Bad formula",
            formula="R = 100 * (0.25*S + 0.25*L + 0.25*E + 0.25*P)",
        )


def test_propagation_amplification_baseline_cases():
    sc = ScenarioConfig("S_AMP", "straight", speed=20.0, lane_width=3.5, curvature=0.0)
    half_lane = 1.75

    # Case 1: Physical error jump AT the first fault sample (index i=2 > 0)
    df_jump = _make_telemetry_df(5, include_fault_cols=True)
    df_jump["fault_active"] = [False, False, True, True, True]
    df_jump["true_lateral_error_m"] = [0.05, 0.05, 0.55, 0.55, 0.55]
    eval_jump = evaluate_risk(SimulationResult("S_AMP", "candidate_lka", df_jump), sc)
    assert eval_jump.propagation.raw_metrics["baseline_abs_lateral_error_m"] == pytest.approx(0.05)
    assert eval_jump.propagation.raw_metrics["peak_post_lateral_error_m"] == pytest.approx(0.55)
    assert eval_jump.propagation.raw_metrics["error_growth_m"] == pytest.approx(0.50)
    assert eval_jump.propagation.components["error_amplification"] == pytest.approx(
        0.50 / half_lane
    )

    # Case 2: Error growth AFTER fault activation (also via invalid sensor at i=2)
    df_growth = _make_telemetry_df(5, include_fault_cols=True)
    df_growth["fault_active"] = [False, False, False, False, False]
    df_growth["sensor_valid"] = [True, True, False, False, False]
    df_growth["true_lateral_error_m"] = [0.40, 0.10, 0.20, 0.70, 0.50]
    eval_growth = evaluate_risk(SimulationResult("S_AMP", "candidate_lka", df_growth), sc)
    # Pre-fault sample is i-1 = index 1 (0.10), not index 0 (0.40) and not index 2 (0.20)
    assert eval_growth.propagation.raw_metrics["baseline_abs_lateral_error_m"] == pytest.approx(0.10)
    assert eval_growth.propagation.raw_metrics["peak_post_lateral_error_m"] == pytest.approx(0.70)
    assert eval_growth.propagation.raw_metrics["error_growth_m"] == pytest.approx(0.60)

    # Case 3: Fault activation at the first sample (index 0)
    df_idx0 = _make_telemetry_df(5, include_fault_cols=True)
    df_idx0["fault_active"] = [True, True, True, True, True]
    df_idx0["true_lateral_error_m"] = [0.20, 0.20, 0.60, 0.40, 0.30]
    eval_idx0 = evaluate_risk(SimulationResult("S_AMP", "candidate_lka", df_idx0), sc)
    assert eval_idx0.propagation.raw_metrics["baseline_abs_lateral_error_m"] == pytest.approx(0.20)
    assert eval_idx0.propagation.raw_metrics["peak_post_lateral_error_m"] == pytest.approx(0.60)
    assert eval_idx0.propagation.raw_metrics["error_growth_m"] == pytest.approx(0.40)
    assert any("sample 0" in a for a in eval_idx0.assumptions)

    # Case 4: No-fault behavior (initial-state baseline preserved)
    df_clean = _make_telemetry_df(5, include_fault_cols=False)
    df_clean["lateral_error_m"] = [0.10, 0.35, 0.25, 0.15, 0.10]
    eval_clean = evaluate_risk(SimulationResult("S_AMP", "candidate_lka", df_clean), sc)
    assert eval_clean.propagation.raw_metrics["baseline_abs_lateral_error_m"] == pytest.approx(0.10)
    assert eval_clean.propagation.raw_metrics["peak_post_lateral_error_m"] == pytest.approx(0.35)
    assert eval_clean.propagation.raw_metrics["error_growth_m"] == pytest.approx(0.25)
