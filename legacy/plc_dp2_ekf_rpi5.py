import asyncio
import math
import numpy as np
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
from pymodbus.server import StartAsyncTcpServer

MODBUS_PORT = 5020
DT = 0.1  # Cykl PLC [s]

# Parametry statku (jednostka offshore / hydrograficzna na Bałtyk)
MASS_DEEP = 4500.0
INERTIA_DEEP = 75000.0
DRAFT = 4.5       # Zanurzenie statku [m]
MAX_THRUST = 110.0 # Maksymalny ciąg pojedynczego pędnika [kN]


class ExtendedKalmanFilterDP:
    """Rozszerzony Filtr Kalmana (EKF) separujący ruch wolnozmienny (LF) od fal (WF) i szumu GNSS."""
    def __init__(self):
        # Stan estymowany: [x, y, psi, vx, vy, r]
        self.x_hat = np.zeros(6)
        self.P = np.eye(6) * 1.0
        self.Q = np.diag([0.05, 0.05, 0.005, 0.2, 0.2, 0.02])
        self.R = np.diag([1.8, 1.8, 0.05])

    def predict(self, u_acc, dt):
        x, y, psi, vx, vy, r = self.x_hat
        ax, ay, ar = u_acc

        x_new = x + vx * dt
        y_new = y + vy * dt
        psi_new = (psi + r * dt) % (2 * math.pi)
        vx_new = vx + ax * dt
        vy_new = vy + ay * dt
        r_new = r + ar * dt

        self.x_hat = np.array([x_new, y_new, psi_new, vx_new, vy_new, r_new])

        F = np.eye(6)
        F[0, 3] = dt
        F[1, 4] = dt
        F[2, 5] = dt

        self.P = F @ self.P @ F.T + self.Q * dt

    def update(self, z_meas):
        H = np.zeros((3, 6))
        H[0, 0] = 1.0
        H[1, 1] = 1.0
        H[2, 2] = 1.0

        y_res = z_meas - H @ self.x_hat
        y_res[2] = (y_res[2] + math.pi) % (2 * math.pi) - math.pi

        S = H @ self.P @ H.T + self.R
        K = self.P @ H.T @ np.linalg.inv(S)

        self.x_hat = self.x_hat + K @ y_res
        self.x_hat[2] %= (2 * math.pi)
        self.P = (np.eye(6) - K @ H) @ self.P
        return self.x_hat


class DP2FullSimulationPLC:
    def __init__(self, context):
        self.context = context
        self.store = self.context[0]
        self.ekf = ExtendedKalmanFilterDP()

        self.true_state = np.zeros(6)
        self.integral_err = np.zeros(3)
        self.sim_time = 0.0

        # Inicjalizacja 23 rejestrów HR (0..22)
        init_vals = [
            10000, 10000, 0, 0,   # 0..3: X_ekf, Y_ekf, HDG_ekf, SET_HDG
            100, 45,              # 4..5: WIND_SPD (10.0 m/s), WIND_DIR (45 deg)
            100, 1, 0,            # 6..8: REDUNDANCY (100%), DP_ACTIVE (1), ALARM (0)
            0, 0, 0, 0,           # 9..12: Obciążenie T1..T4 [%]
            1, 1, 1, 1,           # 13..16: Sprawność T1..T4 (1=OK)
            1,                    # 17: SPEED_FACTOR (1x)
            15,                   # 18: WAVE_HS (1.5 m)
            120,                  # 19: WATER_DEPTH (12.0 m)
            750,                  # 20: UKC (7.50 m)
            15,                   # 21: RISK_PCT (15%)
            10000                 # 22: RAW_GPS_X
        ]
        self.store.setValues(3, 0, init_vals)

    def step(self):
        regs = self.store.getValues(3, 0, count=23)

        set_hdg = math.radians(regs[3] / 10.0)
        wind_spd = regs[4] / 10.0
        wind_dir = math.radians(regs[5])
        redundancy_cap = regs[6] / 100.0
        dp_active = regs[7] == 1
        thrusters_ok = regs[13:17]
        speed_factor = max(1, regs[17])
        wave_hs = regs[18] / 10.0
        water_depth = max(DRAFT + 0.2, regs[19] / 10.0)

        dt_sim = DT * speed_factor
        self.sim_time += dt_sim

        # 1. Efekt płytkiej wody (Shallow Water Effect)
        h_over_T = water_depth / DRAFT
        if h_over_T < 2.5:
            shallow_mass_factor = 1.0 + 0.6 / max(0.2, (h_over_T - 0.9))
            shallow_damping_factor = 1.0 + 1.2 / max(0.2, (h_over_T - 0.9))
            thruster_shallow_eff = max(0.65, 1.0 - 0.25 * (2.5 - h_over_T))
        else:
            shallow_mass_factor = 1.0
            shallow_damping_factor = 1.0
            thruster_shallow_eff = 1.0

        eff_mass = MASS_DEEP * shallow_mass_factor
        eff_inertia = INERTIA_DEEP * shallow_mass_factor
        damping_xy = 130.0 * shallow_damping_factor
        damping_yaw = 1600.0 * shallow_damping_factor

        # 2. Model fal morskich (Dryf 2. rzędu + oscylacje WF) i wiatru
        f_wave_drift = 18.0 * (wave_hs ** 2)
        fx_wave_lf = -f_wave_drift * math.cos(wind_dir)
        fy_wave_lf = -f_wave_drift * math.sin(wind_dir)

        f_wind = 0.7 * (wind_spd ** 2)
        fx_wind = -f_wind * math.cos(wind_dir)
        fy_wind = -f_wind * math.sin(wind_dir)
        mz_env = 0.18 * (f_wind + f_wave_drift) * math.sin(wind_dir - self.true_state[2])

        # 3. Logika PLC: EKF + Regulator PID
        wave_wf_x = 0.45 * wave_hs * math.sin(0.85 * self.sim_time) + 0.2 * wave_hs * math.cos(1.3 * self.sim_time)
        wave_wf_y = 0.45 * wave_hs * math.cos(0.80 * self.sim_time)
        raw_gps_x = self.true_state[0] + wave_wf_x + np.random.normal(0, 0.15)
        raw_gps_y = self.true_state[1] + wave_wf_y + np.random.normal(0, 0.15)
        raw_gyro = (self.true_state[2] + 0.02 * wave_hs * math.sin(0.9 * self.sim_time) + np.random.normal(0, 0.005)) % (2 * math.pi)

        est_state = self.ekf.update(np.array([raw_gps_x, raw_gps_y, raw_gyro]))
        x_est, y_est, hdg_est, vx_est, vy_est, r_est = est_state

        fx_req, fy_req, mz_req = 0.0, 0.0, 0.0
        if dp_active:
            err_x = 0.0 - x_est
            err_y = 0.0 - y_est
            err_hdg = (set_hdg - hdg_est + math.pi) % (2 * math.pi) - math.pi

            self.integral_err += np.array([err_x, err_y, err_hdg]) * dt_sim
            self.integral_err = np.clip(self.integral_err, -60.0, 60.0)

            kp_xy, ki_xy, kd_xy = 50.0, 1.8, 210.0 * math.sqrt(shallow_mass_factor)
            kp_psi, ki_psi, kd_psi = 650.0, 12.0, 2400.0

            fx_req = kp_xy * err_x + ki_xy * self.integral_err[0] - kd_xy * vx_est
            fy_req = kp_xy * err_y + ki_xy * self.integral_err[1] - kd_xy * vy_est
            mz_req = kp_psi * err_hdg + ki_psi * self.integral_err[2] - kd_psi * r_est

        # 4. Alokacja ciągu (z limitem redundancji np. 80% i stratami na płytkiej wodzie)
        max_avail_per_unit = MAX_THRUST * redundancy_cap * thruster_shallow_eff

        t_cmd = np.array([
            0.5 * fy_req + 0.25 * mz_req,
            0.5 * fy_req - 0.25 * mz_req,
            0.5 * fx_req + 0.25 * mz_req,
            0.5 * fx_req - 0.25 * mz_req
        ])

        t_actual = np.zeros(4)
        t_pct = [0, 0, 0, 0]
        for i in range(4):
            if thrusters_ok[i] == 1:
                t_actual[i] = np.clip(t_cmd[i], -max_avail_per_unit, max_avail_per_unit)
                t_pct[i] = int(min(100, abs(t_actual[i]) / MAX_THRUST * 100))
            else:
                t_actual[i] = 0.0
                t_pct[i] = 0

        fx_thr = t_actual[2] + t_actual[3]
        fy_thr = t_actual[0] + t_actual[1]
        mz_thr = (t_actual[0] - t_actual[1]) + (t_actual[2] - t_actual[3])

        # 5. Całkowanie równań ruchu 3-DOF i predykcja EKF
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

        # 6. Analiza Konsekwencji i Ryzyka DP2 (WCF + Squat / UKC)
        speed_total = math.hypot(vx, vy)
        squat = 0.15 * (speed_total ** 2) / max(0.5, h_over_T - 0.8) + 0.25 * wave_hs
        ukc = max(0.0, water_depth - DRAFT - squat)

        active_thrusters = sum(thrusters_ok)
        wcf_thrust = max(0, active_thrusters - 1) * max_avail_per_unit
        env_force_total = math.hypot(fx_wind + fx_wave_lf, fy_wind + fy_wave_lf)
        thrust_ratio = env_force_total / max(1.0, wcf_thrust)

        pos_error = math.hypot(x_est, y_est)
        risk_thrust = min(60.0, thrust_ratio * 45.0)
        risk_ukc = 35.0 if ukc < 1.2 else (15.0 if ukc < 2.0 else 0.0)
        risk_pos = min(30.0, pos_error * 4.0)
        risk_redundancy = (1.0 - redundancy_cap) * 50.0

        total_risk_pct = int(min(100, risk_thrust + risk_ukc + risk_pos + risk_redundancy))

        if total_risk_pct >= 70 or ukc < 1.0 or pos_error > 6.0:
            alarm_level = 2  # RED ALERT
        elif total_risk_pct >= 45 or ukc < 1.8 or pos_error > 3.0 or redundancy_cap <= 0.80:
            alarm_level = 1  # ADVISORY
        else:
            alarm_level = 0  # OK

        # 7. Zapis do rejestrów Modbus
        reg_x = int(np.clip(round(x_est * 10 + 10000), 0, 65535))
        reg_y = int(np.clip(round(y_est * 10 + 10000), 0, 65535))
        reg_hdg = int(round(math.degrees(hdg_est) * 10)) % 3600
        reg_raw_x = int(np.clip(round(raw_gps_x * 10 + 10000), 0, 65535))
        reg_ukc = int(np.clip(round(ukc * 100), 0, 65535))

        self.store.setValues(3, 0, [reg_x, reg_y, reg_hdg])
        self.store.setValues(3, 8, [alarm_level] + t_pct)
        self.store.setValues(3, 20, [reg_ukc, total_risk_pct, reg_raw_x])


async def plc_loop(controller):
    print("PLC DP2 (EKF + Fale + Płytka Woda) uruchomione...")
    while True:
        controller.step()
        await asyncio.sleep(DT)


async def main():
    store = ModbusSlaveContext(hr=ModbusSequentialDataBlock(0, [0] * 30))
    context = ModbusServerContext(slaves=store, single=True)
    controller = DP2FullSimulationPLC(context)

    print(f"Serwer Modbus TCP aktywny na porcie {MODBUS_PORT}...")
    await asyncio.gather(
        StartAsyncTcpServer(context=context, address=("0.0.0.0", MODBUS_PORT)),
        plc_loop(controller)
    )


if __name__ == "__main__":
    asyncio.run(main())
