## How it works

PEX runs two programs that share a 128-word instruction memory. The contexts take turns executing 16-bit instructions. Each can capture input transitions and commit scheduled output changes on any core clock. A program stages a pin value, output enable and mask, then schedules them relative to a timestamp. An action with less than two clocks of lead faults its context and releases its bidirectional outputs.

The host loads firmware through SPI on CS_n, SCK and MOSI, and reads MISO on output 0. The other inputs and bidirectional pins feed configurable input selectors. Each output can belong to one context. Bidirectional pins support push-pull or open-drain operation. The core clock target is 50 MHz.

The I²C example uses one context to acknowledge a write and stretch the clock. The other watches SCL and reports whether the first data pulse was too short. UART and SPI use different firmware on the same circuit.

## How to test

Set ena high, hold rst_n low for at least five clocks and keep CS_n high with SCK low. Release reset. Use SPI mode 0, MSB first, with at least six core clocks per half period as in the testbench. Each line below is one hexadecimal frame with CS_n low. Raise CS_n between frames.

```
10 00 00 AB 00 00 98 00 96
11 00 00 00 00 00 00 00 00 00
40 00 01 01
60 00 00 00 00
```

The first frame loads a program that pushes AB and halts. The second reads back AB 00 00 98 00 96 after the turnaround byte. The third starts context zero at word zero. The final byte returned during the last frame should be AB.

## External hardware

Use an SPI host and a core clock. The I²C example also needs a controller and external pull-ups on IO0 (SCL) and IO1 (SDA). Use compatible I/O voltages. Keep shared lines released until configuration is complete.
