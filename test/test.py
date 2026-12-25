"""Pin-level regressions, shared by RTL and gate-level simulation."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from pex_host import frame, load, program, read, write


async def start(dut):
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 255
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await ClockCycles(dut.clk, 5, rising=False)
    assert dut.uio_oe.value == 0
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5, rising=False)
    assert dut.uio_oe.value == 0


async def clean(dut):
    for addr, n in [(0, 2), (8, 4), (16, 2)]:
        assert await read(dut, 0x30, addr, n) == bytes(n)
    assert dut.uio_oe.value == 0


@cocotb.test()
async def test_load_and_protection(dut):
    await start(dut)
    await program(dut, [0x00ab, 0x9800, 0xa033, 0x9600])
    await frame(dut, [0x10, 0, 0, 0xff, 0xff], truncate=1)
    await write(dut, 0x40, 1, [1])
    await clean(dut)
    assert await read(dut, 0x60, 0, 1) == b"\xab"
    await read(dut, 0x70, 0, 3)  # aborted record
    assert await read(dut, 0x70, 0, 4) == bytes([0x33, 5, 0, 0])
    await write(dut, 0x10, 128, [0, 0])
    assert await read(dut, 0x30, 1, 1) == b"\x01"
    assert await read(dut, 0x11, 0, 2) == b"\xab\x00"
    await write(dut, 0x40, 3, [3])
    await write(dut, 0x20, 0x18, [0x21])  # no open drain on dedicated outputs
    await write(dut, 0x40, 1, [1])
    assert await read(dut, 0x30, 8, 1) == b"\x03"


@cocotb.test()
async def test_deadlines_and_isolation(dut):
    await start(dut)
    # C0 misses a deadline. C1 must continue through its own FIFO stall.
    await program(dut, [0x7000, 0x9900, 0x9800, 0x9600], (0, 1))
    await write(dut, 0x40, 3, [1])
    assert await read(dut, 0x30, 8, 2) == bytes([1, 0])
    assert await read(dut, 0x30, 0, 1) == bytes([2])
    await write(dut, 0x10, 1, [0xff, 0xff])
    assert await read(dut, 0x30, 1, 1) == b"\x01"
    await write(dut, 0x51, 0, [0x5a])
    assert await read(dut, 0x61, 0, 1) == b"\x5a"
    await write(dut, 0x40, 3, [3])
    await clean(dut)
    await program(dut, [0x3080])  # invalid target, not an alias for word zero
    await write(dut, 0x40, 1, [1])
    assert await read(dut, 0x30, 8, 1) == b"\x02"


@cocotb.test()
async def test_spi_controller(dut):
    await start(dut)
    await load(dut, "spi")
    await write(dut, 0x20, 16, [1, 5, 9])
    await write(dut, 0x20, 0x33, [3])
    await write(dut, 0x50, 0, [0x96])
    await write(dut, 0x40, 1, [1])
    last = 4
    captured = []
    edges = []
    for cycle in range(550):
        await FallingEdge(dut.clk)
        if dut.uio_oe.value != 7:
            continue
        pins = int(dut.uio_out.value)
        if not pins & 4:
            if last & 4 or last & 1 != pins & 1:
                edges.append(cycle)
                if pins & 1:
                    assert (last ^ pins) & 2 == 0
                    captured.append((pins >> 1) & 1)
                elif len(captured) < 8:
                    dut.uio_in.value = ((0x3b >> (7 - len(captured))) & 1) << 3
        last = pins
    assert captured == [int(x) for x in "10010110"]
    assert [b - a for a, b in zip(edges, edges[1:])] == [25] * 16
    await clean(dut)
    assert await read(dut, 0x60, 0, 1) == b"\x3b"


@cocotb.test()
async def test_uart_duplex(dut):
    await start(dut)
    await load(dut, "uart")
    await write(dut, 0x20, 16, [1])
    await write(dut, 0x20, 0x39, [1])
    await write(dut, 0x20, 0x48, [0xff, 0xff])
    await write(dut, 0x50, 0, [0x96])
    await write(dut, 0x40, 3, [1])
    for _ in range(500):
        await FallingEdge(dut.clk)
        if dut.uio_oe.value == 1 and dut.uio_out.value == 0:
            break
    else:
        raise AssertionError("missing UART start")
    for bit, expected in zip("0101001011", "0011010011"):
        dut.uio_in.value = int(bit) << 1
        await ClockCycles(dut.clk, 217, rising=False)
        assert dut.uio_oe.value == 1 and dut.uio_out.value == int(expected)
        await ClockCycles(dut.clk, 217, rising=False)
    await ClockCycles(dut.clk, 10)
    await clean(dut)
    assert await read(dut, 0x61, 0, 1) == b"\xa5"


@cocotb.test()
async def test_i2c_observer(dut):
    await start(dut)
    await load(dut, "i2c")
    for width, verdict in [(199, 1), (200, 0), (201, 0)]:
        # Run the passive context only and time the tenth rise to fall.
        await write(dut, 0x20, 0x48, [255, 255, 199, 0, 232, 3])
        await write(dut, 0x40, 2, [1])
        for _ in range(10):
            dut.uio_in.value = 0
            await ClockCycles(dut.clk, 30, rising=False)
            dut.uio_in.value = 1
            await ClockCycles(dut.clk, width, rising=False)
        dut.uio_in.value = 0
        await ClockCycles(dut.clk, 30, rising=False)
        dut.uio_in.value = 1
        await clean(dut)
        assert await read(dut, 0x61, 0, 1) == bytes([verdict])


@cocotb.test()
async def test_last_word(dut):
    await start(dut)
    await write(dut, 0x10, 127, [0, 0x96])
    assert await read(dut, 0x11, 127, 2) == bytes([0, 0x96])
    await clean(dut)
    assert await read(dut, 0x11, 127, 4) == bytes([0, 0x96, 0, 0])
    assert await read(dut, 0x30, 1, 1) == bytes([1])


@cocotb.test()
async def test_join_invalid_context(dut):
    await start(dut)
    # C0 holds IO0 low while blocked on PULL. C1 has an invalid entry.
    await program(dut, [0x5801, 0x700a, 0x9900])
    await write(dut, 0x20, 16, [0x21])
    await write(dut, 0x20, 9, [128])
    await write(dut, 0x40, 1, [1])
    await write(dut, 0x40, 3, [1])
    assert await read(dut, 0x30, 8, 2) == bytes([0, 3])
    assert await read(dut, 0x30, 0, 1) == bytes([1])
    assert dut.uio_oe.value == 1 and dut.uio_out.value == 0
    await write(dut, 0x40, 1, [2])
    assert dut.uio_oe.value == 0


@cocotb.test()
async def test_step_entry_and_time(dut):
    await start(dut)
    await program(dut, [0x9700, 0xa011, 0xa022, 0x9600], (1, 0))
    for _ in range(2):
        await write(dut, 0x40, 1, [0x80])
        await clean(dut)
    assert await read(dut, 0x70, 0, 8) == bytes([0x11, 1, 0, 0, 0x22, 3, 0, 0])


@cocotb.test()
async def test_firmware_fault_zero(dut):
    await start(dut)
    await write(dut, 0x10, 0, [0, 0x97])
    await write(dut, 0x40, 1, [1])
    assert await read(dut, 0x30, 8, 4) == bytes([0, 0, 16, 0])
    await write(dut, 0x40, 1, [1])
    assert await read(dut, 0x30, 1, 1) == bytes([1])
    await write(dut, 0x40, 1, [3])
    await clean(dut)


@cocotb.test()
async def test_step_count(dut):
    await start(dut)
    # 99 fillers, then marks. A step of n+1 slots must stop exactly after the hundredth instruction.
    await program(dut, [0x0000] * 99 + [0xa001, 0xa002, 0xa003, 0xa004, 0x9600])
    await write(dut, 0x40, 1, [0x80 + 99])
    await clean(dut)
    assert await read(dut, 0x30, 0x22, 1) == bytes([1])
    await write(dut, 0x40, 1, [0x80 + 1])
    await clean(dut)
    assert await read(dut, 0x70, 0, 12) == bytes([1, 199, 0, 0, 2, 201, 0, 0, 3, 203, 0, 0])


@cocotb.test()
async def test_unmapped_config(dut):
    await start(dut)
    for addr in (0x02, 0x05, 0x0a, 0x1f, 0x2f, 0x50, 0x100):
        await write(dut, 0x20, addr, [1])
        assert await read(dut, 0x30, 1, 1) == bytes([1]), hex(addr)
        await write(dut, 0x40, 1, [3])
        assert await read(dut, 0x30, 1, 1) == bytes([0])
        assert await read(dut, 0x21, addr, 1) == bytes([0])
