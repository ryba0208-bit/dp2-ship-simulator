"""Rozszerzony Filtr Kalmana (EKF) separujący ruch LF od fal WF i szumu GNSS."""

import math

import numpy as np


class ExtendedKalmanFilterDP:
    """EKF dla stanu [x, y, psi, vx, vy, r] z pomiarem [x, y, psi].

    Filtr wygładza szum GNSS/żyroskopu oraz wysokoczęstotliwościowe kołysanie
    na fali (Wave Frequency), dzięki czemu regulator nie moduluje ciągu
    pędników na każdej fali (brak tzw. thruster modulation).
    """

    def __init__(self):
        # Stan estymowany: [x, y, psi, vx, vy, r]
        self.x_hat = np.zeros(6)
        self.P = np.eye(6) * 1.0
        self.Q = np.diag([0.05, 0.05, 0.005, 0.2, 0.2, 0.02])
        self.R = np.diag([1.8, 1.8, 0.05])

    def predict(self, u_acc, dt):
        """Predykcja stanu na podstawie przyspieszeń (ax, ay, ar)."""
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
        """Korekta stanu pomiarem [x_gps, y_gps, psi_gyro]."""
        H = np.zeros((3, 6))
        H[0, 0] = 1.0
        H[1, 1] = 1.0
        H[2, 2] = 1.0

        y_res = z_meas - H @ self.x_hat
        y_res[2] = (y_res[2] + math.pi) % (2 * math.pi) - math.pi

        S = H @ self.P @ H.T + self.R
        K = self.P @ H.T @ np.linalg.inv(S)

        self.x_hat = self.x_hat + K @ y_res
        self.x_hat[2] %= 2 * math.pi
        self.P = (np.eye(6) - K @ H) @ self.P
        return self.x_hat
