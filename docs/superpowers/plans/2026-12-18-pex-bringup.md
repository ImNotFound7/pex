# PEX bring-up implementation plan

**Goal** — Reproduce a timing defect, compare reply paths, migrate the flow and replace the counter with programmable RTL.

**Architecture** — Hardcaml generates one 16-bit processor with two alternating contexts, independent event and output hardware, and host SPI. Firmware drives every protocol example.

**Stack** — Hardcaml v0.17, Icarus, cocotb, Yosys and the Tiny Tapeout IHP flow.

**Design** — [Competition plan](../../feasibility/2026-12-15-pex-competition-plan.md), engineering PDF and spec/{isa,host,experiment}.md.

## Constraints and review focus

Preserve the top pinout, 8×4 CMOS5L and the firmware-only protocol boundary. Test the initial falling edge before I²C data, both slot phases, deadline ties, short SPI transfers and the 128-word FF address limit. Record measured evidence separately from physical targets.

- [x] In demo/i2c, run the pinned OpenCores pair with an independent peripheral and assert normal versus stretched high widths.
- [x] In demo/architecture, compare valid response latency for both reply values and input phases. Measure implementation cost and decide based on required protocols.
- [x] Update info.yaml, src/config.json and CI for the current flow. Check wrapper compatibility and synthesis. Track the physical result separately in the [flow log](../../log/flow-migration.md).
- [x] In hw/top and hw/imem, integrate the host, decoder, contexts and pin mapping. Replace counter tests in hw/top/test and test/test.py. Load, read back and execute programs via real pins. Verify blocked sample reads, open-drain release, late cancellation, timeout equality and FIFO effects.
- [x] Assemble examples from fw, check generated src/project.v and host specifications with dune build @gen, run dune runtest and pin-level tests, then synthesize the integrated top. Document reproducible commands and remaining physical limits.
