#!/usr/bin/env python3
"""Negative control: plant random single faults in the RTL and count how many diff.py notices.

A survivor is either a harmless change (the logic is equivalent, or only a feature the comparison
does not cover, such as host error reporting) or a gap in the tests. Survivors are listed for review.

  python test/diff/mutate.py -n 60 --seed 1
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = HERE.parents[1] / "src/project.v"


def yosys(script):
    subprocess.run(["yosys", "-q", "-p", script], check=True, stdout=subprocess.DEVNULL)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", type=int, default=60, help="number of mutants")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--programs", type=int, default=300, help="random programs per mutant, besides all directed cases")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        yosys(f"read_verilog {RTL}; prep -top tt_um_imnotfound7_pex; write_rtlil {d}/base.il; "
              f"mutate -list {a.n} -seed {a.seed} -o {d}/list.txt")
        mutations = Path(f"{d}/list.txt").read_text().splitlines()

        def trial(i):
            # Index -1 is the unmodified design after the same Yosys round trip. It must match.
            change = mutations[i] if i >= 0 else ""
            yosys(f"read_rtlil {d}/base.il; {change}; write_verilog -noattr {d}/{i}.v")
            run = subprocess.run([sys.executable, HERE / "diff.py", "-n", str(a.programs), "--jobs", "1", "--quick",
                                  "--verilog", f"{d}/{i}.v"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            return run.returncode == 1 and "FAIL" in run.stdout, run.stdout.strip().splitlines()[-1:], change

        caught, last, _ = trial(-1)
        if caught or "programs match" not in str(last):
            sys.exit(f"the unmodified design does not match, so mutants prove nothing: {last}")
        with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 3)) as pool:
            results = list(pool.map(trial, range(len(mutations))))
    for ok, last, change in results:
        if not ok:
            print("SURVIVED", change, last)
    print(f"{sum(ok for ok, _, _ in results)}/{len(results)} planted faults caught")


if __name__ == "__main__":
    main()
