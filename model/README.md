# PEX reference model

A cycle-exact Python model of the PEX shared core (two contexts, timed actions, event
units, pins, FIFOs, trace), written only from the [October design](../docs/superpowers/specs/2026-10-21-pex-design.md),
the contract table in the [December plan](../docs/feasibility/2026-12-15-pex-competition-plan.md), the
settled edge cases (its section 4.7, first written as a separate document) and `spec/`. Its author had no
access to the hardware sources, so a disagreement between the two means a bug in one of them or a hole in the spec.
The first comparison found such holes, and the 16 rules in [design section 4.7](../docs/superpowers/specs/2026-10-21-pex-design.md#47-settled-edge-cases) (cited as C2.n) settle them. They were drafted by someone
who had seen the RTL and mostly record its behaviour, so agreement on those points is by definition, not independent
evidence. [How to compare it with the RTL](../test/README.md). Host actions are plain method calls: the SPI framing,
register addresses and the `Step` control byte are not modelled.

## Run

    python -m pytest model/tests -q      # from the folder that holds model/ and spec/

Standard library only (pytest for the tests). The decoder reads `<parent of model/>/spec/isa.json`.

## API

```python
from pex_model import Pex                # with model/ on sys.path
p = Pex(image, config, params=((0,)*4, (0,)*4), s=2)   # JSON forms of spec/experiment.md
p.start(mask); p.halt(mask); p.push(c, byte)           # act DURING the next step
p.clear_faults(mask)                                   # complete at once
uio_out, uio_oe, uo_out = p.step(inputs)               # one cycle: pins DURING that cycle
p.now; p.running(c); p.fault(c); p.fw_fault(c); p.flags(c)
p.pop(c); p.trace_pop(c)                               # complete at once; trace: (tag, time24) or None
p.state(c); p.history                                  # debugging and coverage
```

- `inputs`: bits 0-7 = `uio_in[0..7]`, bits 8-12 = `ui_in[3..7]`.
- `start`, `halt` and `push` called before the step of cycle k are evaluated on the state at the
  start of k and take effect at the edge that ends k. So after `halt` that step still returns the
  running pins, and after `start` it is the step after it that is the first cycle of the run (with
  NOW = 0 if nothing was running). `running()`, `fault()`, `flags()` and `state()`
  change only after the step. Several calls before one step add up; `start` and `halt` of one
  context before the same step cannot happen over SPI and are not defined.
- `history`: `(cycle, ctx, address, word, id, completed)` per execute slot. `id` is the
  `isa.json` id, or `"illegal"` (undefined word) or `"out_of_range"` (address >= 128, `word`
  reported as 0xFFFF). `completed` is False if the instruction blocked or faulted (`halt`
  and `fault` complete). A slot suppressed by a host halt has no entry.
- Extra to the requested API: `p.host_error`, set by a rejected `start` (after its step) or a bad mask (at the call).
- Malformed input raises `ValueError`. Values that fit their register but are illegal
  (open-drain on `uo_out`, input map 13..15, entry >= 128) give `HOST_CFG` at start.

## Spec ambiguities and the reading chosen

Design section 4.7 settles most of the original list and overrides the other documents.
If a rule there changes, the tests that cite `C2.n` change too.
Only what remains open is listed here; items marked `# SPEC?` in `core.py` unless noted.

1. **Levels and EVENT_OVERRUN** (design 4.3, "another match while captured = 1"). Open concern,
   raised with the owner. A level that stays true matches every cycle, so it overruns the cycle after
   its capture, and `high`/`low` set the flag in nearly every run. Alternatives: levels never
   overrun, or only when they become true again. *Chosen:* literal. Probably a spec defect.
2. **Host pop, trace_pop and clear_faults against firmware in the same cycle** (C2.10 and C2.16
   name only push, halt and start). Example: host pop and firmware PUSH in one cycle with the TX FIFO full; by
   analogy with C2.10 the PUSH should block. *Chosen:* these calls are complete before the next
   step, so that PUSH succeeds. To model an action at the edge ending cycle k, call it after step k.
3. **ARM** (4.3). *Chosen:* `arm none` clears `captured` like any ARM. A match of the old condition
   in ARM's own cycle is still traced or counted as overrun before ARM clears `captured`
   (alternative: ARM suppresses it).
4. **Running context before its first commit** (4.5). *Chosen:* pins stay in the halted state.
5. **Open-drain on an unowned `uo_out` pin** (host.md). *Chosen:* HOST_CFG all the same.
6. **Several pushes to one FIFO before one step** (C2.10; not marked). Not possible over SPI. *Chosen:*
   accepted in order up to the room at the start of the cycle, the rest dropped with the flag.
7. **State left by a faulting CALL or DJNZ** (C2.6; not marked). Only visible in `state()`: the link
   or the decremented register is written before the out-of-range target faults.

Wording only: "S = clocks per context slot" (3.1) contradicts the listed cycles, where S is the period of
a two-context round (the cycles are used); the SR "bit counter" (3.2) has no reader and is not modelled;
3.2 puts a `sample` bit in staging, isa.md in the AT word (isa.md is used).

## Open concerns about the settled rules

The model follows the rules as written; the first two are with the owner.

- **C2.7** makes a MARK that happens to coincide with an input event set TRACE_LOST, which 4.6 lets
  invalidate a run. For asynchronous inputs that depends on phase, so EVENTS runs with MARKs can turn
  invalid at random. Two entries per cycle, or delaying the MARK, would avoid it.
- **C2.4** removes the option of queueing the next sampling AT and then reading the previous sample:
  INB now waits and returns the new one. Firmware pipelined that way changes meaning without a fault,
  or runs into LATE later.
- **C2.11** makes the same program see different leads. The first instruction of ctx0 has lead n-1 for
  `at +n` in a fresh run (REF = 0 is the first cycle itself) but n-2 or n-3 when it joins (REF is the
  cycle before the first). With S=2, `at +3` as first instruction is accepted in a fresh run and LATE
  when joining. Firmware that must work both ways should start with SYNC.
