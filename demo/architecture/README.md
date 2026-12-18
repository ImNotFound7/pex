# Step 2 · Scheduled versus prepared replies

**Keep scheduled PEX (A).** The prepared path (B) saves 19 clocks on this
one-bit decision but adds 75 flip-flops and 28.5% mapped area to the test
lane. No required protocol has demonstrated a deadline that needs B.
At 50 MHz the [working budgets](../../docs/feasibility/2026-12-15-pex-competition-plan.md)
are about 434 clocks per UART bit and 500 per I²C bit. The 25-clock SPI
half-period is tighter, but the controller originates the clock and can
schedule its outputs ahead. These budgets alone do not prove any firmware
meets timing. Reconsider B if a real peer requires an input-dependent
turnaround that A misses and B can express.

## Reproduce

From the repository root using [the OSS CAD Suite](../../tools/setup.md)

```sh
source ~/tools/oss-cad-suite/environment
cd demo/architecture
make test
make synth LIB=/path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib
```

The Makefile defaults to the local IHP flow cache. The run used Icarus 14
(2b8d42dc0), Yosys 0.70+219 (5053d0e26) and Liberty SHA-256
`34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad`.
Simulation prints misses per K. Mapping logs are in `build/map{0,1}.log`.

## Deadline sweep

[reply.sv](reply.sv) implements one synthesizable execution lane with even
or odd issue, two-flop inputs, 32-bit time, one action slot and minimum
lead two. [tb.sv](tb.sv) supplies the instruction at PC. Both implementations
must commit the selected OUT and OE through the same mask and ownership
checks exactly K clocks after synchronized capture. The checker inspects
every cycle, including the zero-mask sample commit in A. A wrong value,
early drive, extra commit or unexpected fault fails the test.

Drive data on pin 1 before cycle 0 and keep it stable through the entire
trial, including the sample at CAPT+5. Raise pin 0 at 1.25, 3.75, …,
18.75 ns after the edge ending cycle 7. At 20 ns per cycle, all eight
phases first sample at edge 8 and capture at 10. Cross each phase with
both data values and both issue parities, giving 32 trials per K.

| Path | Sweep down from K=32 | First misses | Smallest K passing all | Strobe to register at that K |
|---|---|---|---|---|
| A · scheduled | 496 late / 896 trials | 16/32 at 20, 32/32 at 19 through 5 | 21 (420 ns from capture) | 461.25–478.75 ns |
| B · prepared | 64 late / 1,056 trials | 32/32 at 1 and 0 | 2 (40 ns from capture) | 81.25–98.75 ns |

All 1,952 outcomes matched the assertions. Late cases are intentional
negative tests. A stops at K=5 because its second offset is unsigned K−5.
B rejects K below two when arming. The digital phase sweep excludes
metastability, physical setup and hold uncertainty and pad delay.

**A** uses 16 words including two parking loops. ARM takes one issue slot
and takes effect the following cycle. WAIT consumes the match at CAPT
or CAPT+1. AT samples at CAPT+5, the earliest offset with two clocks of
lead for either parity. Stage the mask while waiting. INB executes at
+6/+7, followed by STSR, CMPI, JZ, two immediate staging instructions and
the final AT at +18/+19. Both branches cost the same. The general
instruction path allows computation after capture. This listing assumes
a fresh zero SR and mask per trial. For repeated service, clear SR and
mask and return to WAIT. ARM remains active with one capture slot, and
another sample AT must wait until after the pending commit. The listing
measures isolated response latency, not sustained throughput.

**B** retains A and adds one blocking `0xb001` instruction and a parking
loop. Eight halted harness writes (eight clocks, excluding host transport)
supply OUT0, OE0, OUT1, OE1, mask, K low, K high and a three-bit selector.
After one issue slot the next synchronized rise can select and enqueue a
reply independently of parity. The match wins at REF+P3, updates REF to
CAPT+K and disarms. Timeout releases the reservation and sets REF to the
expiry. Keep P3 fixed during execution. An unchanged descriptor can be
re-armed in the first issue slot strictly after commit D, at D+1 or D+2.
Allow another cycle for the arm to take effect. Changing the pair requires
stopping and rewriting. B only accelerates precomputed choices.

Directed checks cover timeout at CAPT−1, CAPT and CAPT+1 on both parities,
blocked sample reads, illegal B in A, partial descriptor, collision, stop
invalidation, single firing and re-arm with opposite data. Adopting B
would also require versioning the opcode and descriptor interface and
testing decoder, assembler, model, host and cross-context isolation.
The production ISA remains unchanged.

## Implementation cost

| Path | Mapped cells | FF | Cell area (µm²) | ABC delay | 1 / delay |
|---|---:|---:|---:|---:|---:|
| A | 1,907 | 246 | 28,375.9 | 5.605 ns | 178 MHz |
| B | 2,504 | 321 | 36,455.0 | 5.982 ns | 167 MHz |

Same CMOS5L typical 1.20 V, 25 °C library, 20 ns ABC target,
`sg13cmos5l_buf_1` input driver and 10 fF load. Both include WAIT P3
and the scheduler. B includes descriptor storage, validation, selection
and arbitration. The reciprocal of ABC's combinational delay is a rough
frequency estimate. It omits sequential timing, clock uncertainty and
routing. These isolated SystemVerilog subsets have a four-bit PC and
fixed rising strobe, and exclude the second context, instruction memory,
host, full decode, physical pin mapping and event overrun logic. Area
and frequency cannot be extrapolated directly to the Hardcaml chip.
