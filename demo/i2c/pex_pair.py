"""Replay control and stretch through the chip's SPI and open-drain pins."""
import os

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, Timer, with_timeout

from pex_host import load, read, setup_i2c
from pilot import BASE, CLOCK, capture, check_drive, decode, save, wb, write_byte


@cocotb.test()
async def replay(dut):
    revision = os.environ["REVISION"]
    for release in (100, 525):
        for parity in (0, 1):
            dut.reset.value = 1
            dut.rst_n.value = 0
            dut.ena.value = 1
            dut.ui_in.value = 1
            await Timer(200, unit="ns")
            dut.rst_n.value = 1
            await load(dut, "i2c")
            await setup_i2c(dut, release)
            await ClockCycles(dut.clk, 1 + parity)
            await FallingEdge(dut.clk)
            dut.reset.value = 0
            await wb(dut, 0, 124)
            await wb(dut, 1, 0)
            await wb(dut, 2, 0xC0)
            trace = []
            monitor = cocotb.start_soon(capture(dut, trace))
            await with_timeout(write_byte(dut), 400, "us")
            await Timer(20, unit="us")
            monitor.cancel()
            save(f"release-{release}-{parity}.csv", trace)

            status = await read(dut, 0x30, 0, 0x27)
            assert status[0x21] == status[0x25] == 1
            assert await read(dut, 0x60, 0, 1) == b"\x96"
            result = (await read(dut, 0x61, 0, 1))[0]
            falls, rises, low, high, verdict, _ = decode([row[:3] for row in trace])
            dut._log.info("%s release=%d parity=%d low=%d ps high=%d ps %s C1=%d",
                          revision, release, parity, low[9], high[9], verdict, result)
            assert verdict == ("short" if release == 525 and revision == "before" else "pass")
            assert result == int(verdict == "short")
            # OpenCores changes SCL 1 ns after clk. PEX sees it after sync and edge capture.
            phase = 3 * CLOCK - 1_000
            check_drive(trace, falls, rises, release * CLOCK, phase)
            assert low[9] == max(BASE, release * CLOCK + phase)
            assert status[:0x12] == bytes(0x12), status.hex()
