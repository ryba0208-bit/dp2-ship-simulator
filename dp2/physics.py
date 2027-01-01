"""Model fizyczny: płytka woda, fale, wiatr, Squat/UKC oraz analiza ryzyka DP2."""

import math
from dataclasses import dataclass, field

from . import config

WAVE_DRIFT_COEFF = 18.0  # Dryf 2. rzędu: F_drift = 18 * Hs^2 [kN]
WIND_COEFF = 0.7         # Parcie wiatru: F_wind = 0.7 * V^2 [kN]
YAW_ENV_COEFF = 0.18     # Moment od wiatru i fali


@dataclass(frozen=True)
class ShallowWater:
    """Współczynniki efektu płytkiej wody dla danego h/T."""

    h_over_T: float
    mass_factor: float
    damping_factor: float
    thruster_eff: float
    is_shallow: bool


@dataclass(frozen=True)
class EnvironmentLoads:
    """Obciążenia środowiskowe (LF – Low Frequency) działające na kadłub."""

    fx_wind: float
    fy_wind: float
    fx_wave: float
    fy_wave: float
    mz_env: float
    f_wind: float
    f_wave_drift: float


@dataclass(frozen=True)
class RiskAssessment:
    """Wynik analizy konsekwencji DP2."""

    risk_pct: int
    alarm_level: int  # 0 = zielony, 1 = żółty (ADVISORY), 2 = czerwony (RED ALERT)
    pos_error: float
    ukc: float
    squat: float
    risk_thrust: float
    risk_ukc: float
    risk_pos: float
    risk_redundancy: float
    wcf_thrust: float
    components: dict = field(default_factory=dict)


def shallow_water_factors(water_depth, draft=config.DRAFT) -> ShallowWater:
    """Efekt płytkiej wody: rośnie masa dodana i tłumienie, spada ciąg pędników.

    Dla h/T < 2.5 uruchamia się model płytkiej wody (zasysanie dna, fala
    dziobowa). Poniżej progu efektywność pędników spada maksymalnie do 65%.
    """
    h_over_T = water_depth / draft
    if h_over_T < 2.5:
        mass_factor = 1.0 + 0.6 / max(0.2, (h_over_T - 0.9))
        damping_factor = 1.0 + 1.2 / max(0.2, (h_over_T - 0.9))
        thruster_eff = max(0.65, 1.0 - 0.25 * (2.5 - h_over_T))
        return ShallowWater(h_over_T, mass_factor, damping_factor, thruster_eff, True)
    return ShallowWater(h_over_T, 1.0, 1.0, 1.0, False)


def environment_loads(wind_spd, wind_dir, wave_hs, heading) -> EnvironmentLoads:
    """Siły wiatru i dryfu falowego (LF) oraz moment od środowiska."""
    f_wave_drift = WAVE_DRIFT_COEFF * (wave_hs ** 2)
    fx_wave = -f_wave_drift * math.cos(wind_dir)
    fy_wave = -f_wave_drift * math.sin(wind_dir)

    f_wind = WIND_COEFF * (wind_spd ** 2)
    fx_wind = -f_wind * math.cos(wind_dir)
    fy_wind = -f_wind * math.sin(wind_dir)

    mz_env = YAW_ENV_COEFF * (f_wind + f_wave_drift) * math.sin(wind_dir - heading)
    return EnvironmentLoads(fx_wind, fy_wind, fx_wave, fy_wave, mz_env, f_wind, f_wave_drift)


def wave_oscillation(sim_time, wave_hs):
    """Wysokoczęstotliwościowe (WF) kołysanie widoczne w surowym GPS."""
    wx = 0.45 * wave_hs * math.sin(0.85 * sim_time) + 0.2 * wave_hs * math.cos(1.3 * sim_time)
    wy = 0.45 * wave_hs * math.cos(0.80 * sim_time)
    return wx, wy


def compute_squat(speed_total, water_depth, draft=config.DRAFT, wave_hs=0.0):
    """Osiadanie statku (Squat) podczas ruchu i falowania [m]."""
    h_over_T = water_depth / draft
    return 0.15 * (speed_total ** 2) / max(0.5, h_over_T - 0.8) + 0.25 * wave_hs


def compute_ukc(speed_total, water_depth, draft=config.DRAFT, wave_hs=0.0):
    """Zapas wody pod stępką (Under Keel Clearance) [m]."""
    squat = compute_squat(speed_total, water_depth, draft, wave_hs)
    return max(0.0, water_depth - draft - squat), squat


def assess_risk(
    *,
    fx_env,
    fy_env,
    thrusters_ok,
    max_thrust_per_unit,
    redundancy_cap,
    pos_error,
    ukc,
    squat,
    water_depth,
    draft=config.DRAFT,
):
    """Analiza konsekwencji DP2: WCF (Worst Case Failure), UKC, Watch Circles.

    Zwraca wskaźnik ryzyka 0-100% i poziom alarmu (0/1/2). Progi:
      * RED ALERT  – ryzyko >= 70% lub UKC < 1.0 m lub odchyłka > 6 m,
      * ADVISORY   – ryzyko >= 45% lub UKC < 1.8 m lub odchyłka > 3 m
                     lub redundancja <= 80%,
      * OK         – w przeciwnym razie.
    """
    active_thrusters = int(sum(1 for ok in thrusters_ok if ok))
    wcf_thrust = max(0, active_thrusters - 1) * max_thrust_per_unit
    env_force_total = math.hypot(fx_env, fy_env)
    thrust_ratio = env_force_total / max(1.0, wcf_thrust)

    risk_thrust = min(60.0, thrust_ratio * 45.0)
    risk_ukc = 35.0 if ukc < 1.2 else (15.0 if ukc < 2.0 else 0.0)
    risk_pos = min(30.0, pos_error * 4.0)
    risk_redundancy = (1.0 - redundancy_cap) * 50.0

    risk_pct = int(min(100, risk_thrust + risk_ukc + risk_pos + risk_redundancy))

    if risk_pct >= 70 or ukc < 1.0 or pos_error > 6.0:
        alarm_level = 2  # RED ALERT
    elif risk_pct >= 45 or ukc < 1.8 or pos_error > 3.0 or redundancy_cap <= 0.80:
        alarm_level = 1  # ADVISORY
    else:
        alarm_level = 0  # OK

    return RiskAssessment(
        risk_pct=risk_pct,
        alarm_level=alarm_level,
        pos_error=pos_error,
        ukc=ukc,
        squat=squat,
        risk_thrust=risk_thrust,
        risk_ukc=risk_ukc,
        risk_pos=risk_pos,
        risk_redundancy=risk_redundancy,
        wcf_thrust=wcf_thrust,
        components={
            "thrust": risk_thrust,
            "ukc": risk_ukc,
            "pos": risk_pos,
            "redundancy": risk_redundancy,
            "thrust_ratio": thrust_ratio,
            "env_force_total": env_force_total,
        },
    )
