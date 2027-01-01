"""Dane historyczne wiatru i fali z Open-Meteo (Bałtyk, okolice Dziwnowa).

Pobierane leniwie (przy pierwszym kliknięciu „Wczytaj sztorm z Open-Meteo”)
z bezpiecznym fallbackiem offline, aby dashboard i testy działały bez sieci.
"""

import requests

# Współrzędne Bałtyku (okolice Dziwnowa / Kamienia Pomorskiego)
LAT, LON = 54.05, 14.72

# Fallback offline (sztormowy epizod z października 2023)
FALLBACK_RECORDS = [
    ("2023-10-07T14:00", 19.5, 315, 3.2),
    ("2023-10-07T20:00", 23.0, 290, 4.1),
]


def fetch_baltic_weather_and_waves(timeout=5):
    """Zwraca listę krotek (czas, wiatr [m/s], kierunek [deg], Hs [m])."""
    w_url = (
        f"https://archive-api.open-meteo.com/v1/archive?latitude={LAT}&longitude={LON}"
        "&start_date=2023-10-06&end_date=2023-10-08"
        "&hourly=wind_speed_10m,wind_direction_10m&wind_speed_unit=ms"
    )
    m_url = (
        f"https://marine-api.open-meteo.com/v1/marine?latitude={LAT}&longitude={LON}"
        "&start_date=2023-10-06&end_date=2023-10-08&hourly=wave_height"
    )
    try:
        w_res = requests.get(w_url, timeout=timeout).json()["hourly"]
        m_res = requests.get(m_url, timeout=timeout).json()["hourly"]
        records = []
        for i in range(len(w_res["time"])):
            wind_spd = w_res["wind_speed_10m"][i]
            wind_dir = w_res["wind_direction_10m"][i]
            hs = m_res["wave_height"][i] if m_res["wave_height"][i] is not None else 1.2
            if wind_spd is None or wind_dir is None:
                continue
            records.append((w_res["time"][i], float(wind_spd), int(wind_dir), float(hs)))
        return records or list(FALLBACK_RECORDS)
    except Exception:
        return list(FALLBACK_RECORDS)
