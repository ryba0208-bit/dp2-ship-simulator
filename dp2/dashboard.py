"""Stacja operatorska HMI (Dash + Plotly) dla symulatora DP2.

Tożsame funkcje co dashboard PC z oryginału, ale bez wpisywania adresu
Raspberry Pi: adres PLC bierze się z ``DP2_PLC_HOST`` / ``DP2_PLC_PORT``
(domyślnie 127.0.0.1:5020, czyli ten sam kontener / Codespace).

Uruchomienie::

    python -m dp2.dashboard
"""

import math
import threading

import dash
import plotly.graph_objs as go
from dash import Input, Output, dcc, html
from pymodbus.client import ModbusTcpClient

from . import config
from .controller import decode_registers
from .weather import FALLBACK_RECORDS, fetch_baltic_weather_and_waves

HISTORY_LEN = 120

BG = "#0b0f14"
PANEL = "#161f2c"
TEXT = "#e6edf3"
MUTED = "#8b9db5"
ACCENT = "#4fc3f7"
GOOD = "#66bb6a"
WARN = "#ffb74d"
DANGER = "#ef5350"


class PlcLink:
    """Bezpieczne (wątkowe) połączenie Modbus TCP z PLC symulatora."""

    def __init__(self, host=None, port=None):
        self.host = host or config.PLC_HOST
        self.port = port or config.PLC_PORT
        self._client = ModbusTcpClient(self.host, port=self.port)
        self._lock = threading.Lock()

    def _ensure(self):
        if not self._client.connected:
            try:
                self._client.connect()
            except Exception:
                return False
        return self._client.connected

    def read_registers(self, count=config.REG_COUNT):
        with self._lock:
            if not self._ensure():
                return None
            try:
                rr = self._client.read_holding_registers(0, count=count)
                if rr.isError():
                    return None
                return list(rr.registers)
            except Exception:
                self._client.close()
                return None

    def write_register(self, address, value):
        with self._lock:
            if not self._ensure():
                return False
            try:
                rr = self._client.write_register(address, int(value))
                return not rr.isError()
            except Exception:
                self._client.close()
                return False

    def write_registers(self, address, values):
        with self._lock:
            if not self._ensure():
                return False
            try:
                rr = self._client.write_registers(address, [int(v) for v in values])
                return not rr.isError()
            except Exception:
                self._client.close()
                return False

    def close(self):
        with self._lock:
            try:
                self._client.close()
            except Exception:
                pass


def create_app(link=None):
    """Buduje aplikację Dash (fabryka – ułatwia testy i ponowne użycie)."""
    link = link or PlcLink()

    app = dash.Dash(__name__)
    app.title = "DP2 EKF & Shallow Water HMI"

    state = {
        "ekf_x": [],
        "ekf_y": [],
        "raw_x": [],
        "raw_y": [],
        "weather": None,
        "weather_idx": 0,
    }

    def _empty_figure(text):
        fig = go.Figure()
        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor=PANEL,
            plot_bgcolor=PANEL,
            annotations=[dict(text=text, showarrow=False, font=dict(color=MUTED))],
            xaxis=dict(visible=False),
            yaxis=dict(visible=False),
            margin=dict(l=20, r=20, t=20, b=20),
        )
        return fig

    app.layout = html.Div(
        style={
            "backgroundColor": BG,
            "color": TEXT,
            "fontFamily": "Segoe UI, Arial, sans-serif",
            "minHeight": "100vh",
            "padding": "20px",
        },
        children=[
            html.Div(
                style={"display": "flex", "justifyContent": "space-between", "flexWrap": "wrap", "gap": "10px"},
                children=[
                    html.H1(
                        "⚓ Stacja DP2 (EKF + Fale + Płytka Woda) – symulator w chmurze",
                        style={"color": ACCENT, "marginBottom": "10px", "fontSize": "28px"},
                    ),
                    html.Div(
                        f"PLC: {link.host}:{link.port} (Modbus TCP)",
                        style={"color": MUTED, "fontSize": "13px", "alignSelf": "center"},
                    ),
                ],
            ),
            html.Div(
                id="alarm-banner",
                style={"padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold", "fontSize": "17px"},
            ),
            html.Div(
                style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(200px, 1fr))", "gap": "15px", "marginBottom": "20px"},
                children=[
                    html.Div(id="kpi-risk", style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                    html.Div(id="kpi-ukc", style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                    html.Div(id="kpi-env", style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                    html.Div(id="kpi-pos", style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                ],
            ),
            html.Div(
                style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(420px, 1fr))", "gap": "20px"},
                children=[
                    html.Div(
                        style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "10px"},
                        children=[
                            html.H3("Pozycja DP (Filtr Kalmana EKF vs Surowy GPS na fali)"),
                            dcc.Graph(id="dp-plot", style={"height": "440px"}, config={"displayModeBar": False}),
                        ],
                    ),
                    html.Div(
                        style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "10px"},
                        children=[
                            html.H3("Parametry Środowiska i Awarie DP2"),
                            html.Label("Redundancja / Dostępna Moc Systemu [%]:"),
                            dcc.Slider(
                                id="redundancy-slider", min=50, max=100, step=5, value=100,
                                marks={50: "50%", 70: "70%", 80: "80% (Limit)", 100: "100%"},
                            ),
                            html.Br(),
                            html.Label("Głębokość akwenu [m] (Zanurzenie statku = 4.5 m):"),
                            dcc.Slider(
                                id="depth-slider", min=5.0, max=25.0, step=0.5, value=12.0,
                                marks={5.5: "5.5m (Płytko!)", 8.0: "8m", 15.0: "15m", 25.0: "25m"},
                            ),
                            html.Br(),
                            html.Label("Wysokość fali znaczącej Hs [m]:"),
                            dcc.Slider(
                                id="wave-slider", min=0.0, max=5.0, step=0.5, value=1.5,
                                marks={0: "0m", 1.5: "1.5m", 3.0: "3.0m", 5.0: "5.0m"},
                            ),
                            html.Br(),
                            html.Label("Sprawność Pędników (Odznacz = Awaria):"),
                            dcc.Checklist(
                                id="thrusters-checklist",
                                options=[{"label": f" T{i + 1}", "value": i} for i in range(4)],
                                value=[0, 1, 2, 3],
                                inline=True,
                                style={"margin": "10px 0 15px 0"},
                                inputStyle={"marginRight": "4px"},
                                labelStyle={"marginRight": "14px"},
                            ),
                            html.Div(
                                style={"display": "flex", "gap": "15px", "alignItems": "center", "flexWrap": "wrap"},
                                children=[
                                    html.Div(
                                        children=[
                                            html.Label("Tryb DP2:"),
                                            dcc.RadioItems(
                                                id="dp-mode-radio",
                                                options=[{"label": " Auto DP2", "value": 1}, {"label": " STOP", "value": 0}],
                                                value=1,
                                                inline=True,
                                                inputStyle={"marginRight": "4px"},
                                                labelStyle={"marginRight": "12px"},
                                            ),
                                        ]
                                    ),
                                    html.Div(
                                        children=[
                                            html.Label("Przyspieszenie czasu:"),
                                            dcc.RadioItems(
                                                id="speed-radio",
                                                options=[{"label": " 1x", "value": 1}, {"label": " 10x", "value": 10}],
                                                value=1,
                                                inline=True,
                                                inputStyle={"marginRight": "4px"},
                                                labelStyle={"marginRight": "12px"},
                                            ),
                                        ]
                                    ),
                                    html.Button(
                                        "Wczytaj sztorm z Open-Meteo",
                                        id="btn-weather",
                                        n_clicks=0,
                                        style={
                                            "backgroundColor": ACCENT,
                                            "color": "#000",
                                            "border": "none",
                                            "padding": "8px 14px",
                                            "borderRadius": "5px",
                                            "fontWeight": "bold",
                                            "cursor": "pointer",
                                            "marginTop": "18px",
                                        },
                                    ),
                                ],
                            ),
                            html.Div(id="weather-info", style={"marginTop": "10px", "color": WARN, "fontSize": "13px"}),
                        ],
                    ),
                ],
            ),
            html.Div(
                style={"backgroundColor": PANEL, "padding": "15px", "borderRadius": "10px", "marginTop": "20px"},
                children=[
                    html.H3("Obciążenie Pędników [%] (z uwzględnieniem strat na płytkiej wodzie)"),
                    dcc.Graph(id="thruster-bars", style={"height": "230px"}, config={"displayModeBar": False}),
                ],
            ),
            dcc.Interval(id="interval-update", interval=500, n_intervals=0),
        ],
    )

    @app.callback(
        [Output("weather-info", "children"), Output("wave-slider", "value")],
        Input("btn-weather", "n_clicks"),
        prevent_initial_call=True,
    )
    def load_history(n_clicks):
        if state["weather"] is None:
            state["weather"] = fetch_baltic_weather_and_waves()
        records = state["weather"] or FALLBACK_RECORDS
        t_str, spd, direction, hs = records[state["weather_idx"] % len(records)]
        state["weather_idx"] += 1
        link.write_registers(config.REG_WIND_SPD, [int(spd * 10), int(direction)])
        link.write_register(config.REG_WAVE_HS, int(round(hs * 10)))
        return (
            f"Dane ({t_str}): Wiatr {spd} m/s ({direction}°), Fala Hs = {hs} m "
            f"[{state['weather_idx']}/{len(records)}]"
        ), hs

    @app.callback(
        [
            Output("dp-plot", "figure"),
            Output("thruster-bars", "figure"),
            Output("alarm-banner", "children"),
            Output("alarm-banner", "style"),
            Output("kpi-risk", "children"),
            Output("kpi-ukc", "children"),
            Output("kpi-env", "children"),
            Output("kpi-pos", "children"),
        ],
        [
            Input("interval-update", "n_intervals"),
            Input("redundancy-slider", "value"),
            Input("depth-slider", "value"),
            Input("wave-slider", "value"),
            Input("thrusters-checklist", "value"),
            Input("speed-radio", "value"),
            Input("dp-mode-radio", "value"),
        ],
    )
    def update_hmi(n, redundancy, depth, wave_hs, active_thrusters, speed_factor, dp_mode):
        active_thrusters = active_thrusters or []
        t_status = [1 if i in active_thrusters else 0 for i in range(4)]

        # Wysłanie ustawień operatora do PLC (rejestry HR 6..7, 13..19)
        link.write_register(config.REG_REDUNDANCY, redundancy)
        link.write_register(config.REG_DP_ACTIVE, 1 if dp_mode == 1 else 0)
        link.write_registers(config.REG_T1_OK, t_status)
        link.write_register(config.REG_SPEED_FACTOR, speed_factor)
        link.write_register(config.REG_WAVE_HS, int(round(wave_hs * 10)))
        link.write_register(config.REG_WATER_DEPTH, int(round(depth * 10)))

        regs = link.read_registers()
        if regs is None:
            err_style = {"backgroundColor": DANGER, "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold"}
            msg = f"❌ Brak połączenia z PLC ({link.host}:{link.port}) – sprawdź, czy działa `python -m dp2.modbus_server`."
            return (
                _empty_figure("Brak danych – PLC offline"),
                _empty_figure("Brak danych – PLC offline"),
                msg,
                err_style,
                "",
                "",
                "",
                "",
            )

        d = decode_registers(regs)
        x, y, hdg = d["x"], d["y"], d["heading_deg"]
        raw_x, raw_y = d["raw_gps_x"], d["raw_gps_y"]
        wind_spd = d["wind_spd"]
        alarm = d["alarm_level"]
        t_loads = d["thruster_loads_pct"]
        ukc = d["ukc"]
        risk_pct = d["risk_pct"]

        state["ekf_x"].append(x)
        state["ekf_y"].append(y)
        state["raw_x"].append(raw_x)
        state["raw_y"].append(raw_y)
        for key in ("ekf_x", "ekf_y", "raw_x", "raw_y"):
            if len(state[key]) > HISTORY_LEN:
                state[key].pop(0)

        # --- Wykres pozycji (Watch Circles 3 m / 6 m) ---------------------------
        fig_dp = go.Figure()
        theta = [i * math.pi / 50 for i in range(101)]
        fig_dp.add_trace(
            go.Scatter(
                x=[3 * math.cos(t) for t in theta],
                y=[3 * math.sin(t) for t in theta],
                mode="lines",
                name="Limit Ostrzegawczy (3 m)",
                line=dict(color=WARN, dash="dash"),
            )
        )
        fig_dp.add_trace(
            go.Scatter(
                x=[6 * math.cos(t) for t in theta],
                y=[6 * math.sin(t) for t in theta],
                mode="lines",
                name="Limit Alarmowy (6 m)",
                line=dict(color=DANGER, dash="dot"),
            )
        )
        fig_dp.add_trace(
            go.Scatter(
                x=state["raw_x"],
                y=state["raw_y"],
                mode="markers",
                name="Surowy GPS (z falą)",
                marker=dict(size=4, color=MUTED, opacity=0.55),
            )
        )
        fig_dp.add_trace(
            go.Scatter(
                x=state["ekf_x"],
                y=state["ekf_y"],
                mode="lines",
                name="Pozycja EKF (wygładzona)",
                line=dict(color=ACCENT, width=3),
            )
        )
        fig_dp.add_trace(
            go.Scatter(
                x=[x],
                y=[y],
                mode="markers",
                name="Statek",
                marker=dict(size=14, color=GOOD, symbol="triangle-up", line=dict(color="#ffffff", width=1)),
            )
        )
        # Wektor kursu (0° = północ / +Y, zgodnie z konwencją nawigacyjną)
        hdg_rad = math.radians(hdg)
        fig_dp.add_annotation(
            x=x + 1.8 * math.sin(hdg_rad),
            y=y + 1.8 * math.cos(hdg_rad),
            ax=x,
            ay=y,
            xref="x",
            yref="y",
            axref="x",
            ayref="y",
            showarrow=True,
            arrowhead=2,
            arrowwidth=2,
            arrowcolor=GOOD,
            text="",
        )
        fig_dp.update_layout(
            template="plotly_dark",
            paper_bgcolor=PANEL,
            plot_bgcolor=PANEL,
            xaxis=dict(range=[-10, 10], title="X [m]", gridcolor="#243447"),
            yaxis=dict(range=[-10, 10], title="Y [m]", gridcolor="#243447", scaleanchor="x", scaleratio=1),
            legend=dict(orientation="h", y=-0.18),
            margin=dict(l=40, r=20, t=20, b=40),
        )

        # --- Obciążenie pędników --------------------------------------------------
        colors = [
            DANGER if t_status[i] == 0 else (WARN if t_loads[i] > 75 else GOOD)
            for i in range(4)
        ]
        fig_bars = go.Figure(
            go.Bar(
                x=["T1 (Dziób SB)", "T2 (Dziób PS)", "T3 (Rufa SB)", "T4 (Rufa PS)"],
                y=t_loads,
                marker_color=colors,
                text=[f"{v}%" if t_status[i] == 1 else "AWARIA" for i, v in enumerate(t_loads)],
                textposition="auto",
            )
        )
        fig_bars.update_layout(
            template="plotly_dark",
            paper_bgcolor=PANEL,
            plot_bgcolor=PANEL,
            yaxis=dict(range=[0, 105], title="Obciążenie [%]", gridcolor="#243447"),
            margin=dict(l=40, r=20, t=10, b=30),
        )

        # --- Baner alarmowy i KPI ------------------------------------------------
        if alarm == 2:
            b_style = {"backgroundColor": "#c62828", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold", "fontSize": "17px"}
            b_text = f"🚨 RED ALERT DP2! Ryzyko: {risk_pct}% | UKC: {ukc:.2f} m | Natychmiast przerwij operację i odejdź na głębszą wodę!"
        elif alarm == 1:
            b_style = {"backgroundColor": "#ef6c00", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold", "fontSize": "17px"}
            b_text = f"⚠️ ADVISORY DP2 (status zdegradowany) | Redundancja: {redundancy}% | Ryzyko: {risk_pct}% | UKC: {ukc:.2f} m"
        else:
            b_style = {"backgroundColor": "#2e7d32", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold", "fontSize": "17px"}
            b_text = f"✅ STATUS DP2: ZIELONY | Pełna zdolność utrzymania pozycji | Ryzyko: {risk_pct}%"
        if dp_mode == 0:
            b_text = f"⏸️ DP2 STOP (ręczny) | Ryzyko: {risk_pct}% | Pozycja ({x:.1f}, {y:.1f}) m"

        kpi_risk = [
            html.Div("RYZYKO DP2", style={"color": MUTED, "fontSize": "12px"}),
            html.H2(f"{risk_pct}%", style={"color": DANGER if risk_pct >= 70 else (WARN if risk_pct >= 45 else GOOD), "margin": "5px 0"}),
        ]
        kpi_ukc = [
            html.Div("ZAPAS WODY (UKC)", style={"color": MUTED, "fontSize": "12px"}),
            html.H2(f"{ukc:.2f} m", style={"color": DANGER if ukc < 1.2 else (WARN if ukc < 2.0 else ACCENT), "margin": "5px 0"}),
        ]
        kpi_env = [
            html.Div("WIATR / FALA Hs", style={"color": MUTED, "fontSize": "12px"}),
            html.H2(f"{wind_spd:.1f} m/s | {wave_hs:.1f} m", style={"color": TEXT, "margin": "5px 0"}),
        ]
        kpi_pos = [
            html.Div("POZYCJA EKF / KURS", style={"color": MUTED, "fontSize": "12px"}),
            html.H2(f"({x:.1f}, {y:.1f}) m | {hdg:.1f}°", style={"color": GOOD, "margin": "5px 0"}),
        ]

        return fig_dp, fig_bars, b_text, b_style, kpi_risk, kpi_ukc, kpi_env, kpi_pos

    app.plc_link = link  # ułatwia testy / zamknięcie połączenia
    return app


def main():
    app = create_app()
    app.run(host=config.DASH_HOST, port=config.DASH_PORT, debug=False)


if __name__ == "__main__":
    main()
