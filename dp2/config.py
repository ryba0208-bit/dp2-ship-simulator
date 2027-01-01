"""Konfiguracja środowiska (zmienne środowiskowe) i mapa rejestrów Modbus."""

import os

# --- Sieć / transport -------------------------------------------------------
# W oryginale dashboard łączył się z Raspberry Pi (RPI_IP = "192.168.1.100").
# Tutaj PLC i HMI działają w jednym środowisku (kontener / Codespace),
# więc domyślnie rozmawiają przez localhost. Można nadpisać zmiennymi.
PLC_HOST = os.getenv("DP2_PLC_HOST", "127.0.0.1")
PLC_PORT = int(os.getenv("DP2_PLC_PORT", "5020"))
PLC_BIND_ADDR = os.getenv("DP2_PLC_BIND", "0.0.0.0")

DASH_HOST = os.getenv("DP2_DASH_HOST", "127.0.0.1")
DASH_PORT = int(os.getenv("DP2_DASH_PORT", "8050"))

# --- Parametry symulacji -----------------------------------------------------
DT = 0.1  # Cykl PLC [s] (10 Hz)

# Parametry statku (jednostka offshore / hydrograficzna na Bałtyk)
MASS_DEEP = 4500.0      # Masa [t]
INERTIA_DEEP = 75000.0  # Moment bezwładności [t*m^2]
DRAFT = 4.5             # Zanurzenie statku [m]
MAX_THRUST = 110.0      # Maksymalny ciąg pojedynczego pędnika [kN]

# --- Mapa rejestrów Modbus TCP (Holding Registers) ---------------------------
REG_X = 0           # Pozycja X po EKF: (val - 10000) / 10.0 [m]        PLC -> HMI
REG_Y = 1           # Pozycja Y po EKF: (val - 10000) / 10.0 [m]        PLC -> HMI
REG_HDG = 2         # Kurs aktualny (EKF): val / 10.0 [deg]             PLC -> HMI
REG_SET_HDG = 3     # Zadany kurs: val / 10.0 [deg]                     HMI -> PLC
REG_WIND_SPD = 4    # Prędkość wiatru: val / 10.0 [m/s]                 HMI -> PLC
REG_WIND_DIR = 5    # Kierunek wiatru: 0..359 [deg]                     HMI -> PLC
REG_REDUNDANCY = 6  # Poziom redundancji / limit mocy: 50..100 [%]      HMI -> PLC
REG_DP_ACTIVE = 7   # Tryb pracy DP2: 1 = Auto, 0 = Stop                HMI -> PLC
REG_ALARM = 8       # Poziom alarmu: 0 = zielony, 1 = żółty, 2 = czerwony PLC -> HMI
REG_T1_LOAD = 9     # Obciążenie pędników T1..T4: 0..100 [%]            PLC -> HMI
REG_T2_LOAD = 10
REG_T3_LOAD = 11
REG_T4_LOAD = 12
REG_T1_OK = 13      # Sprawność pędników T1..T4: 1 = sprawny, 0 = awaria  HMI -> PLC
REG_T2_OK = 14
REG_T3_OK = 15
REG_T4_OK = 16
REG_SPEED_FACTOR = 17  # Przyspieszenie czasu symulacji: 1 lub 10      HMI -> PLC
REG_WAVE_HS = 18    # Wysokość fali znaczącej Hs: val / 10.0 [m]        HMI -> PLC
REG_WATER_DEPTH = 19  # Głębokość akwenu: val / 10.0 [m]                HMI -> PLC
REG_UKC = 20        # Zapas wody pod stępką (UKC): val / 100.0 [m]      PLC -> HMI
REG_RISK = 21       # Wskaźnik ryzyka DP2: 0..100 [%]                   PLC -> HMI
REG_RAW_GPS_X = 22  # Surowa pozycja X z GPS (przed EKF) [m]            PLC -> HMI
REG_RAW_GPS_Y = 23  # Surowa pozycja Y z GPS (przed EKF) [m] (rozszerzenie) PLC -> HMI

REG_COUNT = 24

# Bloki rejestrów zapisywane przez PLC (reszta należy do HMI).
PLC_OUTPUT_BLOCKS = (
    (REG_X, 3),          # 0..2  – pozycja i kurs po EKF
    (REG_ALARM, 5),      # 8..12 – alarm + obciążenia T1..T4
    (REG_UKC, 4),        # 20..23 – UKC, ryzyko, surowy GPS X/Y
)
