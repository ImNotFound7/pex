#!/usr/bin/env python3
"""Run the same random programs on the reference model and the RTL and compare them.

Only pins are used, so the same check runs on generated RTL and on a mapped netlist.
Compared: every output pin on every cycle of the run, then run/fault/flag status, and the
contents of the TX and trace FIFOs read back over SPI.

  python test/diff/diff.py                 every directed case and 1000 random seeds
  python test/diff/diff.py --seeds 37      replay one seed with details
"""
import argparse
import functools
import json
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "model"))
from pex_model import Pex  # noqa: E402

ISA = {i["id"]: i for i in json.loads((ROOT / "spec/isa.json").read_text())["instructions"]}
# A pad change in cycle t crosses two synchronizer flops and one edge detector, so the last bit
# of a byte acts during cycle t+2 and its effect is first present in cycle t+3.
HOST_LATENCY = 2


def enc(id, **f):
    word = ISA[id]["match_value"]
    for x in ISA[id]["fields"]:
        word |= f.pop(x["name"]) << x["lo"]
    assert not f, f
    return word


# ---------------------------------------------------------------- random experiments

def block(r, here, n):
    """One short idiom. Weighted towards timing, events and their boundaries."""
    reg = lambda: r.randrange(4)
    near = lambda: r.choice([r.randrange(0, 7), r.randrange(4, 40), r.randrange(20, 120)])
    edge = lambda: enc("arm", j=r.randrange(4), edge=r.randrange(1, 6))
    at = lambda: r.choice([
        enc("at_imm", offset=near(), sample=r.randrange(2)),
        enc("at_imm", offset=near() + 6, sample=r.randrange(2)),
        enc("at_param", p=reg(), sample=r.randrange(2))])
    wait = lambda: r.choice([
        enc("wait_imm", t=near()), enc("wait_imm", t=near()),
        enc("wait_param", p=reg()), enc("wait")])
    stage = lambda: r.choice([
        enc("stg_imm", field=r.randrange(3), imm=r.randrange(256)),
        enc("stg_reg", field=r.randrange(3), r=reg()),
        enc("outb", j=r.randrange(8)), enc("outl", j=r.randrange(8))])
    sr = lambda: r.choice([
        enc("inb", j=r.randrange(8)), enc("inr", j=r.randrange(8)), enc("ldsr", r=reg()),
        enc("stsr", r=reg()), enc("ssl"), enc("ssr")])
    data = lambda: r.choice([
        enc("ldi", r=reg(), imm=r.randrange(256)), enc("cmpi", r=reg(), imm=r.randrange(256)),
        enc("alu", alu=r.randrange(7), rd=reg(), rs=reg()),
        enc("alu", alu=r.randrange(7), rd=reg(), rs=reg()),
        enc("shift", alu=r.randrange(7, 9), rd=reg()),
        enc("ldp", r=reg(), half=r.randrange(2), p=reg())])
    jump = lambda: enc("jump", cond=r.randrange(8), addr=min(here + r.randrange(1, 5), n - 1))
    kind = r.choices(
        ["chain", "react", "stage", "sr", "data", "jump", "fifo", "mark", "loop", "call", "rare"],
        [5, 7, 5, 4, 6, 3, 3, 2, 1, 1, 0.4])[0]
    if kind == "chain":
        return [enc("sync"), stage(), at()] + [w for _ in range(r.randrange(3)) for w in (stage(), at())]
    if kind == "react":
        return [edge(), wait()] + r.choice([[], [stage(), at()], [wait()], [jump()], [at(), sr()]])
    if kind == "fifo":
        return [r.choice([enc("push", r=reg()), enc("push", r=reg()), enc("pull", r=reg())])]
    if kind == "mark":
        return [enc("mark", imm=r.randrange(256))]
    if kind == "loop":
        k = reg()
        return [enc("ldi", r=k, imm=r.randrange(1, 5)), data(), enc("djnz", r=k, addr=here + 1)]
    if kind == "call":  # call a one-instruction body placed after a jump around it
        return [enc("jump", cond=5, addr=min(here + 2, n - 1)), enc("jump", cond=0, addr=min(here + 4, n - 1)),
                data(), enc("ret")]
    if kind == "rare":
        return [r.choice([enc("fault", c=r.randrange(16)), r.randrange(0xB000, 0x10000), enc("disarm"),
                          enc("ret"), r.randrange(0x10000), enc("jump", cond=0, addr=r.randrange(100, 256))])]
    return [{"stage": stage, "sr": sr, "data": data, "jump": jump}[kind]()]


def program(r, base):
    n = r.randrange(14, 30)
    words = [enc("stg_imm", field=1, imm=r.choice([255, 255, r.randrange(256)])),
             enc("stg_imm", field=2, imm=r.choice([255, 255, r.randrange(256)]))]
    if r.random() < 0.8:
        words.append(enc("arm", j=r.randrange(4), edge=r.randrange(1, 6)))
    while len(words) < n:
        words += block(r, base + len(words), base + n)
    # Make register state visible on the pins and in the FIFO before halting.
    for k in r.sample(range(4), 2):
        words += [enc("stg_reg", field=0, r=k), enc("sync"), enc("at_imm", offset=20, sample=0)]
    words += [enc("stsr", r=0), enc("push", r=0), enc("push", r=1), enc("sync"),
              enc("at_imm", offset=9, sample=0), enc("mark", imm=0xEE), enc("halt")]
    return words


def pins_config(r):
    out = []
    for p in range(15):
        mode = "Open_drain" if p < 8 and r.random() < 0.4 else "Push_pull"
        out.append({"owner": [r.choice(["Ctx0", "Ctx0", "Ctx1", "Ctx1", "Unowned"])],
                    "logical": r.randrange(8), "mode": [mode], "idle": r.random() < 0.5})
    if r.random() < 0.02:
        out[r.randrange(8, 15)]["mode"] = ["Open_drain"]  # illegal, must give HOST_CFG
    return out


def experiment(seed):
    """image, config, params, pad inputs, host operations [(cycle gap, op, args)]."""
    r = random.Random(seed)
    a = program(r, 0)
    b = program(r, len(a))
    entry = [0, len(a)]
    config = {"outputs": pins_config(r),
              "input_map": [[r.randrange(13) for _ in range(8)] for _ in range(2)],
              "trace_mode": [r.choice(["Mark", "Events", "Commits"])], "entry": entry}
    if r.random() < 0.2:
        a, b = a, []  # both contexts run the same code
        config["entry"] = [0, 0]
    image = {"format": "pex-image-v0", "words": a + b,
             "entry": {"ctx0": config["entry"][0], "ctx1": config["entry"][1]}}
    params = [[r.choice([r.randrange(8), r.randrange(100), r.randrange(65536)]) for _ in range(4)]
              for _ in range(2)]
    ops = [("push", c, [r.randrange(256) for _ in range(r.randrange(6))]) for c in (0, 1)]
    ops += [("start", r.choices([3, 1, 2], [6, 1, 1])[0])]
    for _ in range(r.randrange(3)):
        ops.append(r.choice([("push", r.randrange(2), [r.randrange(256)]),
                             ("halt", r.randrange(1, 3)), ("start", r.randrange(1, 4))]))
    return r, image, config, params, ops, None


@functools.cache
def directed():
    """Boundary sweeps that must be covered every time, as {name: experiment}."""
    cases = {}

    def case(name, words, ops=(("start", 3),), pads=lambda k: 0, params=((0,) * 4,) * 2, trace="Mark",
             entry=(0, 0)):
        # Both contexts run the same code, so every case is seen in both slot phases.
        config = {"outputs": [{"owner": [["Ctx0", "Ctx1"][p % 2]], "logical": p // 2 % 4,
                               "mode": ["Open_drain" if p in (4, 5) else "Push_pull"], "idle": p > 11}
                              for p in range(15)],
                  "input_map": [list(range(8))] * 2, "trace_mode": [trace], "entry": list(entry)}
        image = {"format": "pex-image-v0", "words": words, "entry": {"ctx0": 0, "ctx1": 0}}
        cases[name] = random.Random(name), image, config, params, list(ops), pads

    drive = [enc("stg_imm", field=f, imm=255) for f in (0, 1, 2)]
    flip = [enc("stg_imm", field=0, imm=0)]
    tail = [enc("ldi", r=0, imm=1), enc("push", r=0), enc("jump", cond=0, addr=127)]
    at = lambda n, sample=0: enc("at_imm", offset=n, sample=sample)
    here = lambda words: enc("jump", cond=0, addr=len(words))  # spin
    for n in range(9):  # lead 0..8, straight after sync and as the second link of a chain
        w = drive + [enc("sync"), at(n)]
        case(f"lead {n}", w + [here(w)])
        for gap in range(5, 10):
            w = drive + [enc("sync"), at(gap)] + flip + [at(n)]
            case(f"chain {gap} {n}", w + [here(w)], trace="Commits")
    for t in (0, 1, 12, 13):  # an edge around the timeout: ties, late captures, post-timeout captures
        for k in range(4, 30):
            w = drive + [enc("arm", j=0, edge=1), enc("sync"), enc("wait_imm", t=t), enc("jump", cond=6, addr=10),
                         at(20), enc("mark", imm=1), enc("jump", cond=0, addr=9),
                         enc("mark", imm=2), at(20), enc("wait"), at(40), enc("mark", imm=3)]
            case(f"timeout {t} edge {k}", w + [here(w)], pads=lambda x, k=k: int(x >= k), trace="Events")
    for gap in range(1, 8):  # two captures close together: overrun, or a new capture while WAIT completes
        for k in range(8, 14):
            w = [enc("arm", j=0, edge=3), enc("wait"), enc("sync"), enc("wait_imm", t=30), enc("mark", imm=1)]
            case(f"overrun {k} {gap}", w + [here(w)], trace="Events",
                 pads=lambda x, k=k, g=gap: int(k <= x < k + g))
    for edge in range(6):  # every condition, on a level already true, and re-armed around an edge
        for k in range(1, 14):
            w = [enc("arm", j=0, edge=edge)] if edge else [enc("disarm")]
            w += [enc("wait_imm", t=30), enc("arm", j=0, edge=3), enc("sync"), enc("wait_imm", t=30), enc("mark", imm=1)]
            case(f"arm {edge} edge {k}", w + [here(w)], pads=lambda x, k=k: int(x < k), trace="Events")
    for k in range(20):  # a sample at commit against an input edge, in both bit orders
        w = drive + [enc("sync"), at(8, 1)] + flip + [at(8), enc("inb", j=0), enc("inr", j=0), enc("stsr", r=1),
                                                    enc("push", r=1), enc("sync"), at(9), enc("mark", imm=1)]
        case(f"sample edge {k}", w + [here(w)], pads=lambda x, k=k: int(x >= k))
    # Host halt around a commit. The halt lands a fixed time after the start, so sweep the commit.
    for half in (4, 5, 6):
        frame = 66 * half  # cycles from start effect to halt effect
        for d in range(-8, 9):
            w = drive + [at(7)] + flip + [enc("at_param", p=0, sample=1), enc("push", r=0)]
            case(f"halt {half} {d}", w + [here(w)], ops=[("start", 3), ("halt", 3)], trace="Commits",
                 params=((frame + d - 14, 0, 0, 0),) * 2)  # commit at frame + d and frame + d + 1
    # A second Start swept across the cycle in which a context stops, by HALT or by a missed deadline.
    for half in (4, 5, 6):
        for d in range(-4, 5):
            for stop in (enc("halt"), at(0)):
                for mask in (1, 2, 3):
                    w = drive + [enc("arm", j=7, edge=1), enc("wait_param", p=0), enc("mark", imm=1), stop]
                    case(f"halt {half} restart {d} {mask} {stop:x}", w, ops=[("start", 3), ("start", mask)],
                         params=((66 * half + d - 4, 0, 0, 0),) * 2)
    for f in ("halt", "fault"):  # the same with the firmware's own halt or fault
        for d in range(2, 14):
            w = drive + [at(9)] + flip + [enc("sync"), at(d)]
            case(f"{f} {d}", w + [enc("halt") if f == "halt" else enc("fault", c=5)], trace="Commits")
    # Words not written since reset must trap, even if the memory still holds an older program.
    for n in range(1, 128):
        case(f"unloaded {n}", [enc("mark", imm=k) for k in range(n)], entry=[n, n - 1])
    # Long random calculations with every register, the flags and SR made visible at the end.
    for n in range(60):
        r = random.Random(f"data {n}")
        reg = lambda: r.randrange(4)
        w = [enc("ldi", r=k, imm=r.randrange(256)) for k in range(4)] + [enc("ldsr", r=reg())]
        for _ in range(16):
            w += [r.choice([enc("alu", alu=r.randrange(7), rd=reg(), rs=reg()), enc("shift", alu=r.randrange(7, 9), rd=reg()),
                            enc("cmpi", r=reg(), imm=r.randrange(256)), enc("ldp", r=reg(), half=r.randrange(2), p=reg()),
                            enc("ldsr", r=reg()), enc("stsr", r=reg()), enc("ssl"), enc("ssr")])]
            if r.random() < 0.5:  # a flag decides whether the next instruction runs
                w += [enc("jump", cond=r.randrange(1, 5), addr=len(w) + 2), enc("alu", alu=5, rd=reg(), rs=reg())]
        w += [enc("push", r=k) for k in range(4)] + [enc("stsr", r=0)] + drive[1:]
        w += [enc("stg_reg", field=0, r=0), enc("sync"), at(9)]
        case(f"data {n}", w + [here(w)], params=[[r.randrange(65536) for _ in range(4)] for _ in range(2)])
    # Every physical to logical input route and every logical to physical output route, for both contexts.
    for turn in range(26):
        r = random.Random(f"route {turn}")
        levels = [r.getrandbits(13) for _ in range(20)]
        w = [enc("ldp", r=1, half=0, p=0), enc("ldp", r=2, half=1, p=0), enc("sync"), at(20, 1)]
        w += [enc("inb", j=j) for j in range(8)] + [enc("stsr", r=0), enc("stg_reg", field=0, r=0)]
        w += [enc("stg_reg", field=1, r=1), enc("stg_reg", field=2, r=2), enc("alu", alu=5, rd=1, rs=0),
              enc("alu", alu=5, rd=2, rs=0), enc("jump", cond=0, addr=2)]
        case(f"route {turn}", w, pads=lambda x, v=levels: v[x // 41 % 20] if x > 0 else 0,
             params=[[r.randrange(65536), 0, 0, 0] for _ in range(2)])
        config = cases[f"route {turn}"][2]
        config["input_map"] = [[(j + turn + 5 * c) % 13 for j in range(8)] for c in (0, 1)]
        for p, pin in enumerate(config["outputs"]):
            pin.update(owner=[["Ctx0", "Ctx1"][(p + turn // 8) % 2]], logical=(p // 2 + turn) % 8, idle=bool(p + turn & 1),
                       mode=["Open_drain" if p < 8 and (p + turn) % 3 == 0 else "Push_pull"])
    # Fill and overflow every queue slot, with odd and even timestamps, then run past 2^16 cycles.
    for gap in (0, 1, 2):
        w = [enc("arm", j=0, edge=3)] + [enc("mark", imm=0x51 * n & 255) for n in range(1, 11)]
        w += [enc("ldi", r=1, imm=0xA5), enc("push", r=1), enc("shift", alu=8, rd=1), enc("pull", r=0),
              enc("push", r=0), enc("jump", cond=0, addr=len(w) + 3)]
        case(f"queues marks {gap}", w, ops=[("push", c, [0x3C, 0xC3, 0x99, 0x66, 0x5A]) for c in (0, 1)] + [("start", 3)])
        w = [enc("arm", j=0, edge=3), enc("wait"), enc("jump", cond=0, addr=1)]
        case(f"queues events {gap}", w, trace="Events", pads=lambda x, g=gap: x // (7 + g) & 1 if x < 200 else 0)
    for n in range(8):  # random data through every slot of both FIFOs, more than once around
        r = random.Random(f"queues data {n}")
        w = [enc("pull", r=0), enc("push", r=0), enc("jump", cond=0, addr=0)]
        case(f"queues data {n}", w, ops=[("start", 3)] + [("push", c, [r.randrange(256)]) for _ in range(5) for c in (0, 1)]
             if n % 2 else [("push", c, [r.randrange(256) for _ in range(4)]) for c in (0, 1)] + [("start", 3)])
    w = drive + [enc("at_param", p=0, sample=0)] + flip + [enc("at_param", p=0, sample=0), enc("at_imm", offset=9, sample=0)]
    w += [enc("mark", imm=1), enc("arm", j=0, edge=3), enc("wait"), enc("wait_imm", t=90), at(20), enc("mark", imm=2)]
    for late in (1100, 2700, 7100, 21900, 65535):
        for trace in ("Mark", "Events"):
            case(f"late events {late} {trace}", w + [here(w)], ops=[("start", 3), ("idle", 2 * late + 500)], trace=trace,
                 params=((late, 0, 0, 0),) * 2, pads=lambda x: x // 37 & 1)
    # The last word: fall through it, call from it and return past the end. Nothing may alias to word 0.
    fill = [enc("mark", imm=n) for n in range(4)] + [enc("jump", cond=0, addr=127)]
    body = [enc("mark", imm=9), enc("ret")]
    for name, last in [("fall", enc("mark", imm=7)), ("call", enc("jump", cond=5, addr=5)),
                       ("branch", enc("jump", cond=0, addr=128)), ("untaken", enc("jump", cond=1, addr=128))]:
        case(f"end {name}", (fill + body + [0xFFFF] * 128)[:127] + [last])
    # Start one context into the other's run: the time reference must be the join, not zero.
    for first in (1, 2):
        w = drive + [enc("arm", j=0, edge=1), enc("wait_imm", t=25), enc("mark", imm=1), at(30), enc("mark", imm=2)]
        case(f"join {first}", w + [here(w)], ops=[("start", first), ("start", 3)])
    for word in sorted({(i["match_value"] | 1 << b) for i in ISA.values() for b in range(16)
                        if i["must_be_zero_mask"] >> b & 1} | {op << 12 for op in range(11, 16)}):
        case(f"reserved {word:04x}", drive + [word] + tail)
    return cases


# ---------------------------------------------------------------- stimulus

class Pads:
    """Per-cycle pad values for one simulation, with SPI frames laid onto them."""

    def __init__(self):
        self.rst, self.spi, self.wide, self.reads = bytearray(), bytearray(), [], []
        self.r, self.value, self.left, self.busy = random.Random(0), 0, 0, False
        self.jitter = True

    def idle(self, n, spi=1, rst=1):
        for _ in range(n):
            if self.left <= 0:
                # Bursts of close edges, separated by quiet times.
                self.left = self.r.choice([1, 1, 2, 3, 5, 8, 13, 30, 60]) if self.busy else 1 << 30
                self.value ^= self.r.getrandbits(13) & self.r.getrandbits(13)
            self.left -= 1
            self.rst.append(rst)
            self.spi.append(spi)
            self.wide.append(self.value)

    def frame(self, data, half):
        """Returns, per byte, the cycles in which MISO is sampled and the cycle in which the byte acts.

        Random extra cycles matter: with a fixed even bit time, a register that wrongly toggles on
        every clock is always back at the right value when it is used."""
        slack = lambda: half + (self.jitter and self.r.random() < 0.2)
        acts, samples = [], []
        for byte in data:
            samples.append([])
            for bit in range(7, -1, -1):
                mosi = (byte >> bit & 1) << 2
                self.idle(slack(), mosi)
                rise = len(self.spi)
                samples[-1].append(rise - 1)
                self.idle(slack(), mosi | 2)
            acts.append(rise + HOST_LATENCY)
        self.idle(half, 0)
        self.idle(half, 1)
        return samples, acts

    def read(self, data, n, half):
        samples, _ = self.frame(data + [0] * (n + 1), half)
        self.reads.append(samples[len(data) + 1:])

    def write(self, path):
        with open(path, "w") as f:
            start = 0
            rows = list(zip(self.rst, self.spi, self.wide))
            for i in range(1, len(rows) + 1):
                if i == len(rows) or rows[i] != rows[start]:
                    rst, spi, wide = rows[start]
                    f.write(f"{i - start} {rst} {(wide >> 8) << 3 | spi:02x} {wide & 255:02x}\n")
                    start = i


def cfg_bytes(config, params):
    owner = {"Unowned": 0, "Ctx0": 1, "Ctx1": 2}
    pins = [owner[p["owner"][0]] | p["logical"] << 2 | (p["mode"][0] == "Open_drain") << 5 | p["idle"] << 6
            for p in config["outputs"]]
    maps = [x for c in config["input_map"] for x in c]
    values = [b for c in params for p in c for b in (p & 255, p >> 8)]
    trace = ["Mark", "Events", "Commits"].index(config["trace_mode"][0])
    return [(0, [params[0][0] & 255 ^ 0x5A, params[1][1] & 255 ^ 0xC3]), (4, [trace]), (8, config["entry"]), (16, pins), (48, maps + values)]


def plan(pads, seed, exp=None):
    """Append one experiment to the stimulus. Returns everything the comparison needs."""
    exp = exp or (experiment(seed) if isinstance(seed, int) else directed()[seed])
    r, image, config, params, ops, wide = exp
    half = int(seed.split()[1]) if str(seed).startswith("halt ") and len(seed.split()) > 2 else r.choice([4, 5, 6])
    pads.r, pads.left, pads.busy = r, 0, False
    pads.jitter = not str(seed).startswith("halt")  # those cases rely on an exact frame length
    fresh = str(seed).startswith("unloaded")
    if fresh:  # leave a legal program in every word, then reset
        pads.idle(4, rst=0)
        pads.frame([0x10, 0, 0] + [enc("halt") >> 8 * b & 255 for _ in range(128) for b in (0, 1)], half)
    pads.idle(4, rst=0)
    pads.idle(6)
    zeros = {}
    if fresh:  # and every register reads as zero
        for cmd, addr, n in ((0x21, 0, 80), (0x30, 0, 40)):
            zeros[len(pads.reads)] = (f"reset value 0x{cmd:02x}", [0] * n)
            pads.read([cmd, 0, addr], n, half)
    pads.frame([0x10, 0, 0] + [b for w in image["words"] for b in (w & 255, w >> 8)], half)
    for addr, data in cfg_bytes(config, params):
        pads.frame([0x20, 0, addr] + data, half)
    pads.busy, pads.left = True, 0
    calls = {}
    for op in ops:
        if op[0] == "push":
            if op[2]:
                _, acts = pads.frame([0x50 + op[1], 0, 0] + op[2], half)
                for t, byte in zip(acts[3:], op[2]):
                    calls[t] = ("push", op[1], byte)
        elif op[0] == "idle":
            pads.idle(op[1])
        else:
            code = {"start": 1, "halt": 2}[op[0]]
            _, acts = pads.frame([0x40, 0, op[1], code], half)
            calls[acts[3]] = op
            pads.idle(0 if wide else r.choice([0, 5, 40, 41, 150]))
    if not wide:
        pads.idle(r.choice([20, 100, 101, 300]))
    else:
        pads.idle(700 if str(seed).startswith("route") else 200)
    _, acts = pads.frame([0x40, 0, 3, 2], half)
    calls[acts[3]] = ("halt", 3)
    pads.busy, pads.left = False, 1 << 30
    pads.idle(4)

    first, last = min(calls) - 8, max(calls) + 4
    if wide:
        base = 1 + min(calls)
        pads.wide[first - 8:last] = [wide(t - base) for t in range(first - 8, last)]
    pex = Pex(image, config, params)
    want = []
    for t in range(first, last):
        if t in calls:
            name, *args = calls[t]
            getattr(pex, name)(*args)  # acts during this cycle
        want.append(pex.step(pads.wide[t]))
    status = [pex.running(0) | pex.running(1) << 1, int(pex.host_error), pex.fault(0), pex.fault(1), pex.fw_fault(0),
              pex.fw_fault(1), pex.flags(0), pex.flags(1)]
    levels = [len(pex.state(c)[q]) if q else 0 for c in (0, 1) for q in ("rx", "tx", "trace", None)]
    tx, trace = [], []
    for c in (0, 1):
        tx.append([pex.pop(c) for _ in range(5)])
        trace.append([])
        while (e := pex.trace_pop(c)) is not None:
            tag, time = e
            trace[c] += [tag, time & 255, time >> 8 & 255, time >> 16 & 255]
        trace[c] += [0] * 4  # one more pop proves the FIFO is empty

    before = len(pads.reads)
    pads.read([0x30, 0, 0], 2, half)
    pads.read([0x30, 0, 8], 4, half)
    pads.read([0x30, 0, 16], 2, half)
    pads.read([0x30, 0, 32], 8, half)
    for c in (0, 1):
        pads.read([0x60 + c, 0, 0], 5, half)
        pads.read([0x70 + c, 0, 0], len(trace[c]), half)
    readback = cfg_bytes(config, params)
    for addr, data in readback:
        pads.read([0x21, 0, addr], len(data), half)
    expect = dict(zip(range(before, len(pads.reads)),
                      [("running, host error", status[:2]), ("faults", status[2:6]), ("flags", status[6:]), ("levels", levels),
                       ("tx0", tx[0]), ("trace0", trace[0]), ("tx1", tx[1]), ("trace1", trace[1])] + [(f"config 0x{a:02x}", list(d)) for a, d in readback]))
    expect |= zeros
    return dict(seed=seed, first=first, want=want, expect=expect, calls=calls, pex=pex,
                image=image, config=config, params=params)


# ---------------------------------------------------------------- run and compare

def simulate(sim, pads, folder, tag):
    stim, log = f"{folder}/{tag}.stim", f"{folder}/{tag}.log"
    pads.write(stim)
    run = ["vvp", "-n", sim] if sim.endswith(".vvp") else [sim]
    subprocess.run([*run, f"+stim={stim}", f"+log={log}"], check=True, stdout=subprocess.DEVNULL)
    out, now = [], None
    for line in open(log):
        a, *rest = line.split()
        cycle = int(rest[0] if a == "end" else a)
        out += [now] * (cycle - len(out))
        now = rest
    assert len(out) == len(pads.spi), "simulation ended early"
    return out


def compare(job, pads, out):
    """None, or a one-line description of the first difference."""
    base = 1 + min(t for t, c in job["calls"].items() if c[0] == "start")
    for t, want in enumerate(job["want"], job["first"]):
        uo, uio, oe = out[t]
        if "x" in uo + uio + oe or "z" in uo + uio + oe:
            return f"undefined pins at run cycle {t - base}: {out[t]}"
        oe = int(oe, 16)
        got = (int(uio, 16) & oe, oe, int(uo, 16) & 0xFE)
        if got != tuple(want):
            return f"pins at run cycle {t - base}: rtl (out, oe, uo) {got} model {tuple(want)}"
    for i, (name, want) in job["expect"].items():
        text = "".join(out[t][0][-1] for byte in pads.reads[i] for t in byte)
        if "x" in text or "z" in text:
            return f"{name}: undefined MISO"
        bits = [int(c, 16) & 1 for c in text]
        got = [int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits), 8)]
        if got != want:
            return f"{name}: rtl {got} model {want}"
    return None


def batch(args):
    sim, folder, seeds = args
    pads, jobs = Pads(), []
    for seed in seeds:
        jobs.append(plan(pads, seed))
    out = simulate(sim, pads, folder, os.getpid())
    fails, cover = [], Counter()
    for job in jobs:
        why = compare(job, pads, out)
        if why:
            fails.append((job["seed"], why))
        for _, ctx, _, _, name, done in job["pex"].history:
            cover[name, "done" if done else "blocked"] += 1
        for c in (0, 1):
            cover["fault", job["pex"].fault(c)] += 1
            for b, flag in enumerate(["event_overrun", "trace_lost", "push_overflow"]):
                cover["flag", flag] += job["pex"].flags(c) >> b & 1
    return fails, cover, len(out)


def build(sources, folder, tool="verilator"):
    """Verilator is about 20 times faster. Icarus also reports undefined values."""
    files = [str(HERE / "tb.v"), *map(str, sources)]
    if tool == "icarus":
        sim = f"{folder}/diff.vvp"
        cmd = ["iverilog", "-g2012", "-o", sim, *files]
    else:
        sim = f"{folder}/obj/Vtb"
        cmd = ["verilator", "--binary", "--timing", "-O3", "-Wno-fatal", "-Wno-lint", "--no-assert", "--x-initial", "unique",
               "--x-assign", "unique", "--top-module", "tb", "-Mdir", f"{folder}/obj", "-j", "4", *files]
    done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        sys.exit(done.stdout)
    return sim


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", type=int, default=1000, help="number of seeds")
    p.add_argument("--first", type=int, default=0)
    p.add_argument("--seeds", type=int, nargs="*", help="run exactly these seeds")
    p.add_argument("--cases", nargs="*", help="run exactly these directed cases, by name")
    p.add_argument("--quick", action="store_true", help="stop at the first mismatch")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 3))
    p.add_argument("--sim", choices=["verilator", "icarus"], default="verilator")
    p.add_argument("--verilog", nargs="*", default=[ROOT / "src/project.v"])
    a = p.parse_args()
    seeds = a.seeds or a.cases or [*directed(), *range(a.first, a.first + a.n)]
    with tempfile.TemporaryDirectory() as folder:
        sim = build(a.verilog, folder, a.sim)
        size = max(1, min(20, len(seeds) // a.jobs))
        work = [(sim, folder, seeds[i:i + size]) for i in range(0, len(seeds), size)]
        fails, cover, cycles = [], Counter(), 0
        with ProcessPoolExecutor(a.jobs) as pool:
            for f, c, n in pool.map(batch, work):
                fails, cover, cycles = fails + f, cover + c, cycles + n
                if fails and a.quick:
                    pool.shutdown(cancel_futures=True)
                    break
    for key, n in sorted(cover.items(), key=str):
        print(f"  {key[0]:14} {str(key[1]):14} {n}")
    for seed, why in fails[:20]:
        print(f"FAIL {seed!r}: {why}")
    print(f"{len(seeds) - len(fails)}/{len(seeds)} programs match, {cycles} RTL cycles")
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())
