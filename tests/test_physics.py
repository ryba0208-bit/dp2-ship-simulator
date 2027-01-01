"""Testy jednostkowe modelu fizycznego (dp2.physics)."""

import math

import pytest

from dp2 import config, physics


def test_deep_water_has_no_shallow_effect():
    sw = physics.shallow_water_factors(12.0, config.DRAFT)
    assert sw.is_shallow is False
    assert sw.mass_factor == 1.0
    assert sw.damping_factor == 1.0
    assert sw.thruster_eff == 1.0


def test_shallow_water_raises_mass_and_damping_and_reduces_thrust():
    deep = physics.shallow_water_factors(12.0, config.DRAFT)
    shallow = physics.shallow_water_factors(5.5, config.DRAFT)
    assert shallow.is_shallow is True
    assert shallow.mass_factor > deep.mass_factor
    assert shallow.damping_factor > deep.damping_factor
    assert 0.65 <= shallow.thruster_eff < 1.0
    assert shallow.h_over_T == pytest.approx(5.5 / 4.5)


def test_thruster_efficiency_floor_is_65_percent():
    sw = physics.shallow_water_factors(config.DRAFT + 0.2, config.DRAFT)
    assert sw.thruster_eff == pytest.approx(0.65)


def test_wave_drift_scales_with_hs_squared():
    calm = physics.environment_loads(wind_spd=0.0, wind_dir=0.0, wave_hs=1.0, heading=0.0)
    storm = physics.environment_loads(wind_spd=0.0, wind_dir=0.0, wave_hs=3.0, heading=0.0)
    assert calm.f_wave_drift == pytest.approx(18.0)
    assert storm.f_wave_drift == pytest.approx(18.0 * 9)
    # Wiatr i fala z kierunku 0° (północ) spychają statek na -X
    assert calm.fx_wave == pytest.approx(-18.0)
    assert calm.fy_wave == pytest.approx(0.0)


def test_wind_force_and_yaw_moment():
    loads = physics.environment_loads(wind_spd=10.0, wind_dir=math.pi / 2, wave_hs=0.0, heading=0.0)
    assert loads.f_wind == pytest.approx(70.0)
    assert loads.fx_wind == pytest.approx(0.0, abs=1e-9)
    assert loads.fy_wind == pytest.approx(-70.0)
    assert abs(loads.mz_env) == pytest.approx(0.18 * 70.0, rel=1e-6)


def test_wave_oscillation_is_zero_without_waves():
    assert physics.wave_oscillation(12.34, 0.0) == (0.0, 0.0)


def test_squat_grows_with_speed_and_waves():
    slow = physics.compute_ukc(speed_total=0.0, water_depth=12.0, wave_hs=0.0)
    fast = physics.compute_ukc(speed_total=4.0, water_depth=12.0, wave_hs=0.0)
    waves = physics.compute_ukc(speed_total=0.0, water_depth=12.0, wave_hs=2.0)
    assert slow[0] == pytest.approx(7.5)
    assert fast[1] > slow[1] and fast[0] < slow[0]
    assert waves[1] == pytest.approx(0.5)
    assert waves[0] == pytest.approx(7.0)


def test_ukc_never_negative():
    ukc, _ = physics.compute_ukc(speed_total=10.0, water_depth=5.0, wave_hs=4.0)
    assert ukc == 0.0


def test_risk_ok_in_benign_conditions():
    r = physics.assess_risk(
        fx_env=5.0, fy_env=5.0, thrusters_ok=[1, 1, 1, 1],
        max_thrust_per_unit=110.0, redundancy_cap=1.0,
        pos_error=0.2, ukc=7.0, squat=0.1, water_depth=12.0,
    )
    assert r.alarm_level == 0
    assert r.risk_pct < 10
    assert r.wcf_thrust == pytest.approx(3 * 110.0)


def test_risk_advisory_on_redundancy_limit():
    r = physics.assess_risk(
        fx_env=5.0, fy_env=5.0, thrusters_ok=[1, 1, 1, 1],
        max_thrust_per_unit=110.0, redundancy_cap=0.80,
        pos_error=0.2, ukc=7.0, squat=0.1, water_depth=12.0,
    )
    assert r.alarm_level == 1
    assert r.risk_redundancy == pytest.approx(10.0)


def test_risk_red_alert_in_storm_with_failed_thruster_and_shallow_water():
    loads = physics.environment_loads(wind_spd=20.0, wind_dir=math.radians(290), wave_hs=3.5, heading=0.0)
    ukc, squat = physics.compute_ukc(speed_total=0.8, water_depth=5.5, wave_hs=3.5)
    sw = physics.shallow_water_factors(5.5, config.DRAFT)
    r = physics.assess_risk(
        fx_env=loads.fx_wind + loads.fx_wave,
        fy_env=loads.fy_wind + loads.fy_wave,
        thrusters_ok=[0, 1, 1, 1],
        max_thrust_per_unit=config.MAX_THRUST * 0.8 * sw.thruster_eff,
        redundancy_cap=0.8,
        pos_error=1.0,
        ukc=ukc,
        squat=squat,
        water_depth=5.5,
    )
    assert r.ukc < 1.0
    assert r.alarm_level == 2
    assert r.risk_pct == 100
    assert r.risk_thrust == 60.0
    assert r.risk_ukc == 35.0
