"""Testy jednostkowe EKF (dp2.ekf)."""

import math

import numpy as np

from dp2.ekf import ExtendedKalmanFilterDP


def test_initial_state_is_zero():
    ekf = ExtendedKalmanFilterDP()
    assert np.allclose(ekf.x_hat, np.zeros(6))
    assert ekf.P.shape == (6, 6)


def test_measurement_update_moves_state_toward_measurement():
    ekf = ExtendedKalmanFilterDP()
    ekf.update(np.array([5.0, -3.0, 1.0]))
    assert 0.0 < ekf.x_hat[0] < 5.0
    assert -3.0 < ekf.x_hat[1] < 0.0


def test_heading_residual_is_wrapped_to_minus_pi_pi():
    ekf = ExtendedKalmanFilterDP()
    ekf.x_hat[2] = math.radians(1.0)  # ~0.0175 rad
    ekf.update(np.array([0.0, 0.0, 2 * math.pi - 0.01]))
    # Różnica kursów 0.01 rad wokół 2π nie może "obrócić" filtru o pełne koło
    assert ekf.x_hat[2] < 0.1 or ekf.x_hat[2] > 2 * math.pi - 0.1


def test_predict_integrates_velocity_and_acceleration():
    ekf = ExtendedKalmanFilterDP()
    for _ in range(10):
        ekf.predict((0.1, 0.0, 0.0), 0.1)
    # v = a * t = 0.1 m/s^2 * 1 s = 0.1 m/s, x = suma v*dt (Euler) = 0.045 m
    assert abs(ekf.x_hat[3] - 0.1) < 1e-6
    assert abs(ekf.x_hat[0] - 0.045) < 1e-6


def test_filter_smooths_noisy_measurements():
    rng = np.random.default_rng(0)
    ekf = ExtendedKalmanFilterDP()
    raw, est = [], []
    for k in range(60):
        z = np.array([rng.normal(0, 1.5), rng.normal(0, 1.5), 0.0])
        ekf.predict((0.0, 0.0, 0.0), 0.1)
        ekf.update(z)
        raw.append(z[0])
        est.append(ekf.x_hat[0])
    assert np.var(est) < np.var(raw)
    assert abs(np.mean(est)) < 1.0
