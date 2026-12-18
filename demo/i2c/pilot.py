"""OpenCores I²C write and independent stretching target. All times in ps."""
import csv
import os

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer, ValueChange, with_timeout
from cocotb.utils import get_sim_time


async def wb(dut, addr, data=None):
    await FallingEdge(dut.clk)
    dut.addr.value = addr
    dut.we.value = data is not None
    dut.data.value = data or 0
    dut.strobe.value = 1
    await FallingEdge(dut.clk)
    assert dut.ack.value == 1
    dut.strobe.value = 0
    return int(dut.status.value)


async def write_byte(dut):
    for byte, cmd in [(0x50 << 1, 0x91), (0x96, 0x51)]:
        await wb(dut, 3, byte)
        await wb(dut, 4, cmd)
        await RisingEdge(dut.irq)
        status = await wb(dut, 4)
        assert status & 0xA3 == 1, hex(status)  # ACK, no arbitration loss, done


async def target(dut, release, phase):
    await FallingEdge(dut.sda)
    await FallingEdge(dut.scl)  # START, before address bit 7
    for byte in range(2):
        for _ in range(8):
            await FallingEdge(dut.scl)
        await Timer(1_000_000 + phase, unit="ps")
        dut.hold_sda.value = 1
        await FallingEdge(dut.scl)  # ACK complete
        await Timer(1_000_000 + phase, unit="ps")
        dut.hold_sda.value = 0
        if byte == 0 and release is not None:
            dut.hold_scl.value = 1
            await Timer(release - 1_000_000, unit="ps")
            dut.hold_scl.value = 0


async def capture(dut, trace):
    start = get_sim_time("ps")
    while True:
        await ReadOnly()
        trace.append((get_sim_time("ps") - start, *map(int, str(dut.pins.value)), int(dut.divider.value)))
        await ValueChange(dut.pins)


def save(name, trace):
    with open(name, "w", newline="") as raw:
        events = csv.writer(raw, lineterminator="\n")
        events.writerow(["ps", "scl", "sda", "ctrl_scl_low", "ctrl_sda_low",
                         "target_scl_low", "target_sda_low", "divider"])
        events.writerows(trace)


async def trial(dut, release, phase):
    dut.reset.value = 1
    await Timer(200, unit="ns")
    dut.reset.value = 0
    await wb(dut, 0, 124)
    await wb(dut, 1, 0)
    await wb(dut, 2, 0xC0)
    trace = []
    monitor = cocotb.start_soon(capture(dut, trace))
    peer = cocotb.start_soon(target(dut, release, phase))
    await write_byte(dut)
    await peer
    monitor.cancel()
    return trace


# The measured, common no-stretch low time, verified in every run.
BASE = 7_500_000
CLOCK = 20_000
U = 2 * CLOCK


def decode(pins):
    """Oracle for this write. Accept only timestamps and resolved SCL/SDA."""
    _, scl, sda = pins[0]
    assert (scl, sda) == (1, 1)
    rises, falls, framing, changes, bits = [], [], [], [], []
    for t, clock, data in pins[1:]:
        if clock != scl:
            assert data == sda, "simultaneous edges"
            if clock:
                rises.append(t)
                bits.append(data)
            else:
                falls.append(t)
        elif data != sda:
            if clock:
                framing.append((t, data))
            else:
                changes.append((t, len(falls) - 1))
        scl, sda = clock, data
    (start, first), (stop, last) = framing
    assert (first, last) == (0, 1) and start < falls[0] and rises[-1] < stop
    assert len(falls) == len(rises) == 19  # START fall through STOP setup rise
    assert bits == [int(x) for x in f"{0x50 << 1:08b}0{0x96:08b}00"]
    assert falls[0] - start >= 4_000_000 and stop - rises[-1] >= 4_000_000
    assert min(rises[i] - t for t, i in changes) >= 250_000  # SDA setup
    delays = [t - falls[i] for t, i in changes]
    assert min(delays) >= 0  # SDA hold
    low = [r - f for r, f in zip(rises, falls)]
    high = [f - r for f, r in zip(falls[1:], rises)]
    assert min(low) >= 4_700_000 + U
    assert min(high[:9] + high[10:]) >= 4_000_000 + U
    width = high[9]
    verdict = ("short" if width + U < 4_000_000 else
               "pass" if width - U >= 4_000_000 else "uncertain")
    return falls, rises, low, high, verdict, max(delays)


def check_drive(trace, falls, rises, release, phase):
    # A zero R/W bit and a zero payload LSB can conceal a missing ACK driver.
    for i in (8, 17):
        sample = next(row for row in trace if row[0] == rises[i])
        assert sample[4] == 0 and sample[6] == 1
    for pin, indexes in [(5, [9] if release else []), (6, [8, 17])]:
        drives = [b[0] for a, b in zip(trace, trace[1:]) if a[pin] != b[pin]]
        expected = []
        for i in indexes:
            expected.append(falls[i] + 1_000_000 + phase)
            expected.append(falls[i] + release + phase if pin == 5 else falls[i+1] + 1_000_000 + phase)
        assert drives == expected
    assert any(row[0] == falls[9] + BASE and not row[3] for row in trace)


@cocotb.test()
async def sweep(dut):
    cases = [("control", None)]
    cases += [("grid", n) for n in range(0, 5001, 250)]
    cases += [("fine", n) for n in range(900, 1081, 20) if n != 1000]
    cases += [("repeat", None), ("repeat", 3000)]
    with open("sweep.csv", "w", newline="") as out:
        rows = csv.writer(out, lineterminator="\n")
        rows.writerow(["case", "extra_ns", "phase_ps", "release_ticks", "low_ps",
                       "high_ps", "verdict", "max_sda_delay_ps"])
        for case, extra in cases:
            ticks = None if extra is None else (BASE + extra * 1000 + CLOCK // 2) // CLOCK
            release = ticks * CLOCK if ticks else None
            for phase in range(0, 2 * CLOCK, CLOCK // 8):
                trace = await with_timeout(trial(dut, release, phase), 400, "us")
                save(f"{case}-{extra}-{phase}.csv", trace)
                falls, rises, low, high, verdict, delay = decode([row[:3] for row in trace])
                check_drive(trace, falls, rises, release, phase)
                assert low[9] == (release + phase if release else BASE)
                if extra is None:
                    assert verdict == "pass" and high[9] == 5_000_000
                if extra == 3000:
                    assert verdict == {"before": "short", "after": "pass"}[os.environ["REVISION"]]
                rows.writerow([case, extra, phase, ticks, low[9], high[9], verdict, delay])
