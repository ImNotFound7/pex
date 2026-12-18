# Pin-level checks

Install [the simulator tools](../tools/setup.md) and activate the Python environment. From this directory run

```sh
make -B
python -m cocotb_tools.check_results results.xml
```

The tests drive the same SPI pins on RTL and mapped gates. The host helper writes and reads back all 128 words, filling unused addresses with illegal instructions. The suite checks malformed transfers, memory boundaries, trace consumption, step time, fault handling, independent contexts, SPI transfer timing, duplex UART and the 199/200/201-clock I²C boundary.

For a mapped netlist use the [flow instructions](../docs/log/flow-migration.md). For a controller connected to the bidirectional pins run the [OpenCores replay](../demo/i2c/README.md).
