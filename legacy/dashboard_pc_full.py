import math
import dash
from dash import dcc, html, Input, Output
import plotly.graph_objs as go
import requests
from pymodbus.client import ModbusTcpClient

# === ADRES IP RASPBERRY PI 5 ===
RPI_IP = "192.168.1.100"  # <--- PODMIEŃ NA IP SWOJEGO RPi 5
RPI_PORT = 5020

client = ModbusTcpClient(RPI_IP, port=RPI_PORT)


def fetch_baltic_weather_and_waves():
    # Współrzędne Bałtyku (okolice Dziwnowa / Kamienia Pomorskiego)
    lat, lon = 54.05, 14.72
    w_url = (
        f"https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}"
        "&start_date=2023-10-06&end_date=2023-10-08&hourly=wind_speed_10m,wind_direction_10m&wind_speed_unit=ms"
    )
    m_url = (
        f"https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}"
        "&start_date=2023-10-06&end_date=2023-10-08&hourly=wave_height"
    )
    try:
        w_res = requests.get(w_url, timeout=5).json()["hourly"]
        m_res = requests.get(m_url, timeout=5).json()["hourly"]
        records = []
        for i in range(len(w_res["time"])):
            hs = m_res["wave_height"][i] if m_res["wave_height"][i] is not None else 1.2
            records.append((w_res["time"][i], w_res["wind_speed_10m"][i], w_res["wind_direction_10m"][i], hs))
        return records
    except Exception:
        return [("2023-10-07T14:00", 19.5, 315, 3.2), ("2023-10-07T20:00", 23.0, 290, 4.1)]


HISTORY_DATA = fetch_baltic_weather_and_waves()
hist_idx = 0

app = dash.Dash(__name__)
app.title = "DP2 EKF & Shallow Water HMI"

ekf_x, ekf_y, raw_x_hist = [], [], []

app.layout = html.Div(
    style={"backgroundColor": "#0b0f14", "color": "#e6edf3", "fontFamily": "Segoe UI, Arial", "padding": "20px"},
    children=[
        html.H1("⚓ Stacja DP2 (EKF + Fale + Płytka Woda) – RPi 5 PLC", style={"color": "#4fc3f7", "marginBottom": "10px"}),

        html.Div(
            id="alarm-banner",
            style={"padding": "15px", "borderRadius": "8px", "marginBottom": "20px", "fontWeight": "bold", "fontSize": "17px"},
        ),

        html.Div(
            style={"display": "grid", "gridTemplateColumns": "repeat(4, 1fr)", "gap": "15px", "marginBottom": "20px"},
            children=[
                html.Div(id="kpi-risk", style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                html.Div(id="kpi-ukc", style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                html.Div(id="kpi-env", style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
                html.Div(id="kpi-pos", style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "8px", "textAlign": "center"}),
            ],
        ),

        html.Div(
            style={"display": "grid", "gridTemplateColumns": "1.2fr 1fr", "gap": "20px"},
            children=[
                html.Div(
                    style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "10px"},
                    children=[
                        html.H3("Pozycja DP (Filtr Kalmana EKF vs Surowy GPS na fali)"),
                        dcc.Graph(id="dp-plot", style={"height": "420px"}),
                    ],
                ),

                html.Div(
                    style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "10px"},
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
                            options=[{"label": f" T{i+1}", "value": i} for i in range(4)],
                            value=[0, 1, 2, 3],
                            inline=True,
                            style={"margin": "10px 0 15px 0"},
                        ),

                        html.Div(
                            style={"display": "flex", "gap": "15px", "alignItems": "center"},
                            children=[
                                dcc.RadioItems(
                                    id="speed-radio",
                                    options=[{"label": " 1x", "value": 1}, {"label": " 10x", "value": 10}],
                                    value=1,
                                    inline=True,
                                ),
                                html.Button(
                                    "Wczytaj sztorm z Open-Meteo",
                                    id="btn-weather",
                                    n_clicks=0,
                                    style={
                                        "backgroundColor": "#4fc3f7",
                                        "color": "#000",
                                        "border": "none",
                                        "padding": "8px 14px",
                                        "borderRadius": "5px",
                                        "fontWeight": "bold",
                                        "cursor": "pointer",
                                    },
                                ),
                            ],
                        ),
                        html.Div(id="weather-info", style={"marginTop": "10px", "color": "#ffb74d", "fontSize": "13px"}),
                    ],
                ),
            ],
        ),

        html.Div(
            style={"backgroundColor": "#161f2c", "padding": "15px", "borderRadius": "10px", "marginTop": "20px"},
            children=[
                html.H3("Obciążenie Pędników [%] (z uwzględnieniem strat na płytkiej wodzie)"),
                dcc.Graph(id="thruster-bars", style={"height": "220px"}),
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
    global hist_idx
    t_str, spd, direction, hs = HISTORY_DATA[hist_idx % len(HISTORY_DATA)]
    hist_idx += 1
    if client.connect():
        client.write_registers(4, [int(spd * 10), int(direction)])
        client.write_register(18, int(hs * 10))
    return f"Dane ({t_str}): Wiatr {spd} m/s ({direction}°), Fala Hs = {hs} m", hs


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
    ],
)
def update_hmi(n, redundancy, depth, wave_hs, active_thrusters, speed_factor):
    if not client.connect():
        err_style = {"backgroundColor": "#ef5350", "color": "#fff", "padding": "15px", "borderRadius": "8px"}
        return go.Figure(), go.Figure(), f"❌ Brak połączenia z RPi 5 ({RPI_IP}:{RPI_PORT})", err_style, "", "", "", ""

    t_status = [1 if i in active_thrusters else 0 for i in range(4)]
    client.write_register(6, redundancy)
    client.write_registers(13, t_status)
    client.write_register(17, speed_factor)
    client.write_register(18, int(wave_hs * 10))
    client.write_register(19, int(depth * 10))

    regs = client.read_holding_registers(0, count=23).registers
    x = (regs[0] - 10000) / 10.0
    y = (regs[1] - 10000) / 10.0
    hdg = regs[2] / 10.0
    wind_spd = regs[4] / 10.0
    alarm = regs[8]
    t_loads = regs[9:13]
    ukc = regs[20] / 100.0
    risk_pct = regs[21]
    raw_x = (regs[22] - 10000) / 10.0

    ekf_x.append(x)
    ekf_y.append(y)
    raw_x_hist.append(raw_x)
    if len(ekf_x) > 80:
        ekf_x.pop(0)
        ekf_y.pop(0)
        raw_x_hist.pop(0)

    fig_dp = go.Figure()
    theta = [i * math.pi / 50 for i in range(101)]
    fig_dp.add_trace(
        go.Scatter(
            x=[3 * math.cos(t) for t in theta],
            y=[3 * math.sin(t) for t in theta],
            mode="lines",
            name="Limit Ostrzegawczy (3m)",
            line=dict(color="#ffb74d", dash="dash"),
        )
    )
    fig_dp.add_trace(
        go.Scatter(
            x=[6 * math.cos(t) for t in theta],
            y=[6 * math.sin(t) for t in theta],
            mode="lines",
            name="Limit Alarmowy (6m)",
            line=dict(color="#ef5350", dash="dot"),
        )
    )
    fig_dp.add_trace(
        go.Scatter(
            x=raw_x_hist,
            y=ekf_y,
            mode="markers",
            name="Surowy GPS (z falą)",
            marker=dict(size=4, color="#8b9db5", opacity=0.5),
        )
    )
    fig_dp.add_trace(
        go.Scatter(
            x=ekf_x,
            y=ekf_y,
            mode="lines",
            name="Pozycja EKF (Wygładzona)",
            line=dict(color="#4fc3f7", width=3),
        )
    )
    fig_dp.add_trace(
        go.Scatter(
            x=[x],
            y=[y],
            mode="markers",
            name="Statek",
            marker=dict(size=14, color="#66bb6a"),
        )
    )
    fig_dp.update_layout(
        template="plotly_dark",
        xaxis=dict(range=[-10, 10], title="X [m]"),
        yaxis=dict(range=[-10, 10], title="Y [m]"),
        margin=dict(l=30, r=20, t=20, b=30),
    )

    colors = ["#ef5350" if t_status[i] == 0 else ("#ffb74d" if t_loads[i] > 75 else "#66bb6a") for i in range(4)]
    fig_bars = go.Figure(
        go.Bar(
            x=["T1 (Dziób SB)", "T2 (Dziób PS)", "T3 (Rufa SB)", "T4 (Rufa PS)"],
            y=t_loads,
            marker_color=colors,
            text=[f"{v}%" if t_status[i] == 1 else "AWARIA" for i, v in enumerate(t_loads)],
            textposition="auto",
        )
    )
    fig_bars.update_layout(template="plotly_dark", yaxis=dict(range=[0, 105]), margin=dict(l=30, r=20, t=10, b=30))

    if alarm == 2:
        b_style = {"backgroundColor": "#c62828", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px"}
        b_text = f"🚨 RED ALERT DP2! Ryzyko: {risk_pct}% | UKC: {ukc:.2f} m | Natychmiast przerwij operację i odejdź na głębszą wodę!"
    elif alarm == 1:
        b_style = {"backgroundColor": "#ef6c00", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px"}
        b_text = f"⚠️ ADVISORY DP2 (Status Zdegradowany) | Redundancja: {redundancy}% | Ryzyko: {risk_pct}% | UKC: {ukc:.2f} m"
    else:
        b_style = {"backgroundColor": "#2e7d32", "color": "#fff", "padding": "15px", "borderRadius": "8px", "marginBottom": "20px"}
        b_text = f"✅ STATUS DP2: ZIELONY | Pełna zdolność utrzymania pozycji | Ryzyko: {risk_pct}%"

    kpi1 = [html.Div("RYZYKO DP2", style={"color": "#8b9db5", "fontSize": "12px"}), html.H2(f"{risk_pct}%", style={"color": "#ef5350" if risk_pct >= 70 else "#ffb74d", "margin": "5px 0"})]
    kpi2 = [html.Div("ZAPAS WODY (UKC)", style={"color": "#8b9db5", "fontSize": "12px"}), html.H2(f"{ukc:.2f} m", style={"color": "#ef5350" if ukc < 1.2 else "#4fc3f7", "margin": "5px 0"})]
    kpi3 = [html.Div("WIATR / FALA Hs", style={"color": "#8b9db5", "fontSize": "12px"}), html.H2(f"{wind_spd} m/s | {wave_hs} m", style={"color": "#e6edf3", "margin": "5px 0"})]
    kpi4 = [html.Div("POZYCJA EKF / KURS", style={"color": "#8b9db5", "fontSize": "12px"}), html.H2(f"({x:.1f}, {y:.1f}m) | {hdg}°", style={"color": "#66bb6a", "margin": "5px 0"})]

    return fig_dp, fig_bars, b_text, b_style, kpi1, kpi2, kpi3, kpi4


if __name__ == "__main__":
    app.run(debug=False, port=8050)
