"""Test integracyjny: prawdziwy serwer Modbus TCP (subprocess) + klient pymodbus."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from pymodbus.client import ModbusTcpClient

from dp2 import config
from dp2.controller import decode_registers

ROOT = Path(__file__).resolve().parents[1]


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_port(port, timeout=15.0, proc=None):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        if proc is not None and proc.poll() is not None:
            return False
        time.sleep(0.1)
    return False


@pytest.fixture()
def plc_port():
    port = _free_port()
    env = dict(os.environ, DP2_PLC_PORT=str(port), DP2_PLC_BIND="127.0.0.1")
    proc = subprocess.Popen(
        [sys.executable, "-m", "dp2.modbus_server"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if not _wait_for_port(port, proc=proc):
        out = proc.stdout.read() if proc.poll() is not None else ""
        proc.kill()
        pytest.fail(f"Serwer Modbus nie wystartował na porcie {port}: {out}")
    yield port
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture()
def client(plc_port):
    c = ModbusTcpClient("127.0.0.1", port=plc_port)
    assert c.connect() is True
    yield c
    c.close()


def _read(client):
    rr = client.read_holding_registers(0, count=config.REG_COUNT)
    assert not rr.isError()
    return decode_registers(rr.registers)


def test_server_exposes_full_register_map_and_updates(client):
    d1 = _read(client)
    assert 0 <= d1["risk_pct"] <= 100
    assert 0.0 <= d1["heading_deg"] < 360.0
    assert d1["ukc"] > 0.0

    time.sleep(1.2)
    rr2 = client.read_holding_registers(0, count=config.REG_COUNT)
    d2 = decode_registers(rr2.registers)

    # Po 1.2 s symulacji (12 cykli PLC) coś musi się zmienić: pozycja lub obciążenia
    changed = (
        (d1["x"], d1["y"], d1["heading_deg"], d1["raw_gps_x"]) !=
        (d2["x"], d2["y"], d2["heading_deg"], d2["raw_gps_x"])
    )
    assert changed, "Rejestry PLC nie aktualizują się w czasie"


def test_storm_scenario_over_modbus_triggers_red_alert(client):
    client.write_register(config.REG_REDUNDANCY, 80)
    client.write_registers(config.REG_T1_OK, [0, 1, 1, 1])   # awaria T1
    client.write_register(config.REG_WATER_DEPTH, 55)        # 5.5 m
    client.write_register(config.REG_WAVE_HS, 35)            # Hs = 3.5 m
    client.write_registers(config.REG_WIND_SPD, [200, 290])  # 20 m/s z 290°

    deadline = time.time() + 6
    d = None
    while time.time() < deadline:
        d = _read(client)
        if d["alarm_level"] == 2 and d["risk_pct"] >= 70:
            break
        time.sleep(0.3)

    assert d is not None
    assert d["alarm_level"] == 2
    assert d["risk_pct"] >= 70
    assert d["ukc"] < 1.2
    assert d["thruster_loads_pct"][0] == 0
    assert d["redundancy_pct"] == 80
    assert d["thrusters_ok"] == [0, 1, 1, 1]


def test_plc_owned_registers_are_read_only_for_hmi(client):
    client.write_register(config.REG_RISK, 12345)
    client.write_register(config.REG_UKC, 12345)
    time.sleep(0.6)  # co najmniej kilka cykli PLC nadpisuje wyjścia
    rr = client.read_holding_registers(config.REG_UKC, count=2)
    ukc, risk = rr.registers
    assert 0 <= risk <= 100
    assert 0 < ukc < 2000
    assert ukc != 12345 and risk != 12345


def test_hmi_control_registers_are_preserved(client):
    client.write_register(config.REG_SET_HDG, 900)  # 90.0°
    client.write_register(config.REG_WATER_DEPTH, 120)
    time.sleep(0.5)
    rr = client.read_holding_registers(config.REG_SET_HDG, count=1)
    rr2 = client.read_holding_registers(config.REG_WATER_DEPTH, count=1)
    assert rr.registers[0] == 900
    assert rr2.registers[0] == 120
