# 🚢 DP2 Ship Simulator – GitHub Edition

[![CI](https://github.com/ryba0208-bit/dp2-ship-simulator/actions/workflows/ci.yml/badge.svg)](https://github.com/ryba0208-bit/dp2-ship-simulator/actions/workflows/ci.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/ryba0208-bit/dp2-ship-simulator)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)

Symulator statku z systemem **Dynamic Positioning DP2** przeniesiony z zestawu
**Raspberry Pi 5 (PLC) + komputer PC (dashboard HMI)** do jednego środowiska
hostowanego na GitHubie (Codespaces / devcontainer / Docker / GitHub Actions).
Bez fizycznego Raspberry Pi, bez wpisywania adresu IP – PLC i stacja operatorska
działają w tym samym kontenerze i rozmawiają przez Modbus TCP na `127.0.0.1`.

Funkcjonalnie to ta sama symulacja co oryginał:

- **Rozszerzony Filtr Kalmana (EKF)** – oddziela ruch wolnozmienny (LF) od kołysania na fali (WF) i szumu GNSS/żyroskopu, zapobiegając modulowaniu ciągu pędników (thruster modulation),
- **Fizyka 3-DOF + model fal i wiatru** – dryf 2. rzędu (`Hs²`), oscylacje WF, moment od środowiska,
- **Efekt płytkiej wody** – dla `h/T < 2.5` rośnie masa dodana i tłumienie, spada efektywność pędników (min. 65%), a osiadanie (Squat) zmniejsza zapas wody pod stępką (**UKC**),
- **Analiza konsekwencji DP2** – wskaźnik ryzyka 0–100% z WCF (utrata jednego pędnika), UKC, promieni Watch Circles (3 m / 6 m) i limitu redundancji,
- **Dashboard operatorski HMI** – Dash/Plotly: trajektoria EKF vs surowy GPS, obciążenie i sprawność 4 pędników, suwaki głębokości / fali / redundancji, tryb Auto/STOP, przyspieszenie czasu 1x/10x oraz historyczne dane wiatru i fali z Open-Meteo (Bałtyk, okolice Dziwnowa).

## Architektura

```
┌──────────────────────── GitHub Codespace / kontener Docker ─────────────────────────┐
│                                                                                     │
│   python -m dp2.modbus_server                  python -m dp2.dashboard              │
│   ┌───────────────────────────┐  Modbus TCP   ┌───────────────────────────────┐    │
│   │  PLC DP2 (10 Hz)          │◄─────────────►│  HMI (Dash + Plotly)          │    │
│   │  • EKF (LF/WF)            │  127.0.0.1    │  • EKF vs surowy GPS          │    │
│   │  • PID + alokacja ciągu   │  :5020        │  • 4 pędniki, alarmy DP2      │    │
│   │  • fale, wiatr, płytka woda│ ◄── HR 0..23 │  • suwaki: h, Hs, redundancja │    │
│   │  • WCF, UKC, ryzyko DP2   │               │  • Open-Meteo (Bałtyk)        │    │
│   └───────────────────────────┘               └───────────────────────────────┘    │
│                                                                              :8050  │
└─────────────────────────────────────────────────────────────────────────────────────┘
                                  ▼ przeglądarka / auto-preview portu
```

## Szybki start

### 1. GitHub Codespaces (zero instalacji)

Kliknij badge **Open in GitHub Codespaces** powyżej (lub: *Code → Codespaces → Create codespace on main*).

Co się dzieje automatycznie:

1. `postCreateCommand` – instaluje zależności z `requirements.txt`,
2. `postStartCommand` – uruchamia `scripts/codespaces_start.sh`, czyli PLC i dashboard w tle (logi: `/tmp/dp2/plc.log`, `/tmp/dp2/dashboard.log`),
3. port **8050** jest przekierowywany z etykietą *DP2 HMI Dashboard* i otwiera się w podglądzie; port 5020 (Modbus TCP) zostaje prywatny.

> **Ważne – jak otworzyć dashboard w Codespaces:** nie wpisuj w przeglądarce na swoim komputerze `http://127.0.0.1:8050` (to adres Twojej maszyny, gdzie nic nie działa). Otwórz panel **Ports** (zakładka obok Terminala) i kliknij link przy porcie **8050** – ma postać
> `https://<nazwa-codespace'a>-8050.app.github.dev`. Dashboard jest też dostępny pod przyciskiem *Open in Browser* / ikoną globusa w panelu Ports. `127.0.0.1:8050` działa tylko przy uruchomieniu lokalnym lub w kontenerze Docker z mapowaniem portu.

Ręczne sterowanie w terminalu Codespace:

```bash
bash scripts/codespaces_start.sh   # (re)start PLC + dashboard
tail -f /tmp/dp2/plc.log /tmp/dp2/dashboard.log
kill $(cat /tmp/dp2/plc.pid) $(cat /tmp/dp2/dashboard.pid)   # stop
python -m pytest -q               # testy (39)
```

### Rozwiązywanie problemów w Codespaces

- **„Server not found” / nie można znaleźć serwera** – to prawie zawsze `http://127.0.0.1:8050` wpisane na swoim komputerze. W Codespaces użyj linku `https://<nazwa-codespace>-8050.app.github.dev` z panelu **Ports** (pierwsze otwarcie przekieruje na logowanie GitHub – to normalne dla prywatnych portów Codespaces).
- **Sprawdź, czy stack żyje** – w terminalu Codespace:
  ```bash
  curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8050/   # 200 = działa
  bash scripts/codespaces_start.sh                                   # restart + diagnostyka
  tail -20 /tmp/dp2/plc.log /tmp/dp2/dashboard.log
  ```
- **Port 8050 nie otwiera się w przeglądarce** – w panelu Ports kliknij prawym na `8050` → *Port Visibility → Public* (albo *Open in Browser*).
- **Po `git pull` zmiany w `.devcontainer/`** – wykonaj *Codespaces: Rebuild Container* (Command Palette `Ctrl+Shift+P`), żeby kontener wczytał nową konfigurację (np. sshd, atrybuty portów).

### 2. Lokalnie

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
bash scripts/run_stack.sh
# dashboard: http://127.0.0.1:8050
```

albo w dwóch terminalach (jak w oryginale, tylko bez Raspberry Pi):

```bash
python -m dp2.modbus_server     # PLC – Modbus TCP :5020
python -m dp2.dashboard         # HMI – http://127.0.0.1:8050
```

### 3. Docker / Docker Compose

```bash
docker compose up --build        # dashboard: http://localhost:8050, Modbus TCP: localhost:5020
# lub pojedynczy kontener z oboma procesami:
docker build -t dp2-ship-simulator . && docker run --rm -p 8050:8050 -p 5020:5020 dp2-ship-simulator
```

## Konfiguracja (zmienne środowiskowe)

| Zmienna | Domyślnie | Znaczenie |
|---|---|---|
| `DP2_PLC_HOST` | `127.0.0.1` | adres PLC, z którym łączy się dashboard (w compose: `plc`) |
| `DP2_PLC_PORT` | `5020` | port Modbus TCP |
| `DP2_PLC_BIND` | `0.0.0.0` | adres nasłuchu serwera Modbus |
| `DP2_DASH_HOST` | `127.0.0.1` | adres nasłuchu dashboardu (Docker/Codespaces: `0.0.0.0`) |
| `DP2_DASH_PORT` | `8050` | port dashboardu |

## Mapa rejestrów Modbus TCP (Holding Registers)

| HR | Parametr | Skalowanie | Kierunek |
|---|---|---|---|
| 0 | Pozycja X (EKF) | `(val - 10000) / 10.0` [m] | PLC → HMI |
| 1 | Pozycja Y (EKF) | `(val - 10000) / 10.0` [m] | PLC → HMI |
| 2 | Kurs aktualny (EKF) | `val / 10.0` [°] | PLC → HMI |
| 3 | Zadany kurs | `val / 10.0` [°] | HMI → PLC |
| 4 | Prędkość wiatru | `val / 10.0` [m/s] | HMI → PLC |
| 5 | Kierunek wiatru | `0..359` [°] | HMI → PLC |
| 6 | Redundancja / limit mocy | `50..100` [%] | HMI → PLC |
| 7 | Tryb DP2 | `1` = Auto, `0` = STOP | HMI → PLC |
| 8 | Poziom alarmu DP2 | `0` zielony, `1` żółty, `2` czerwony | PLC → HMI |
| 9..12 | Obciążenie pędników T1..T4 | `0..100` [%] | PLC → HMI |
| 13..16 | Sprawność pędników T1..T4 | `1` sprawny, `0` awaria | HMI → PLC |
| 17 | Przyspieszenie czasu | `1` = 1x, `10` = 10x | HMI → PLC |
| 18 | Wysokość fali znaczącej Hs | `val / 10.0` [m] | HMI → PLC |
| 19 | Głębokość akwenu h | `val / 10.0` [m] | HMI → PLC |
| 20 | Zapas wody pod stępką (UKC) | `val / 100.0` [m] | PLC → HMI |
| 21 | Wskaźnik ryzyka DP2 | `0..100` [%] | PLC → HMI |
| 22 | Surowa pozycja X z GPS | `(val - 10000) / 10.0` [m] | PLC → HMI |
| 23 | Surowa pozycja Y z GPS (rozszerzenie) | `(val - 10000) / 10.0` [m] | PLC → HMI |

## Scenariusz testowy (spadek redundancji + płytka woda)

1. Kliknij **„Wczytaj sztorm z Open-Meteo”** – pobiera historyczny wiatr i falę z południowego Bałtyku (fallback offline, gdy brak sieci).
2. Przesuń **Głębokość akwenu** na `5.5 m` (przy zanurzeniu `4.5 m` uruchamia się efekt płytkiej wody i spada UKC).
3. Przesuń **Redundancję / Dostępną Moc** na `80%` i odznacz pędnik **T1** (pojedyncza awaria).
4. Obserwuj:
   - filtr EKF (niebieska linia) wygładza surowy GPS (szare punkty) na fali,
   - UKC spada poniżej 1.2 m, ryzyko rośnie do ≥ 70%, status przechodzi w **ADVISORY** lub **RED ALERT**,
   - słupki pędników pokazują limit mocy i stratę ciągu na płytkiej wodzie.

## Co zmieniono względem wersji Raspberry Pi 5 + PC

| Obszar | Oryginał | GitHub Edition |
|---|---|---|
| Topologia | 2 urządzenia w LAN (RPi 5 + PC) | 1 środowisko: Codespace / kontener / maszyna lokalna |
| Adres PLC | `RPI_IP = "192.168.1.100"` na sztywno | `DP2_PLC_HOST` / `DP2_PLC_PORT` (domyślnie `127.0.0.1:5020`) |
| `pymodbus` | nieprzypięty (`pip install pymodbus`) | `pymodbus==3.8.6` – w 3.17 usunięto `ModbusSlaveContext`, więc oryginalny serwer PLC nie startuje z najnowszą wersją |
| Surowy GPS na wykresie | tylko `RAW_GPS_X` (HR 22) → punkty `raw_x` vs `ekf_y` (niesparowane) | dodano HR 23 `RAW_GPS_Y`; wykres używa prawdziwych par (x, y) |
| Struktura kodu | 2 monolityczne pliki | pakiet `dp2/` (EKF, fizyka, kontroler, serwer Modbus, HMI, pogoda) + testy |
| HMI | brak przełącznika trybu DP | przełącznik **Auto DP2 / STOP** (HR 7) i wektor kursu na wykresie |
| Odporność HMI | wyjątek przy braku PLC | czytelny baner „Brak połączenia z PLC”, automatyczne ponowne łączenie |
| Open-Meteo | pobierane przy imporcie (blokuje start bez sieci) | pobierane leniwie przy kliknięciu, z fallbackiem offline |
| Uruchomienie | ręczne SSH + 2 terminale | Codespaces auto-start, `scripts/run_stack.sh`, Dockerfile, docker-compose |
| Jakość | brak testów | 39 testów (`pytest`), w tym integracyjny test Modbus TCP na prawdziwym serwerze + CI na GitHub Actions |

Oryginalne pliki źródłowe (dla porównania) znajdują się w katalogu [`legacy/`](legacy/).

## Struktura projektu

```
dp2-ship-simulator/
├── dp2/
│   ├── config.py          # zmienne środowiskowe + mapa rejestrów HR 0..23
│   ├── ekf.py             # Rozszerzony Filtr Kalmana
│   ├── physics.py         # płytka woda, fale, wiatr, Squat/UKC, analiza ryzyka
│   ├── controller.py      # sterownik PLC DP2 (PID, alokacja ciągu, rejestry)
│   ├── modbus_server.py   # serwer Modbus TCP (python -m dp2.modbus_server)
│   ├── dashboard.py       # stacja operatorska HMI (python -m dp2.dashboard)
│   └── weather.py         # Open-Meteo (Bałtyk) + fallback offline
├── scripts/
│   ├── run_stack.sh       # PLC + dashboard w jednym środowisku
│   └── codespaces_start.sh# auto-start w Codespaces / devcontainer
├── tests/                 # 39 testów: EKF, fizyka, kontroler, HMI, Modbus TCP
├── legacy/                # oryginalne pliki z wersji Raspberry Pi 5 + PC
├── .devcontainer/         # konfiguracja GitHub Codespaces
├── .github/workflows/ci.yml
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## Testy

```bash
python -m pytest -q
```

Zakres: EKF (zbieżność, zawijanie kursu, wygładzanie), fizyka (płytka woda,
dryf falowy `Hs²`, Squat/UKC, progi ryzyka), kontroler (utrzymanie pozycji,
kurs, awaria pędnika, limit redundancji, RED ALERT w sztormie na mieliźnie,
EKF vs surowy GPS), dashboard (layout, callbacki z atrapą PLC, offline) oraz
test integracyjny na prawdziwym serwerze Modbus TCP (subprocess + klient).

## Licencja

MIT – patrz [`LICENSE`](LICENSE).
