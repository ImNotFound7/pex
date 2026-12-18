"""Run both pinned controllers in independent simulations."""
import argparse
import sys
from pathlib import Path
from cocotb_tools.runner import get_runner, get_results

ROOT = Path(__file__).resolve().parent
UP = ROOT / "upstream"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--pex", action="store_true", help="replace the independent target with PEX RTL")
pex = parser.parse_args().pex
if pex:
    sys.path.insert(0, str(ROOT.parents[1] / "test"))

for revision in ("before", "after"):
    sim = get_runner("icarus")
    build = ROOT / "_build" / (f"pex-{revision}" if pex else revision)
    sources = [UP / revision / "i2c_master_bit_ctrl.v", UP / "i2c_master_byte_ctrl.v",
               UP / "i2c_master_top.v", ROOT / "tb.v"]
    if pex:
        sources.append(ROOT.parents[1] / "src" / "project.v")
    sim.build(sources=sources, defines={"PEX": 1} if pex else {},
              hdl_toplevel="tb", includes=[UP], build_dir=build, always=True)
    result = sim.test(hdl_toplevel="tb", test_module="pex_pair" if pex else "pilot", seed=1, build_dir=build,
                      extra_env={"REVISION": revision})
    assert get_results(result) == (1, 0), revision
    evidence = ROOT / "evidence" / revision
    names = (("release-100-0.csv", "release-525-0.csv") if pex else
             ("sweep.csv", "control-None-0.csv", "grid-3000-0.csv"))
    for name in names:
        assert (build / name).read_bytes() == (evidence / name).read_bytes(), (revision, name)
    print(f"{revision} reproduced {', '.join(names)}")
