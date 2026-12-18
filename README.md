# PEX · programmable protocol emulator

PEX is a Hardcaml design for Tiny Tapeout on IHP SG13CMOS5L. Two alternating contexts share 128 × 16 bits of instruction memory. Input capture and scheduled pin updates run every clock. A host loads the programs over SPI.

In the [I²C replay](demo/i2c/README.md), two revisions of a controller deliver the same byte, `0x96`. With the same stretch request, the first payload clock stays high for 2.561 µs on the older controller and 5.001 µs after the fix. One context implements the target. The second detects the short pulse. The measurements come from digital simulation.

## Run locally

Follow [tool setup](tools/setup.md) first. With the OCaml switch, simulator and Python environment active, run these commands at the repository root.

```sh
dune runtest
dune build @gen
(cd test && make -B && python -m cocotb_tools.check_results results.xml)
python demo/i2c/run.py
python demo/i2c/run.py --pex
make -C demo/architecture test
```

Edit [Hardcaml](hw/top/) or [firmware](fw/) and run `dune build @gen --auto-promote` to regenerate Verilog, images and specifications. Review the generated diff and repeat the checks.

* [Pinout and first SPI transaction](docs/info.md) · [Host registers](spec/host.md) · [ISA](spec/isa.md)
* [Scheduled and prepared response comparison](demo/architecture/README.md)
* [8×4 flow and physical verification](docs/log/flow-migration.md)

The examples exercise one UART byte in each direction, one SPI mode 0 exchange and one addressed I²C write. They are test programs, with the rates derived from a 50 MHz design target.
