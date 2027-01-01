# Kod oryginalny (Raspberry Pi 5 + PC)

Pliki w tym katalogu pochodzą z dokumentu `symulacja_dp2_rpi5_pc.html` i są
zachowane bez zmian jako materiał referencyjny:

| Plik | Rola w oryginale |
|---|---|
| `plc_dp2_ekf_rpi5.py` | Sterownik PLC na Raspberry Pi 5: Modbus TCP (port 5020), EKF, fizyka 3-DOF, płytka woda, analiza ryzyka DP2 |
| `dashboard_pc_full.py` | Dashboard HMI na komputerze PC (Dash/Plotly), łączył się z `RPI_IP = 192.168.1.100` |

W wersji githubowej (katalog `dp2/`) ten sam kod został podzielony na moduły,
działa w jednym środowisku (kontener / Codespace / maszyna lokalna) bez
Raspberry Pi i jest pokryty testami. Różnice opisuje główny `README.md`.
