"""Testy dashboardu HMI: layout, rejestracja callbacków, logika callbacków z fake PLC."""

import socket

from dp2 import config
from dp2.controller import DP2Controller
from dp2.dashboard import PlcLink, create_app


class FakeLink:
    """Atrapa PLC – przechowuje rejestry w pamięci (bez Modbus TCP)."""

    def __init__(self, controller=None, online=True):
        self.controller = controller or DP2Controller(seed=1)
        self.controller.step()
        self.regs = list(self.controller.regs)
        self.online = online
        self.host = "fake-plc"
        self.port = 5020
        self.writes = []

    def read_registers(self, count=config.REG_COUNT):
        if not self.online:
            return None
        return list(self.regs[:count])

    def write_register(self, address, value):
        self.writes.append((address, int(value)))
        if not self.online:
            return False
        self.regs[address] = int(value)
        return True

    def write_registers(self, address, values):
        self.writes.append((address, [int(v) for v in values]))
        if not self.online:
            return False
        for i, v in enumerate(values):
            self.regs[address + i] = int(v)
        return True


def _callback(app, prefix):
    for key, entry in app.callback_map.items():
        if prefix in key:
            fn = entry["callback"]
            # Dash 4 opakowuje callback w kontekst (outputs_list) – bierzemy oryginał
            return getattr(fn, "__wrapped__", fn)
    raise AssertionError(f"Brak callbacku z {prefix} w {list(app.callback_map)}")


def test_layout_and_callbacks_are_registered():
    app = create_app(link=FakeLink())
    client = app.server.test_client()

    index = client.get("/")
    assert index.status_code == 200
    assert b"DP2 EKF & Shallow Water HMI" in index.data

    layout = client.get("/_dash-layout").get_data(as_text=True)
    assert "Stacja DP2" in layout
    assert "interval-update" in layout
    assert "thruster-bars" in layout
    assert "dp-mode-radio" in layout

    deps = client.get("/_dash-dependencies").get_data(as_text=True)
    assert "btn-weather" in deps
    assert "dp-mode-radio" in deps
    assert "interval-update" in deps


def test_update_callback_writes_controls_and_returns_live_hmi():
    link = FakeLink()
    app = create_app(link=link)
    update = _callback(app, "dp-plot.figure")

    result = update(0, 80, 5.5, 3.5, [0, 1, 2, 3], 1, 1)
    fig_dp, fig_bars, banner, banner_style, kpi_risk, kpi_ukc, kpi_env, kpi_pos = result

    # Sterowanie trafiło do rejestrów PLC
    written = dict((addr, val) for addr, val in link.writes if isinstance(val, int))
    assert written[config.REG_REDUNDANCY] == 80
    assert written[config.REG_WATER_DEPTH] == 55
    assert written[config.REG_WAVE_HS] == 35
    assert written[config.REG_DP_ACTIVE] == 1
    assert [link.regs[config.REG_T1_OK + i] for i in range(4)] == [1, 1, 1, 1]

    # Wykresy i KPI są zbudowane
    trace_names = [t.name for t in fig_dp.data]
    assert "Limit Ostrzegawczy (3 m)" in trace_names
    assert "Limit Alarmowy (6 m)" in trace_names
    assert "Statek" in trace_names
    assert len(fig_bars.data) == 1
    assert len(kpi_risk) == 2 and "RYZYKO DP2" in kpi_risk[0].children
    assert "ZAPAS WODY (UKC)" in kpi_ukc[0].children
    assert "WIATR / FALA Hs" in kpi_env[0].children
    assert "POZYCJA EKF / KURS" in kpi_pos[0].children
    assert isinstance(banner, str) and banner
    assert "backgroundColor" in banner_style


def test_update_callback_reports_red_alert_from_plc_registers():
    link = FakeLink()
    link.regs[config.REG_ALARM] = 2
    link.regs[config.REG_RISK] = 92
    link.regs[config.REG_UKC] = 85  # 0.85 m
    app = create_app(link=link)
    update = _callback(app, "dp-plot.figure")

    _, _, banner, banner_style, kpi_risk, *_ = update(0, 80, 5.5, 3.5, [0, 1, 2, 3], 1, 1)
    assert "RED ALERT" in banner
    assert "92%" in banner
    assert banner_style["backgroundColor"] == "#c62828"
    assert "92%" in kpi_risk[1].children


def test_update_callback_reports_dp_stop():
    link = FakeLink()
    app = create_app(link=link)
    update = _callback(app, "dp-plot.figure")

    _, _, banner, *_ = update(0, 100, 12.0, 1.5, [0, 1, 2, 3], 1, 0)
    assert "STOP" in banner
    assert link.regs[config.REG_DP_ACTIVE] == 0


def test_update_callback_handles_offline_plc():
    link = FakeLink(online=False)
    app = create_app(link=link)
    update = _callback(app, "dp-plot.figure")

    result = update(0, 100, 12.0, 1.5, [0, 1, 2, 3], 1, 1)
    fig_dp, fig_bars, banner, banner_style, kpi_risk, kpi_ukc, kpi_env, kpi_pos = result
    assert "Brak połączenia z PLC" in banner
    assert banner_style["backgroundColor"] == "#ef5350"
    assert len(fig_dp.data) == 0 and len(fig_bars.data) == 0
    assert kpi_risk == "" and kpi_pos == ""


def test_load_history_callback_writes_wind_and_wave(monkeypatch):
    import dp2.dashboard as dashboard_mod

    monkeypatch.setattr(
        dashboard_mod,
        "fetch_baltic_weather_and_waves",
        lambda timeout=5: [("2023-10-07T20:00", 23.0, 290, 4.1)],
    )
    link = FakeLink()
    app = create_app(link=link)
    load_history = _callback(app, "weather-info")

    text, hs = load_history(1)
    assert "Wiatr 23.0 m/s" in text and "290°" in text and "4.1 m" in text
    assert hs == 4.1
    assert link.regs[config.REG_WIND_SPD] == 230
    assert link.regs[config.REG_WIND_DIR] == 290
    assert link.regs[config.REG_WAVE_HS] == 41


def test_plc_link_returns_none_when_no_server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    link = PlcLink("127.0.0.1", free_port)
    assert link.read_registers() is None
    assert link.write_register(0, 1) is False
    link.close()
