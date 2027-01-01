"""Sterownik PLC statku DP2: EKF + PID + alokacja ciągu + analiza ryzyka.

Rdzeń symulacji jest niezależny od Modbus – operuje na liście 24 rejestrów
(``self.regs``). Dzięki temu ten sam kod działa:
  * na serwerze Modbus TCP (``dp2.modbus_server``) w kontenerze / Codespace,
  * w testach jednostkowych bez otwierania gniazd sieciowych.
"""

import math

import numpy as np

from . import config
from .ekf import ExtendedKalmanFilterDP
from . import physics


def default_registers():
    """Wartości początkowe rejestrów HR 0..23 (stan: DP aktywne, głęboka woda)."""
    regs = [0] * config.REG_COUNT
    regs[config.REG_X] = 10000          # 0.0 m
    regs[config.REG_Y] = 10000          # 0.0 m
    regs[config.REG_HDG] = 0            # 0.0 deg
    regs[config.REG_SET_HDG] = 0        # 0.0 deg
    regs[config.REG_WIND_SPD] = 100     # 10.0 m/s
    regs[config.REG_WIND_DIR] = 45      # 45 deg
    regs[config.REG_REDUNDANCY] = 100   # 100 %
    regs[config.REG_DP_ACTIVE] = 1      # Auto DP2
    regs[config.REG_ALARM] = 0
    for i in range(4):
        regs[config.REG_T1_LOAD + i] = 0
        regs[config.REG_T1_OK + i] = 1
    regs[config.REG_SPEED_FACTOR] = 1   # 1x
    regs[config.REG_WAVE_HS] = 15       # 1.5 m
    regs[config.REG_WATER_DEPTH] = 120  # 12.0 m
    regs[config.REG_UKC] = 750          # 7.50 m
    regs[config.REG_RISK] = 15          # 15 %
    regs[config.REG_RAW_GPS_X] = 10000  # 0.0 m
    regs[config.REG_RAW_GPS_Y] = 10000  # 0.0 m
    return regs


def decode_registers(regs):
    """Dekoduje listę rejestrów HR 0..23 na czytelny słownik (HMI / testy)."""
    return {
        "x": (regs[config.REG_X] - 10000) / 10.0,
        "y": (regs[config.REG_Y] - 10000) / 10.0,
        "heading_deg": regs[config.REG_HDG] / 10.0,
        "set_heading_deg": regs[config.REG_SET_HDG] / 10.0,
        "wind_spd": regs[config.REG_WIND_SPD] / 10.0,
        "wind_dir_deg": regs[config.REG_WIND_DIR],
        "redundancy_pct": regs[config.REG_REDUNDANCY],
        "dp_active": bool(regs[config.REG_DP_ACTIVE]),
        "alarm_level": regs[config.REG_ALARM],
        "thruster_loads_pct": list(regs[config.REG_T1_LOAD:config.REG_T1_LOAD + 4]),
        "thrusters_ok": list(regs[config.REG_T1_OK:config.REG_T1_OK + 4]),
        "speed_factor": regs[config.REG_SPEED_FACTOR],
        "wave_hs": regs[config.REG_WAVE_HS] / 10.0,
        "water_depth": regs[config.REG_WATER_DEPTH] / 10.0,
        "ukc": regs[config.REG_UKC] / 100.0,
        "risk_pct": regs[config.REG_RISK],
        "raw_gps_x": (regs[config.REG_RAW_GPS_X] - 10000) / 10.0,
        "raw_gps_y": (regs[config.REG_RAW_GPS_Y] - 10000) / 10.0,
    }


class DP2Controller:
    """Symulacja statku DP2 – odpowiednik ``DP2FullSimulationPLC`` z RPi 5.

    ``step()`` wykonuje jeden cykl PLC (domyślnie 0.1 s czasu rzeczywistego;
    rejestr HR 17 pozwala przyspieszyć czas symulacji 10x).
    """

    def __init__(self, seed=None):
        self.ekf = ExtendedKalmanFilterDP()
        self.true_state = np.zeros(6)   # [x, y, psi, vx, vy, r] – stan prawdziwy
        self.integral_err = np.zeros(3)
        self.sim_time = 0.0
        self.regs = default_registers()
        self.rng = np.random.default_rng(seed)
        self.last = {}                  # diagnostyka ostatniego kroku

    # --- Most Modbus: odczyt wejść / zapis wyjść ---------------------------------
    def apply_inputs(self, regs):
        """Wczytuje pełną listę rejestrów (np. z serwera Modbus) do sterownika."""
        self.regs = list(regs[: config.REG_COUNT])
        if len(self.regs) < config.REG_COUNT:
            self.regs += [0] * (config.REG_COUNT - len(self.regs))

    def output_blocks(self):
        """Bloki rejestrów należące do PLC (do zapisu w serwerze Modbus)."""
        out = []
        for start, count in config.PLC_OUTPUT_BLOCKS:
            out.append((start, self.regs[start:start + count]))
        return out

    # --- Główny cykl PLC ----------------------------------------------------------
    def step(self):
        regs = self.regs

        set_hdg = math.radians(regs[config.REG_SET_HDG] / 10.0)
        wind_spd = regs[config.REG_WIND_SPD] / 10.0
        wind_dir = math.radians(regs[config.REG_WIND_DIR])
        redundancy_cap = regs[config.REG_REDUNDANCY] / 100.0
        dp_active = regs[config.REG_DP_ACTIVE] == 1
        thrusters_ok = list(regs[config.REG_T1_OK: config.REG_T1_OK + 4])
        speed_factor = max(1, regs[config.REG_SPEED_FACTOR])
        wave_hs = regs[config.REG_WAVE_HS] / 10.0
        water_depth = max(config.DRAFT + 0.2, regs[config.REG_WATER_DEPTH] / 10.0)

        dt_sim = config.DT * speed_factor
        self.sim_time += dt_sim

        # 1. Efekt płytkiej wody (Shallow Water Effect)
        sw = physics.shallow_water_factors(water_depth, config.DRAFT)
        eff_mass = config.MASS_DEEP * sw.mass_factor
        eff_inertia = config.INERTIA_DEEP * sw.mass_factor
        damping_xy = 130.0 * sw.damping_factor
        damping_yaw = 1600.0 * sw.damping_factor

        # 2. Model fal morskich (dryf 2. rzędu + oscylacje WF) i wiatru
        env = physics.environment_loads(wind_spd, wind_dir, wave_hs, self.true_state[2])
        fx_wave_lf, fy_wave_lf = env.fx_wave, env.fy_wave
        fx_wind, fy_wind = env.fx_wind, env.fy_wind
        mz_env = env.mz_env

        # 3. Pomiary: surowy GPS (fala WF + szum) i żyroskop; korekta EKF
        wave_wf_x, wave_wf_y = physics.wave_oscillation(self.sim_time, wave_hs)
        raw_gps_x = self.true_state[0] + wave_wf_x + self.rng.normal(0, 0.15)
        raw_gps_y = self.true_state[1] + wave_wf_y + self.rng.normal(0, 0.15)
        raw_gyro = (
            self.true_state[2]
            + 0.02 * wave_hs * math.sin(0.9 * self.sim_time)
            + self.rng.normal(0, 0.005)
        ) % (2 * math.pi)

        est_state = self.ekf.update(np.array([raw_gps_x, raw_gps_y, raw_gyro]))
        x_est, y_est, hdg_est, vx_est, vy_est, r_est = est_state

        # 4. Regulator PID (pozycja i kurs)
        fx_req, fy_req, mz_req = 0.0, 0.0, 0.0
        if dp_active:
            err_x = 0.0 - x_est
            err_y = 0.0 - y_est
            err_hdg = (set_hdg - hdg_est + math.pi) % (2 * math.pi) - math.pi

            self.integral_err += np.array([err_x, err_y, err_hdg]) * dt_sim
            self.integral_err = np.clip(self.integral_err, -60.0, 60.0)

            kp_xy, ki_xy = 50.0, 1.8
            kd_xy = 210.0 * math.sqrt(sw.mass_factor)
            kp_psi, ki_psi, kd_psi = 650.0, 12.0, 2400.0

            fx_req = kp_xy * err_x + ki_xy * self.integral_err[0] - kd_xy * vx_est
            fy_req = kp_xy * err_y + ki_xy * self.integral_err[1] - kd_xy * vy_est
            mz_req = kp_psi * err_hdg + ki_psi * self.integral_err[2] - kd_psi * r_est

        # 5. Alokacja ciągu (limit redundancji + straty na płytkiej wodzie)
        max_avail_per_unit = config.MAX_THRUST * redundancy_cap * sw.thruster_eff

        t_cmd = np.array([
            0.5 * fy_req + 0.25 * mz_req,
            0.5 * fy_req - 0.25 * mz_req,
            0.5 * fx_req + 0.25 * mz_req,
            0.5 * fx_req - 0.25 * mz_req,
        ])

        t_actual = np.zeros(4)
        t_pct = [0, 0, 0, 0]
        for i in range(4):
            if thrusters_ok[i] == 1:
                t_actual[i] = np.clip(t_cmd[i], -max_avail_per_unit, max_avail_per_unit)
                t_pct[i] = int(min(100, abs(t_actual[i]) / config.MAX_THRUST * 100))
            else:
                t_actual[i] = 0.0
                t_pct[i] = 0

        fx_thr = t_actual[2] + t_actual[3]
        fy_thr = t_actual[0] + t_actual[1]
        mz_thr = (t_actual[0] - t_actual[1]) + (t_actual[2] - t_actual[3])

        # 6. Całkowanie równań ruchu 3-DOF i predykcja EKF
        x, y, hdg, vx, vy, r = self.true_state
        ax = (fx_thr + fx_wind + fx_wave_lf - damping_xy * vx) / eff_mass
        ay = (fy_thr + fy_wind + fy_wave_lf - damping_xy * vy) / eff_mass
        ar = (mz_thr + mz_env - damping_yaw * r) / eff_inertia

        vx += ax * dt_sim
        vy += ay * dt_sim
        r += ar * dt_sim
        x += vx * dt_sim
        y += vy * dt_sim
        hdg = (hdg + r * dt_sim) % (2 * math.pi)
        self.true_state = np.array([x, y, hdg, vx, vy, r])

        self.ekf.predict((fx_thr / eff_mass, fy_thr / eff_mass, mz_thr / eff_inertia), dt_sim)

        # 7. Analiza konsekwencji i ryzyka DP2 (WCF + Squat/UKC + Watch Circles)
        speed_total = math.hypot(vx, vy)
        ukc, squat = physics.compute_ukc(speed_total, water_depth, config.DRAFT, wave_hs)
        pos_error = math.hypot(x_est, y_est)

        risk = physics.assess_risk(
            fx_env=fx_wind + fx_wave_lf,
            fy_env=fy_wind + fy_wave_lf,
            thrusters_ok=thrusters_ok,
            max_thrust_per_unit=max_avail_per_unit,
            redundancy_cap=redundancy_cap,
            pos_error=pos_error,
            ukc=ukc,
            squat=squat,
            water_depth=water_depth,
            draft=config.DRAFT,
        )

        # 8. Zapis wyników do rejestrów (tylko bloki należące do PLC)
        reg_x = int(np.clip(round(x_est * 10 + 10000), 0, 65535))
        reg_y = int(np.clip(round(y_est * 10 + 10000), 0, 65535))
        reg_hdg = int(round(math.degrees(hdg_est) * 10)) % 3600
        reg_raw_x = int(np.clip(round(raw_gps_x * 10 + 10000), 0, 65535))
        reg_raw_y = int(np.clip(round(raw_gps_y * 10 + 10000), 0, 65535))
        reg_ukc = int(np.clip(round(ukc * 100), 0, 65535))

        regs[config.REG_X] = reg_x
        regs[config.REG_Y] = reg_y
        regs[config.REG_HDG] = reg_hdg
        regs[config.REG_ALARM] = risk.alarm_level
        for i in range(4):
            regs[config.REG_T1_LOAD + i] = t_pct[i]
        regs[config.REG_UKC] = reg_ukc
        regs[config.REG_RISK] = risk.risk_pct
        regs[config.REG_RAW_GPS_X] = reg_raw_x
        regs[config.REG_RAW_GPS_Y] = reg_raw_y

        self.last = {
            "sim_time": self.sim_time,
            "true_state": self.true_state.copy(),
            "est_state": est_state.copy(),
            "raw_gps": (raw_gps_x, raw_gps_y),
            "shallow_water": sw,
            "stability": {"mass_factor": sw.mass_factor, "thrust_eff": sw.thruster_eff},
            "risk": risk,
            "thrust_pct": t_pct,
            "registry": decode_registers(regs),
        }
        return self.last

    def snapshot(self):
        """Skrót diagnostyczny (bez rejestrów) – używany w testach."""
        return decode_registers(self.regs)
