"""Symulator statku DP2 (Dynamic Positioning) – wersja chmurowa GitHub / Codespaces.

Pakiet zawiera kompletny łańcuch symulacji:
  * ``dp2.ekf`` – Rozszerzony Filtr Kalmana (LF vs WF),
  * ``dp2.physics`` – model fal, wiatru, płytkiej wody i Squat/UKC,
  * ``dp2.controller`` – sterownik PLC DP2 (PID, alokacja ciągu, analiza ryzyka),
  * ``dp2.modbus_server`` – serwer Modbus TCP (rejestry HR 0..23),
  * ``dp2.dashboard`` – stacja operatorska HMI (Dash/Plotly),
  * ``dp2.weather`` – dane historyczne Open-Meteo (Bałtyk) z fallbackiem offline.
"""

__version__ = "1.0.0"
