# Replaying the OpenCores I²C clock-stretch fix

Both controllers wrote `0x96` to address `0x50`, received both ACKs and generated STOP.
A byte-only test missed a **2.561 µs high** on the first payload bit with the original
controller and PEX. With the same firmware and stretch request the patched controller
produced **5.001 µs**. The Standard-mode minimum is 4 µs.

## Replay from the repository root

Use Python in a virtual environment with Icarus Verilog (`iverilog` and `vvp`) on
PATH. Tested with Icarus 14.0 devel, Python 3.14 and cocotb 2.1.0.

```sh
python -m pip install -r test/requirements.txt
python demo/i2c/run.py
python demo/i2c/run.py --pex
```

The first run uses an independent cocotb target. The second loads [the assembled
firmware](../../fw/i2c.json) through SPI, reads it back and uses the [generated
chip RTL](../../src/project.v) as target and observer. Both commands compare new
captures in `demo/i2c/_build/` against [before](evidence/before/) and
[after](evidence/after/) reference files. Each command compiles the two controller
revisions separately. No controller RTL goes into the chip.

[Richard Herveille's original patch](https://github.com/freecores/i2c/commit/8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e)
changes when the divider pauses during stretching. The files in [upstream](upstream/)
match the Git blobs from `rtl/verilog/` at
[48d70f0d7bff743b258832ec728bec203c431bd6](https://github.com/freecores/i2c/tree/48d70f0d7bff743b258832ec728bec203c431bd6/rtl/verilog)
and [8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e](https://github.com/freecores/i2c/tree/8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e/rtl/verilog).
Only `i2c_master_bit_ctrl.v` differs. Both use the same top, byte controller,
defines and 1 ns / 10 ps timescale. All upstream notices are preserved.

## Independent target

At 50 MHz with prescaler 124, the unstretched low and high measured 7.500 and
5.000 µs respectively, giving 80 kHz. Starting from idle high, SCL edge 1 is
the fall before the address. Edge 19 ends the address ACK. The target starts
holding SCL while it is already low. Edge 20 clocks payload bit 7, and edge 21
ends its high interval.

Each `sweep.csv` records the requested extension, phase and measured widths.
The grid adds 0–5 µs in 250 ns steps to the common 7.500 µs reference. The target
rounds the entire release delay to the nearest 20 ns tick, rounding ties up,
then adds 0–37.5 ns in 2.5 ns steps. These 16 offsets span two clock cycles.
The independent target has no PEX scheduler. Fine points cover 900–1080 ns in
20 ns steps, reusing the grid's 1000 ns point.

| Trials per revision | Original pass / uncertain / short | Patched pass / uncertain / short |
|---|---:|---:|
| 16 no-hold controls | 16 / 0 / 0 | 16 / 0 / 0 |
| 336 grid | 64 / 16 / 256 | 336 / 0 / 0 |
| 144 additional fine | 42 / 48 / 54 | 144 / 0 / 0 |
| 32 repeats of control and +3 µs | 16 / 0 / 16 | 32 / 0 / 0 |
| **528 total** | **138 / 64 / 326** | **528 / 0 / 0** |

All 1,056 writes completed with zero invalid captures. At +3 µs across all phases
and repeats, the original high measured 2.5425–2.5600 µs and the patched high
4.9825–5.0000 µs. In the zero-phase `grid-3000-0.csv` traces the divider reads
0 versus 122 when SCL rises. The matching no-hold trace is `control-None-0.csv`.

## PEX target and observer

The same Wishbone driver launches the transaction at two consecutive clock offsets
relative to firmware start, exercising both slot parities. Context 0 uses open-drain
UIO0 for SCL and UIO1 for SDA. Context 1 observes SCL. All eight tests checked
halt, host and firmware errors, sticky flags, FIFO levels, payload and observer
result. Both parities gave the following widths.

| Release request | Measured low | Original high / C1 | Patched high / C1 |
|---|---:|---:|---:|
| 100 ticks, early release | 7.500 µs | 5.000 µs / 0 | 5.000 µs / 0 |
| 525 ticks, stretch | 10.559 µs | 2.561 µs / 1 | 5.001 µs / 0 |

OpenCores changes SCL 1 ns after a clock edge. Synchronization and edge capture
place the PEX timing reference 59 ns after that SCL change. See
`release-100-0.csv` and `release-525-0.csv` for the first parity.

## Measurement limits

The decoder uses only timestamps and resolved SCL/SDA. It checks framing, bits,
ACKs, setup, hold and all clock intervals. Drive-enable checks separately verify
the ACK source and stretch timing. The high verdict reserves 40 ns (two PEX
clocks) for edge uncertainty. A high below 3.960 µs is short, a high of at least
4.040 µs passes, and the interval between those cases is uncertain. The clocks
are ideal and every scheduled transition lies on the simulator's time grid.

The verdict covers one high interval. Both controllers also change SDA up to
5 µs after some unstretched falls, beyond the 3.45 µs data-valid limit in
[NXP UM10204, Table 11](https://www.nxp.com/docs/en/user-guide/UM10204.pdf#page=44).
These digital tests use ideal pull-ups and provide no electrical or full
Standard-mode compliance result.
