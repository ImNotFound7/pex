"""Pin-only mode 0 host for PEX tests. One half clock is six core ticks."""
import json
from pathlib import Path

from cocotb.triggers import ClockCycles, FallingEdge


async def frame(dut, tx, truncate=0):
    await FallingEdge(dut.clk)
    dut.ui_in.value = 0
    rx = bytearray()
    for i, byte in enumerate(tx):
        reply = 0
        for bit in range(7, (truncate if i == len(tx) - 1 else 0) - 1, -1):
            mosi = ((byte >> bit) & 1) << 2
            dut.ui_in.value = mosi
            await ClockCycles(dut.clk, 6, rising=False)
            reply = reply * 2 + (int(dut.uo_out.value) & 1)
            dut.ui_in.value = mosi | 2
            await ClockCycles(dut.clk, 6, rising=False)
        rx.append(reply)
    dut.ui_in.value = 0
    await ClockCycles(dut.clk, 6, rising=False)
    dut.ui_in.value = 1
    await ClockCycles(dut.clk, 6, rising=False)
    return bytes(rx)


async def write(dut, cmd, addr, data):
    await frame(dut, [cmd, addr >> 8, addr & 255, *data])


async def read(dut, cmd, addr, n):
    rx = await frame(dut, [cmd, addr >> 8, addr & 255, 0] + [0] * n)
    assert rx[:4] == bytes(4)
    return rx[4:]


async def program(dut, words, entries=(0, 0)):
    assert 0 < len(words) <= 128 and all(0 <= pc < len(words) for pc in entries)
    # Trap on a fall-through or branch into the tail of a previously loaded image.
    data = b"".join(w.to_bytes(2, "little") for w in words).ljust(256, b"\xff")
    await write(dut, 0x10, 0, data)
    assert await read(dut, 0x11, 0, len(data)) == data
    await write(dut, 0x20, 8, entries)


async def load(dut, name):
    path = Path(__file__).resolve().parents[1] / "fw" / f"{name}.json"
    image = json.loads(path.read_text())
    await program(dut, image["words"], [image["entry"][c] for c in ("ctx0", "ctx1")])


async def setup_i2c(dut, release):
    await write(dut, 0x20, 0x10, [0x21, 0x25])
    for addr in (0x30, 0x38):
        await write(dut, 0x20, addr, [0, 1])
    params = (50, release - 50, 50000, 0, 50000, 199, 1000, 0)
    await write(dut, 0x20, 0x40, b"".join(p.to_bytes(2, "little") for p in params))
    await write(dut, 0x40, 3, [1])
    await ClockCycles(dut.clk, 32)
