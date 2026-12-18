# IHP 8×4 migration · 18 December 2026

The [competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/) requires an 8×4 CMOS5L project with a passing Tiny Tapeout GDS run and precheck. **Physical verification is pending.** The [old 6×4 result](G0-flow.md) applies only to the counter. The 20 ns clock remains a design target.

The four workflows, LibreLane config, test Makefile and Python requirements follow the [main template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/3b87b05b738e62103995470f655c4d218d6407fb). The new config uses the current I/O pin length and PDN keys. Both docs and GDS select `ihp-sg13cmos5l`. The [ttihp27a gate job](https://github.com/TinyTapeout/tt-gds-action/blob/715292c32fb10dbb8efe8e4378e66828e6977c05/gl_test/action.yml) checks cocotb XML with `check_results`, so the old 2.0.1 workaround is obsolete.

## Local evidence

* In a scratch copy, the RTL, testbench and two counter tests came from commit `20e0ae2`. With the new flow files, both tests passed in Icarus at RTL and again on the Yosys netlist. At the typical corner the counter mapped to 32 cells, 616.896 µm² including eight flops. The library and three Verilog models matched the [precheck PDK revision](https://github.com/TinyTapeout/tt-gds-action/blob/715292c32fb10dbb8efe8e4378e66828e6977c05/precheck/action.yml).
* Tiny Tapeout's port and docs checks passed for the counter and the generated processor wrapper. Both selected `tt_block_8x4_pgvdd.def`, a 1724.16 × 710.64 µm die and Metal4 routing limit. These are inputs to layout. The processor needs its own layout and timing reports.

## Reproduce the local checks

Use a scratch copy with the [simulator environment](../../tools/setup.md) and Python 3.11. For the counter comparison only, restore `src/project.v`, `test/test.py` and `test/tb.v` from `20e0ae2` in that copy. Put [tt-support-tools](https://github.com/TinyTapeout/tt-support-tools/tree/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd) in `tt/` and set `PDK_ROOT` to the [IHP Open PDK checkout](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26) containing `ihp-sg13cmos5l/`. From the scratch repo root run

```bash
set -e
export PDK=ihp-sg13cmos5l
python -m pip install -r tt/requirements.txt -r test/requirements.txt
python tt/tt_tool.py --pdk "$PDK" --create-user-config
python tt/tt_tool.py --pdk "$PDK" --check-docs
lib="$PDK_ROOT/$PDK/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
yosys -p "read_liberty -lib -ignore_miss_func $lib; read_verilog src/project.v;
  synth -top tt_um_imnotfound7_pex -flatten -noabc; dfflibmap -liberty $lib;
  abc -liberty $lib; clean; check -assert; stat -liberty $lib;
  write_verilog -noattr -noexpr test/gate_level_netlist.v"
cd test
for mode in no yes; do
  GATES=$mode make -B
  python -m cocotb_tools.check_results results.xml
done
```

This is functional simulation before routing. For sign-off, record the GDS workflow URL and commit, the actual revisions from checkout logs and `tt_submission/pdk.json`, timing and area from `GDS_logs`, `precheck_reports/results.md` and `gatelevel_test_results/results.xml`. The [observed tool revisions](../../tools/versions.txt) can change before a run.

## Integrated processor

The 128 × 16 flip-flop build mapped to 353,451.51 µm² of cells in local Yosys at the typical corner, including 191,154.30 µm² of sequential logic. This estimate excludes routing, clock-tree insertion and physical optimization. The generated Verilog passed Verilator lint, and all nine pin-level RTL tests passed. The independent controller comparison and firmware replay are recorded [with their input revisions and traces](../../demo/i2c/README.md).
