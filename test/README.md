# Pin-level checks

Install [the simulator tools](../tools/setup.md) and activate the Python environment. From this directory run

```sh
make -B
python -m cocotb_tools.check_results results.xml
```

The tests drive the same SPI pins on RTL and mapped gates. The host helper writes and reads back all 128 words, filling unused addresses with illegal instructions. The suite checks malformed transfers, memory boundaries, trace consumption, step time, fault handling, independent contexts, SPI transfer timing, duplex UART and the 199/200/201-clock I²C boundary.

For a mapped netlist use the [flow instructions](../docs/log/flow-migration.md). For a controller connected to the bidirectional pins run the [OpenCores replay](../demo/i2c/README.md).

## Comparison with the reference model

[`model/`](../model/README.md) is a second implementation of the processor in Python, written from the specification without access to the RTL. From the repo root run

```sh
python -m pytest model/tests -q
python test/diff/diff.py                 # every boundary case and 1000 random programs, about 10 s
python test/diff/diff.py --sim icarus    # slower, also reports undefined values
python test/diff/diff.py --seeds 37      # replay one program
python test/diff/mutate.py               # plant faults in the RTL and count how many are caught
```

Each program is loaded over SPI into the generated Verilog and run on the model with the same input edges and host commands. Every output pin is compared on every cycle, then the status registers and the contents of the output and trace queues. Not compared: single-step, host reads and `Clear_faults` during a run, malformed SPI frames (covered by `test.py`), and time counter wrap-around, which is tested on the model only.

On 25 December 2026, 86 of 100 random planted faults (`mutate.py -n 100 --seed 4`) were caught. Test cases added afterwards catch three more, and `test.py` catches two. By inspection the other nine have no visible effect or need runs of millions of cycles. Because the tests were improved with that set in view, use a new seed for the next measurement.

Agreement shows that the two implementations read the specification the same way. It is evidence, not proof.
