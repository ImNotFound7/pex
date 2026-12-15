# PEX · Can a firmware test tell two chip revisions apart?

**Competition recommendation · 15 December 2026 · 180 team hours through 11 January 2027**

This is a proposed change of direction for the competition. The [October design](../superpowers/specs/2026-10-21-pex-design.md) and generated specs remain untouched. All performance figures below are targets or calculations unless linked to a run.

## The bet

Keep the programmable Hardcaml chip. Give it a job a hardware engineer could hand to a colleague.

> A controller returns the right byte. Did the clock still meet its timing requirement? Load PEX as a target on one lane and a timing checker on the other. Change just one low interval. Find a case that separates a published controller revision from its fix. Save it as a regression anyone can rerun. Now change the protocol without changing a gate.

The most compelling possible result is a **successful byte transfer with a broken clock pulse**. Lead with it only if measured. A reproduced timing defect with a visibly failed transfer is still useful. Credit the upstream author for the original fix.

Use the **same PEX image and experiment** against each revision. Each run starts from its own reset and follows that controller's edges. Absolute replay of a recording from one revision could drive at the wrong point in the other. Matching the event and the requested response offset is what makes this test portable.

The second demonstration is equally important. After freezing the chip, give someone outside the RTL team the assembler, documentation and a previously undisclosed protocol. Show exactly what they changed and what they could not do. That is the direct test of generality.

## Why change direction now?

[Jane Street's rules and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/) put post-fabrication flexibility first and give the explanation substantial weight. There is no fixed weighting or required protocol rate. The [Tiny Tapeout competition page](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/) describes roughly four planned selections. The deadline is **18 January 2027 at 23:59 AoE**, or **19 January at 17:29 IST**. Target submission on 11 January if the form is open. Check registration, team contact and the form now, then daily in the final week. One public entry per team. Do not rely on individual architecture feedback from the organizers.

The [same authors' earlier FPGA judging retrospective](https://blog.janestreet.com/advent-of-fpga-challenge-2025-results/) valued teachable technical write-ups, debugging and real demonstrations. That is context, not an extra rule. Jane Street has described [reviewing hardware behavior through waveform diffs in CI](https://blog.janestreet.com/using-ascii-waveforms-to-test-hardware-designs/). A small failing test and readable before/after diff are plausible fits. Adoption inside Jane Street is unknown. Test the value with an outside engineer.

### What exists at local revision 8ea6fe1

| Evidence | Decision |
|---|---|
| [Hardcaml top](../../hw/top/pex_top.ml) still drives a counter. [G0](../log/G0-flow.md) measured that counter on 6×4. | Budget for the processor, host peripheral, integration and verification. None of the counter's slack proves PEX closes. |
| [ISA](../../spec/isa.md), [assembler](../../tools/asm/pex_asm.ml), [host protocol](../../spec/host.md), [experiment JSON](../../spec/experiment.md), [memory](../../hw/imem/imem.ml) and unit tests exist. | Keep these assets. A register map is not a working SPI interface. A serialized experiment still needs a runner and an observable verdict. |
| The [FF probe](https://github.com/ImNotFound7/pex/actions/runs/40278682555) passed GDS, precheck and gate tests. The [SRAM build](https://github.com/ImNotFound7/pex/actions/runs/40278682400/job/121426898090) stopped on 29,297 Magic DRC errors before precheck. | Start at 128×16 FF. The failure does not establish where the markers are. Recheck on the current flow. |
| [Project metadata](../../info.yaml) still requests 6×4 and the [workflow](../../.github/workflows/gds.yaml) uses the old action. | Move to 8×4 on IHP SG13CMOS5L. Diff the [current template workflow](https://github.com/TinyTapeout/ttihp-verilog-template/blob/main/.github/workflows/gds.yaml), including `ttihp27a`, precheck, GL and config. Record actual resolved revisions. |

The October estimate was 242 hours for the full project. Some groundwork is done, but the old December feature freeze has passed. At the confirmed lower bound, two people have about 90 hours each, roughly 23 hours/week per person. The main risk is the integration time left after the last RTL change.

### What already has competition

[XMOS timed ports](https://www.xmos.com/download/The-XMOS-XS1-Architecture%281.0%29.pdf) predate PEX. [Tempo](https://github.com/satyaammu93/jane-street-asic-2026) describes dual programmable engines and event capture. [TSE](https://github.com/Sameerakhatoon/Jane-Street-Protocol-Emulator-ASIC-Competition) describes timing checks, threshold sweeps, compiler analysis and formal verification. [Sophos](https://github.com/OliverKlug/sophos-protocol-emulator) advertises capture/replay. These are public descriptions, unverified here, and only a sample of the field. No claim of priority is warranted.

The defensible contribution is a **working, falsifiable experiment**. Two firmware programs jointly apply and check an intervention. A third party can challenge the verdict from the pins, change the peer, then reuse the same hardware for an unfamiliar interface. If ordinary scripted playback or a byte checker performs equally well, report where PEX adds no value.

## Alternatives considered

| Direction | Useful result | What could sink it | Call |
|---|---|---|---|
| Original EEPROM timing map plus a demonstration controller | Characterize one device on a bench | A sweep can yield a flat map. A seeded fault in our own controller is weak external evidence. | Keep a small map as a diagnostic. |
| Learn a peripheral from traces and generate its replacement | Substitute for an unavailable sensor during board bring-up | Passive traces miss state, turnaround and unseen commands. A credible learner needs active queries and an independent test set. | Strong follow-on project. |
| Two physical devices in parallel with a differential comparator | Compare a replacement part with an incumbent | Shared stimulus is easy on SPI. I²C stretching changes the timeline and shared wires can hide disagreements. | Use separate event-relative trials. |
| Timed-automata compiler or a small reconfigurable fabric | Express protocols in rules, reject impossible schedules | New backend, new proof obligations and little reuse of today's assembler. Other entrants already invest here. | Keep a simple assembler and publish cycle budgets. |
| USB, Ethernet or a trading-data decoder | Technical depth or a recognizable application | Tight timing and extra physical requirements, or a demo dominated by hardwired packet parsing. Little evidence of flexible I/O per hour. | Omit from this submission. |
| **Programmable target plus a firmware observer and a real historical regression** | Detect a failure invisible to payload tests, then replay it for the fix | The historical case could fail to separate, and the observer shares a clock with the driver. | **Choose this. Test the case before building around it. Require an independent oracle.** |

## First experiment · spend six hours before betting the project

Use Richard Herveille's OpenCores I²C controller. I checked the [comparison](https://github.com/freecores/i2c/compare/48d70f0d7bff743b258832ec728bec203c431bd6...8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e). The revisions differ by one commit, only in `rtl/verilog/i2c_master_bit_ctrl.v`. The [Verilog patch](https://github.com/freecores/i2c/commit/8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e) changes when the divider pauses while a target holds SCL low. The old counter can count down during the stretch. The fix pauses it earlier. The historical behavior has **not yet been reproduced here**.

1. Pin both SHAs, includes and simulation timescale, preserve upstream notices and keep the DUT outside the submitted chip. Compile separate simulations with the same harness. Use the unmodified controller stack for the final transaction. Start with a single bit-controller command if needed for diagnosis.
2. Model a pulled-up wired-AND bus. Start near 80 kHz to leave room above the Standard-mode high minimum. With a 50 MHz DUT clock, try prescaler 124 assuming five divider phases per bit. One phase is 125 clocks or 2.5 µs. Two high phases give about 5 µs. Losing most of one should be visible. Confirm the actual cadence from the waveform before accepting these estimates.
3. Write a byte to 7-bit address 0x50. ACK the address, then extend the SCL low interval immediately after the ninth falling edge following the first data-clock rise. Verify the next rise clocks payload bit 7. Begin holding while SCL is already low. Release after the controller would have released. Keep SDA valid. Compare the next observed high interval in each revision. Also decode the address, byte, ACKs and STOP.
4. First use a simple independent testbench target. Run both revisions without stretching, then add 0–5 µs beyond the baseline low time in 0.25 µs steps. Sweep start phase and inspect the actual drive enables. Use the pins for the verdict. A successful pilot gives a clean no-stretch control on both, then a clear short pulse only on the old revision. The DUT's internal counter explains the result afterwards.
5. If both fail, check edge indexing, prescaler, pull-up model, timescale and transaction legality. If no clean split by hour six, retain the harness and use an explicitly labelled mutation that advances the divider during stretching against an unchanged baseline. Never imply a new upstream discovery. If even the baseline is ambiguous, switch to a UART receiver with a labelled missing stop-bit check and keep the same paired experiment method.

[NXP UM10204 Rev. 7, Table 11 and timing diagram](https://www.mouser.com/pdfDocs/UM10204.pdf#page=48) gives 4.0 µs minimum SCL high and 4.7 µs minimum low for Standard-mode. Check other constraints too, especially data setup, ACK validity, rise and fall. A thresholded digital capture by itself cannot establish electrical compliance.

**Pilot decision rule.** For measured width w, establish a conservative error bound U for comparing the decoder with synchronized observations. Include capture resolution, clock accuracy, threshold uncertainty and the uncertainty in the difference between the two synchronized edge delays. In the ideal digital pilot reserve at least two PEX clocks (40 ns at 50 MHz) and add any other model error. Require w_old + U < 4 µs and w_fixed − U ≥ 4 µs, with both controls passing by the same margin. Require the observer to agree outside that band. A 3.99 µs pulse counted as 200 clocks is inconclusive at that margin. A disagreement outside the band blocks the claim and needs investigation. If U cannot be justified on a board, report raw digital observations only. Do not force a pass by discarding inconvenient phases.

If the pilot switches to UART, move the observer and paired regression to UART. Retain only a basic 100 kHz I²C target write, address ACK/NACK and STOP against a simple independent controller. Drop the stretch study and I²C timing observer in that branch. If even basic I²C cannot be verified, disclose the gap. The same generality test still applies.

## The chip that makes this useful

```text
host SPI → halted load and readback → common instruction memory
                                        ↓ alternating slots
shared cycle count → context 0 · target firmware → timed open-drain pins ─┐
                   → context 1 · observer      ← synchronized bus  ←────┴─ DUT
                              ↓ result FIFO and sparse markers
          host result + independent pin capture → replayable regression
```

Both contexts are general purpose. The observer has no drive ownership in this test. They can instead run UART TX and RX, or two unrelated programs. No I²C decoder, fault pattern table or test-specific comparator in the ASIC.

- Keep the 16-bit word, 32-bit time, two slots per round, two-flop input synchronization, one pending action per context, mask and ownership, parameters, explicit timeout, sticky errors and bounded FIFOs. Target 50 MHz, fall back to 25 MHz only with all rates and thresholds recalculated. Use the extra tile budget first for program space or useful recorded evidence if measurements justify it.
- Firmware arms an event before it can occur. `WAIT` anchors the reference to the synchronized capture, even if execution resumes later. `AT` snapshots an action for reference plus offset. A missed deadline invalidates the trial. The commit labelled D updates the output at the edge ending D. Its new state is visible in D+1. Never equate internal timestamps to pad timing.
- Context 0 implements an address-selective target, with positive and wrong-address tests. On the selected falling edge it schedules a low drive early in the low phase, then release relative to that first deadline. If the asserted delay is A and desired release offset R, the second increment is R−A. Recheck the low phase at the pins. A release command does not guarantee an immediate observed rise.
- Context 1 counts SCL edges from a known idle start. Arm `either` once before the burst. After consuming the selected rise, wait for the fall with timeout H−1, where H = ceil(4 µs × core frequency). For 50 MHz H is 200. A fall at +199 is short, +200 is allowed. The event wins equality. On timeout, still require a subsequent fall within a separate finite bound. A stuck-high bus must never pass. Check the timeout/capture coincidence in RTL, including events at T that become visible to the slot one cycle later.
- Use a byte result for the verdict and sparse `MARK` diagnostics. The default eight trace entries cannot hold a transaction. The mark timestamp is an instruction time. Obtain exact independent widths from raw bus edges. Keep the observer armed through the selected fall, then disarm. Bound every wait and let the host recover a wedged test. Overruns invalidate results.

### Resolve these contract issues before RTL freeze

| Issue in the drafts | Proposed resolution and test |
|---|---|
| October §8 suggests `OUTB` shifts, while the [candidate encoding](../../spec/isa.md) says it only stages. | Use the encoded behavior. Test a non-palindromic SPI byte in both bit orders. Count the shift exactly once. |
| `AT` can be pending when firmware reaches `HALT` or another stage. | Specify cancellation on halt, reset and fault, with priority over commit. Wait for the last required action before halting. Check blocked retries never change REF. |
| A synchronous capture at timeout can lose to a slot reading stale state. | Include the current match in arbitration or defer the timeout decision. Cover T−1, T, T+1 at both slot phases and across wrap. A post-timeout capture must remain available. |
| The experiment and host docs reverse RX/TX names. The host status field has no separate firmware fault code. | Use host push → firmware pull and firmware push → host pop everywhere. Use FIFO data for DUT results. Define explicit firmware fault reporting or reject that opcode for the release. Update generating OCaml and fixtures together. |
| An exact `Run_cycles` via host SPI is unrealistic on a free-running board. | Keep it for simulation. Add a bounded run-until-halt step to the experiment generator for portable cases. Start both contexts together, verify readiness before starting the DUT, poll for completion and read status before clearing. Use a host timeout only as a watchdog. |
| The FF array truncates an 8-bit address to seven bits. Reset does not initialize program storage. | Reject oversized images and out-of-range entry, branch or fetch addresses before aliasing. Fill unused slots with a trap on load, read back, then start. Require reset and reload after deselection. |

### Firmware targets and proof of flexibility

| Firmware | Minimum evidence | 50 MHz working budget |
|---|---|---|
| UART 8N1 at 115200 | Send and receive, independent baud source, back-to-back bytes, invalid stop | ~434 clocks/bit |
| SPI controller | Mode 0 at 1 MHz, simultaneous TX/RX, independent target, vary bytes and CS gap. Add modes 1–3 before increasing speed. | 25 clocks/half-period, only 12 guaranteed slots per context before overhead |
| I²C target and checker | 100 kHz baseline write, selective address ACK/NACK, stretch, STOP. Historical comparison at its independently validated rate. | 500 clocks/bit at 100 kHz |
| Unseen protocol | A new stateful exchange on the frozen netlist, with two input-dependent outcomes and a timeout | Publish measured event-to-action latency and memory occupancy |

For each pair, assemble ≤128 total words and publish a listing, worst path to each deadline, queue refill and all tested phases. At provisional minimum lead 2, the next already-blocked action needs up to 4 clocks between commits at two-slot issue. Actual code, sampling and synchronization add latency. Reduce rates before weakening checks.

**Blind test procedure.** Before freeze ask a teammate outside core design or an independent volunteer to seal a small, documented digital protocol and an independent reference peer. Limit it to available pins, no analog PHY, minimum edge separation 2 µs and a short bounded transaction. Give them the timing and storage limits, no opcode requests. After tagging the RTL, reveal the brief. Allow four hours to write firmware from the docs. Record elapsed time, edits, actual negative cases and unsupported behavior. Hash generated Verilog and reuse one compiled netlist across all demos. No rebuild between programs. Any required RTL fix breaks the blind claim. Retest under a fresh brief or disclose it.

If nobody is available, publish a **known fourth protocol**. My first choice is an MDIO Clause 22 read responder for an FPGA engineer bringing up a network interface before the PHY board arrives. Follow the [TI management-interface timing example](https://www.ti.com/lit/ds/symlink/tlk3132.pdf#page=32). Start with a slow 100 kHz management clock and full preamble. Match a PHY address, decode the register index, release the first turnaround bit, drive the second low and shift 16 bits. Return distinct values for two registers, remain silent for another PHY address, and recover from an aborted frame. A second run changes the emulated link state through a parameter. Verify bus ownership at turnaround. This is management-interface emulation only. It tests a real board bring-up use case without a high-speed Ethernet datapath. It cannot count as a blind challenge now that it is named here.

If time is short, implement a pulse-width request/reply with one shared open-drain pin, short/long symbols, turnaround and parity. Return distinct data for two commands, reject bad parity and time out on silence. This fallback is weaker. A scripted output pattern alone earns no generality claim.

## How to turn a sweep into a reusable regression

1. Run the unchanged PEX RTL against each pinned Verilog DUT via cocotb and Icarus or Verilator, with real SPI loading. Use Hardcaml Cyclesim separately for PEX unit tests and a small example peer. The third-party Verilog controller needs mixed RTL simulation. Rewriting it in OCaml would erase the evidence.
2. Record a no-stretch run at each phase. Pick **one common** nominal release reference for both revisions after checking baseline agreement. Grid the release offset and relative phase, with identical parameters for each pair. Exercise both slot parities and eight subcycle offsets using simulation time precision. Add neighboring single-clock values around changes. Do not assume monotonicity.
3. Accept a pair only when stimulus, bus alignment, completeness and emulator health check out. Require an independent decoder using only resolved SCL/SDA and external timestamps. Check the full transaction and the designated pulse separately. Compare the firmware verdict against that oracle. Missing edge, missing evidence, invalid stimulus, emulator fault, uncertain measurement and DUT failure are distinct outcomes. Report all counts.
4. Keep a **pair of tests**. The control passes both revisions. The intervention changes only release timing and separates them. Prefer the center of a contiguous interval that separates across all tested phases. Strip optional bytes or waits one at a time, rerunning both revisions after each removal. Publish the search domain and attempts. Claim a reduced case only. If separation is phase-sensitive, include the exact phase and report that limitation.
5. Archive one immutable experiment JSON per stimulus and a separate run manifest with hashes of image, netlist and DUT, pins, clocks, reset, phase, simulator, raw capture, status, decoded verdicts and first differing interval. Keep data outside the closed JSON schema. Allow a single command from a clean checkout to reproduce both controls and both interventions. A deliberately too-late PEX program must produce an invalid run, never a DUT accusation.

**Expected presentation, illustrative only**

```text
                         baseline       extended low
controller before fix    passes         short SCL high
controller after fix     passes         passes
PEX deliberately late    invalid        invalid
```

Add the actual payloads, pulse widths with uncertainty and an aligned waveform crop. If the payload-only check already detects the fault, say so. Compare with a fixed-time stimulus by varying the controller's start delay. Count correctly targeted interventions, invalid runs and changes required to replay. A competent simulator can also do this. PEX earns its silicon by making a responsive, host-independent test portable to physical pins. If there is no bench result, that portability remains a hypothesis.

### Hardware route with a firm cutoff

Borrow first. By 20 December establish a working FPGA build and access date, or move the board off the critical path. Prefer one board with enough logic after synthesis, suitable 3.3 V GPIO, clock, host SPI bridge, external pull-ups and independent capture. A single FPGA can host PEX and one controller at a time on **separate** GPIO pairs connected externally. Use a second clock source if available. A common-clock loopback is useful but proves less. External wiring, voltage levels and pull-ups must match board documentation. Check that the lines are released before enabling either endpoint.

Repeat the two selected cases on both revisions across 20 fresh resets each. Report every attempt and whether the same image, relative offsets and outcome classes survive. Use a scope for threshold-based timing claims. For a logic analyzer publish sample interval, threshold limits and a conservative uncertainty band. Mark borderline cases inconclusive. With no board, use two simulator clocks, phase sweeps and an independent digital checker. Label results RTL or gate-level. Never report FPGA or ASIC measurements from simulation.

## Verification and physical acceptance

- Write a small independent Python model from the agreed instruction semantics. Compare commits, enables, samples, event/timeout outcomes, FIFO effects and faults against generated RTL. Target 1,000 saved-seed short programs plus directed boundary cases. Report reached instructions and cross-coverage, save failures, and keep known-bad mutations as negative controls.
- Prove or bound three properties first. Open-drain outputs cannot drive high and reset/fault releases bidirectional lines. An accepted action commits once at D unless cancelled, and a late attempt cannot schedule a delayed write. Changing the passive context cannot change the active context's pin stream given identical mapped inputs, global time, reset, slot schedule, program words fetched by the active lane and active host operations. Exclude feedback through the DUT. Cover the triggering cases and require a matching planted error to fail each check. State the exact bounds and assumptions. Never equate a bounded pass with an unbounded proof.
- Test real host frames including aborted bytes, partial pops, invalid config, writes during execution, full/empty FIFOs, simultaneous commits and reset mid-transfer. Independently measure MISO timing before publishing a host speed. Require a negative control for the observer off-by-one and the wrong target edge.
- Run the official flow early, with a full design by 27 December. Record design revision, tile geometry, standard-cell and macro area separately, worst setup and hold over corners, routing, DRC, LVS, antenna, precheck and GL tests. Keep `clock_hz` and clock period consistent. Run actual host-loaded firmware on the routed netlist, including the distinguishing case. Verify no simulation-only top or initialized RAM assumption.
- Spend at most four team hours on SRAM recovery within the physical budget. Only proceed for program capacity or a demonstrated area problem. Follow the [official example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) and [FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/). Localize every Magic marker before relying on the macro exception. Check power-stripe extension, unmodified views, IR connectivity, KLayout, LVS and precheck. Otherwise retain FF and shorten firmware.

## Calendar and ownership

These are spending caps, not time guarantees. A owns processor integration and physical closure. B owns the independent test harness, firmware and demo. Split the interface at the decoded host transaction. Review each other's changes daily. Add another contributor to the board or blind test before expanding the core.

| Dates · IST | A · hours | B · hours | Exit criterion |
|---|---|---|---|
| Dec 16–18 | 10 · update template, FF probe, settle timing and load contract | 10 · six-hour historical pilot, oracle and first firmware budgets | Raw control/patch traces or labelled fallback. New flow starts. |
| Dec 19–23 | 17 · fetch, execution, scheduling, event capture, output control | 17 · model, host SPI framing RTL and loopback, UART and SPI programs | Load from pins, run UART and observe at least one reactive commit. |
| Dec 24–27 | 15 · integrate host registers, queues, pins, status and generate full GDS | 15 · I²C pair, independent decoder, timing and negative tests | Both lanes run through the wrapper. Full design in route. |
| Dec 28–Jan 1 | 16 · closure, formal properties, fix integration, freeze RTL | 16 · paired trials, replay command, differential tests | One reproducible separation or disclosed fallback. Freeze by Jan 1. |
| Jan 2–6 | 16 · GL regressions, final flow, optional board bring-up | 16 · held-out protocol, results, optional bench repeats | Frozen build reloads all supported programs. Evidence indexed. |
| Jan 7–11 | 16 · fixes, rerun and release | 16 · clean checkout, write-up, video, submission | Public revision, passing reports and verified submission receipt if portal open. |
| **Total** | **90** | **90** | Reserve at least 10 of the last 32 hours for failures. |

**If behind:** drop the board effort if access slips, then extra SPI modes, deeper trace, video polish and optional speeds. If host integration slips on Dec 23, freeze a documented subset with halted writes, readback, start/halt, status and byte results. Reject unsupported commands explicitly. If no full route by Dec 27, stop feature work and prioritize wrapper, clock closure and tests. If two contexts cannot close even at the lower target, use one active context plus the independent observer off chip. Withdraw all on-chip checking and isolation claims in that case. Keep current source definitions, generated files, assembler, fixtures, host and docs consistent with the selected subset.

**Changes proposed to the October commitments.** Move full I²C controller and EEPROM semantics, SPI target, automatic general minimization, full three-backend library, PIO benchmark and a large board map beyond the guaranteed release. Keep one useful Hardcaml example. If extra time appears, first obtain independent replication, then add SPI target or I²C controller. A small honest release with working reloads, real peer tests, clear explanation and passing precheck is the minimum. Do not imply the old acceptance list passed.

## Make it easy to judge and easy to defend in an interview

1. Open the README with a measured result, the two traces aligned on SCL rise, and one command to reproduce. Include a table linking every claim to firmware, test, result and evidence level. No setup-dependent video as the only proof.
2. In 90 seconds, show control → old fails → fixed passes → emulator error rejected → reload unseen firmware on the same netlist. Show the GDS run and a limitation. If the blind test fails, show the failing requirement.
3. Publish the architecture and ISA, assembler, example programs, timing worksheet, host wiring, verification methodology, AI usage and human review, upstream notices, version pins, final run links and team contributions. Have an outsider reproduce from a clean clone and record time and issues.
4. For the résumé use only completed personal contributions. Example template — “Designed [owned blocks] of a Hardcaml protocol emulator, closed IHP CMOS5L timing at [MHz] and verified [N] firmware protocols on one routed netlist.” A second bullet can quantify how many valid paired tests distinguished the revisions and how quickly a reviewer reproduced the regression. Distinguish routed, selected, fabricated and tested on silicon.

**First working session:** A starts the current 8×4 FF run and resolves the time/host contract. B pins the historical pair and saves a no-stretch waveform. Meet after six hours with traces and a go/no-go decision. No new chip features until the test has a clear verdict.
