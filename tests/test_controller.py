"""Testy sterownika DP2 (dp2.controller) – logika PLC bez sieci."""

import math

import pytest

from dp2 import config
from dp2.controller import DP2Controller, decode_registers, default_registers


def test_default_registers_match_register_map():
    regs = default_registers()
    assert len(regs) == config.REG_COUNT
    d = decode_registers(regs)
    assert d["x"] == 0.0 and d["y"] == 0.0
    assert d["dp_active"] is True
    assert d["thrusters_ok"] == [1, 1, 1, 1]
    assert d["water_depth"] == pytest.approx(12.0)
    assert d["wave_hs"] == pytest.approx(1.5)
    assert d["ukc"] == pytest.approx(7.5)


def test_single_step_produces_valid_registers():
    c = DP2Controller(seed=3)
    c.step()
    d = decode_registers(c.regs)
    assert 0 <= d["risk_pct"] <= 100
    assert d["alarm_level"] in (0, 1, 2)
    assert d["ukc"] >= 0.0
    assert all(0 <= load <= 100 for load in d["thruster_loads_pct"])
    assert 0.0 <= d["heading_deg"] < 360.0


def test_dp_holds_position_in_calm_conditions():
    c = DP2Controller(seed=7)
    c.regs[config.REG_WIND_SPD] = 50      # 5 m/s
    c.regs[config.REG_WAVE_HS] = 5        # 0.5 m
    for _ in range(800):
        c.step()
    d = decode_registers(c.regs)
    assert math.hypot(d["x"], d["y"]) < 3.0
    assert d["alarm_level"] == 0
    assert d["risk_pct"] < 45


def test_heading_setpoint_tracking():
    c = DP2Controller(seed=7)
    c.regs[config.REG_SET_HDG] = 900      # 90 deg
    c.regs[config.REG_WIND_SPD] = 50
    c.regs[config.REG_WAVE_HS] = 5
    for _ in range(3000):
        c.step()
    d = decode_registers(c.regs)
    assert abs(d["heading_deg"] - 90.0) < 8.0
    assert math.hypot(d["x"], d["y"]) < 1.0


def test_dp_stop_zeroes_thruster_loads():
    c = DP2Controller(seed=1)
    c.regs[config.REG_DP_ACTIVE] = 0
    for _ in range(50):
        c.step()
    d = decode_registers(c.regs)
    assert d["thruster_loads_pct"] == [0, 0, 0, 0]


def test_failed_thruster_is_not_loaded_and_reduces_available_thrust():
    c = DP2Controller(seed=1)
    c.regs[config.REG_T2_OK] = 0
    for _ in range(30):
        c.step()
    d = decode_registers(c.regs)
    assert d["thruster_loads_pct"][1] == 0
    # WCF = (liczba sprawnych - 1) pędników = 2 * 110 kN (redundancja 100%)
    assert c.last["risk"].wcf_thrust == pytest.approx(2 * config.MAX_THRUST)


def test_redundancy_limit_caps_thruster_load():
    c = DP2Controller(seed=1)
    c.regs[config.REG_REDUNDANCY] = 80
    c.regs[config.REG_WIND_SPD] = 200     # silny wiatr wymusza pełne użycie ciągu
    c.regs[config.REG_WAVE_HS] = 30
    for _ in range(20):
        c.step()
    assert max(c.last["thrust_pct"]) <= 80


def test_shallow_water_triggers_red_alert_in_storm():
    c = DP2Controller(seed=2)
    c.regs[config.REG_REDUNDANCY] = 80
    c.regs[config.REG_WATER_DEPTH] = 55   # 5.5 m przy zanurzeniu 4.5 m
    c.regs[config.REG_WAVE_HS] = 35
    c.regs[config.REG_WIND_SPD] = 200
    c.regs[config.REG_WIND_DIR] = 290
    c.regs[config.REG_T1_OK] = 0
    for _ in range(100):
        c.step()
    d = decode_registers(c.regs)
    assert c.last["shallow_water"].is_shallow is True
    assert d["alarm_level"] == 2
    assert d["risk_pct"] >= 70
    assert d["ukc"] < 1.2


def test_speed_factor_scales_simulation_time():
    c = DP2Controller(seed=1)
    c.regs[config.REG_SPEED_FACTOR] = 10
    c.step()
    assert c.sim_time == pytest.approx(config.DT * 10)


def test_max_simulated_speed_does_not_exceed_100_percent():
    c = DP2Controller(seed=5)
    c.regs[config.REG_WIND_SPD] = 350
    c.regs[config.REG_WAVE_HS] = 50
    c.regs[config.REG_REDUNDANCY] = 100
    for _ in range(100):
        c.step()
    assert all(0 <= load <= 100 for load in c.last["thrust_pct"])


def test_ekf_filters_raw_gps_noise():
    c = DP2Controller(seed=11)
    raw_dx, ekf_dx = [], []
    prev_raw = prev_ekf = None
    for _ in range(150):
        c.step()
        d = decode_registers(c.regs)
        if prev_raw is not None:
            raw_dx.append(abs(d["raw_gps_x"] - prev_raw))
            ekf_dx.append(abs(d["x"] - prev_ekf))
        prev_raw, prev_ekf = d["raw_gps_x"], d["x"]
    # Średni skok surowego GPS (fala WF + szum) jest większy niż pozycji EKF
    assert sum(raw_dx) / len(raw_dx) > sum(ekf_dx) / len(ekf_dx)


def test_apply_inputs_and_output_blocks_roundtrip():
    c = DP2Controller(seed=1)
    incoming = list(c.regs)
    incoming[config.REG_SET_HDG] = 450
    c.apply_inputs(incoming)
    c.step()
    blocks = dict(c.output_blocks())
    assert len(blocks[config.REG_X]) == 3
    assert len(blocks[config.REG_ALARM]) == 5
    assert len(blocks[config.REG_UKC]) == 4
    # Rejestry wejściowe HMI nie są nadpisywane przez PLC
    assert c.regs[config.REG_SET_HDG] == 450
