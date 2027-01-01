"""Serwer Modbus TCP pełniący rolę sterownika PLC statku DP2.

W wersji z Raspberry Pi 5 ten proces działał na osobnym urządzeniu, a
dashboard łączył się z nim przez LAN (``RPI_IP = 192.168.1.100``). W wersji
githubowej (kontener / Codespace) oba procesy działają w tym samym
środowisku i rozmawiają przez ``127.0.0.1`` – bez fizycznego PLC.

Uruchomienie::

    python -m dp2.modbus_server

Konfiguracja (zmienne środowiskowe):
    DP2_PLC_BIND  – adres nasłuchu (domyślnie 0.0.0.0)
    DP2_PLC_PORT  – port Modbus TCP (domyślnie 5020)
"""

import asyncio
import logging

from pymodbus.datastore import (
    ModbusSequentialDataBlock,
    ModbusServerContext,
    ModbusSlaveContext,
)
from pymodbus.server import StartAsyncTcpServer

from . import config
from .controller import DP2Controller

log = logging.getLogger("dp2.modbus_server")

# pymodbus 3.8.x: odczyt/zapis rejestrów przez slave context
_HOLDING_FUNC = 3


def build_context(controller):
    """Tworzy kontekst Modbus z 30 rejestrami HR i inicjalizuje je stanem PLC."""
    store = ModbusSlaveContext(hr=ModbusSequentialDataBlock(0, [0] * 30))
    store.setValues(_HOLDING_FUNC, 0, controller.regs[: config.REG_COUNT])
    context = ModbusServerContext(slaves=store, single=True)
    return context, store


def step_with_modbus(store, controller):
    """Jeden cykl PLC z synchronizacją rejestrów: odczyt wejść HMI -> krok -> zapis wyjść."""
    incoming = store.getValues(_HOLDING_FUNC, 0, count=config.REG_COUNT)
    controller.apply_inputs(incoming)
    controller.step()
    for start, values in controller.output_blocks():
        store.setValues(_HOLDING_FUNC, start, list(values))


async def plc_loop(store, controller, dt=None):
    """Pętla czasu rzeczywistego 10 Hz (DT = 0.1 s)."""
    dt = config.DT if dt is None else dt
    while True:
        step_with_modbus(store, controller)
        await asyncio.sleep(dt)


async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    controller = DP2Controller()
    context, store = build_context(controller)

    log.info(
        "PLC DP2 (EKF + Fale + Płytka Woda) startuje – Modbus TCP %s:%s, DT=%.1f s",
        config.PLC_BIND_ADDR,
        config.PLC_PORT,
        config.DT,
    )

    server_task = asyncio.create_task(
        StartAsyncTcpServer(context=context, address=(config.PLC_BIND_ADDR, config.PLC_PORT)),
        name="modbus-tcp-server",
    )
    loop_task = asyncio.create_task(plc_loop(store, controller), name="plc-loop")

    done, pending = await asyncio.wait(
        {server_task, loop_task}, return_when=asyncio.FIRST_EXCEPTION
    )
    for task in pending:
        task.cancel()
    for task in done:
        exc = task.exception()
        if exc:
            raise exc


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("PLC DP2 zatrzymane.")
