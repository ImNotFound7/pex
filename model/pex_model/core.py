"""Cycle-exact reference model of the PEX shared core, written from the spec only.

Section numbers refer to the October design; "clar" is the contract table in the December plan and "C2.n" is
rule n of docs/log/2026-12-25-proposed-spec-clarifications.md, which overrides everything else. Every place
where the spec did not settle the behaviour is marked `# SPEC?` and listed in README.md.
"""
from .isa import Isa

L_MIN = 2
IMEM_DEPTH = 128
FIFO_DEPTH = 4
TRACE_DEPTH = 8
M32 = 0xFFFFFFFF
HALF = 1 << 31

LATE, ILLEGAL, HOST_CFG = 1, 2, 3                                            # fault codes
EVENT_OVERRUN, TRACE_LOST, HOST_PUSH_OVERFLOW, HOST_POP_UNDERFLOW = 1, 2, 4, 8  # flags


def before(x, y):
    """Modular order, 4.1."""
    return 1 <= (y - x) & M32 < HALF


class Context:
    """Per-context state (3.2)."""

    def __init__(self):
        self.running = False
        # Not touched by START: the host fills, drains or clears these.
        self.fault = 0
        self.fw_fault = 0
        self.flags = 0
        self.rx = []     # host push -> firmware PULL
        self.tx = []     # firmware PUSH -> host pop
        self.trace = []  # (tag, time24)
        self.reset_execution(0)

    def reset_execution(self, entry, ref=0):
        # START clears all execution state, but not FIFOs, trace or sticky flags (C2).
        self.pc = entry
        self.fetched = None  # address of the instruction in flight, if any
        self.r = [0, 0, 0, 0]
        self.sr = 0          # SPEC? the "bit counter" of 3.2 has no reader; not modelled
        self.z = self.c = self.to = 0
        self.link = None     # return address, None while its valid bit is clear (C2.5)
        self.ref = ref
        self.out = self.oe = self.mask = 0  # staging register
        self.record = None                  # {"d", "out", "oe", "mask", "sample"}
        self.sample = 0
        self.armed = None                   # (logical input, edge name)
        self.captured = False
        self.capt = 0


class Pex:
    def __init__(self, image, config, params=((0, 0, 0, 0), (0, 0, 0, 0)), s=2):
        if s not in (2, 4):
            raise ValueError("s must be 2 or 4")
        check_image(image)
        check_config(config)
        check(len(params) == 2 and all(len(p) == 4 for p in params), "params must be 2x4")
        check(all(is_int(v, 0, 0xFFFF) for p in params for v in p), "params are 16-bit")
        self.s = s
        self.imem = image["words"] + [0xFFFF] * (IMEM_DEPTH - len(image["words"]))
        isa = Isa()
        self.decoded = [isa.decode(w) for w in self.imem]
        self.params = [list(p) for p in params]

        self.entry = list(config["entry"])
        self.input_map = [list(m) for m in config["input_map"]]
        self.trace_mode = config["trace_mode"][0]
        self.owner = [{"Unowned": None, "Ctx0": 0, "Ctx1": 1}[o["owner"][0]]
                      for o in config["outputs"]]
        self.logical = [o["logical"] for o in config["outputs"]]
        self.open_drain = [o["mode"][0] == "Open_drain" for o in config["outputs"]]
        self.idle = [int(o["idle"]) for o in config["outputs"]]

        self.now = 0
        self.ctx = [Context(), Context()]
        self.host_error = False
        self.history = []
        self.sync1 = self.sync2 = 0  # synchronizer flops, all 13 inputs
        self.sync2_prev = 0          # synchronized value of the previous cycle
        self.pin_oe = [0] * 15       # output registers
        self.pin_out = [0] * 15
        self.release_pins(None)      # unowned uo_out pins show their idle value (C2.8)
        self.release_pins(0)
        self.release_pins(1)
        self.starting = 0            # contexts started by the host during the next cycle
        self.halting = 0             # contexts halted by the host during the next cycle
        self.pushing = [[], []]      # bytes pushed by the host during the next cycle

    # --- Host actions ------------------------------------------------------------------------
    # start, halt and push act during the cycle of the next step(): judged on the state at
    # its start, effective at its end (C2.10, C2.16). The others are complete before it.
    # SPEC? C2.10 and C2.16 do not name the others. The cycle in which pop, trace_pop and
    # clear_faults act, and who wins against a simultaneous firmware action, is open.

    def start(self, mask):
        if self.mask_ok(mask):
            self.starting |= mask

    def halt(self, mask):
        if self.mask_ok(mask):
            self.halting |= mask

    def clear_faults(self, mask):
        if self.mask_ok(mask):
            self.host_error = False
            for c in (0, 1):
                if mask >> c & 1:
                    self.ctx[c].fault = self.ctx[c].fw_fault = self.ctx[c].flags = 0

    def mask_ok(self, mask):
        """host.md: mask bits above ctx1 -> frame ignored, host error."""
        if mask & ~3:
            self.host_error = True
        return not mask & ~3

    def config_legal(self, masked):
        # Unknown owners and trace modes cannot be expressed in the JSON config.
        # SPEC? Open-drain on uo_out is illegal even if that pin is unowned.
        if any(self.open_drain[8:]):
            return False
        return all(self.entry[c] < IMEM_DEPTH and max(self.input_map[c]) <= 12
                   for c in masked)

    def push(self, ctx, byte):
        check(is_int(byte, 0, 255), "byte out of range")
        self.pushing[ctx].append(byte)

    def pop(self, ctx):
        if not self.ctx[ctx].tx:
            self.ctx[ctx].flags |= HOST_POP_UNDERFLOW
            return 0
        return self.ctx[ctx].tx.pop(0)

    def trace_pop(self, ctx):
        return self.ctx[ctx].trace.pop(0) if self.ctx[ctx].trace else None

    # --- Observation -------------------------------------------------------------------------

    def running(self, ctx):
        return self.ctx[ctx].running

    def fault(self, ctx):
        return self.ctx[ctx].fault

    def fw_fault(self, ctx):
        return self.ctx[ctx].fw_fault

    def flags(self, ctx):
        return self.ctx[ctx].flags

    def state(self, ctx):
        x = self.ctx[ctx]
        return {
            "pc": x.pc, "r": list(x.r), "sr": x.sr, "z": x.z, "c": x.c, "to": x.to,
            "link": x.link, "ref": x.ref, "sample": x.sample,
            "stage": {"out": x.out, "oe": x.oe, "mask": x.mask},
            "record": dict(x.record) if x.record else None,
            "armed": x.armed, "captured": x.captured, "capt": x.capt,
            "rx": list(x.rx), "tx": list(x.tx), "trace": list(x.trace),
        }

    # --- One core clock cycle --------------------------------------------------------------------

    def step(self, inputs):
        k = self.now
        pins = self.pins()  # registers as they are during cycle k

        # Everything below is what the rising edge that ends cycle k does. Within a
        # context the order matters: the instruction sees the state at the start of the
        # cycle, and HALT/fault clear the record before it can commit (clar).
        in_run = any(x.running for x in self.ctx)
        starting = self.accept_start()
        for c, ctx in enumerate(self.ctx):
            # The host's pushes see the level at the start of the cycle (C2.10).
            room = FIFO_DEPTH - len(ctx.rx)
            if ctx.running:  # a halted context is inert, its event unit included (C2)
                self.run_cycle(c, k)
            ctx.rx += self.pushing[c][:room]
            if len(self.pushing[c]) > room:
                ctx.flags |= HOST_PUSH_OVERFLOW
        # NOW holds while nothing runs (C2). A Start from there restarts it at 0; otherwise
        # the started context joins the run, even if the other one stopped just now (C2.16).
        if in_run:
            self.now = (k + 1) & M32
        elif starting:
            self.now = 0
        for c in starting:
            self.ctx[c].reset_execution(self.entry[c], k if in_run else 0)  # REF: C2.11
            self.ctx[c].running = True
        self.starting = self.halting = 0
        self.pushing = [[], []]

        self.sync2_prev = self.sync2
        self.sync2 = self.sync1
        self.sync1 = inputs & 0x1FFF
        return pins

    def accept_start(self):
        """Judge the host's Start on the state at the start of the cycle (C2.9, C2.14,
        C2.16). Returns the contexts that run from the next cycle."""
        masked = [c for c in (0, 1) if self.starting >> c & 1]
        if any(self.ctx[c].fault or self.ctx[c].fw_fault for c in masked):
            self.host_error = True  # the whole frame is rejected
            return []
        stopped = [c for c in masked if not self.ctx[c].running]
        if not self.config_legal(masked):
            for c in stopped:
                self.ctx[c].fault = HOST_CFG
            return []
        return stopped

    def run_cycle(self, c, k):
        """Cycle k of a running context."""
        ctx = self.ctx[c]
        # Comes first: a halt or fault in this cycle does not stop a capture (C2.10, C2.15).
        captured_now = self.event_unit(c, k)
        if self.halting >> c & 1:
            self.stop(c)  # C2.10: neither the instruction nor the commit happens
            return
        # 3.1: ctx0 fetches in phase 0, ctx1 in phase s/2; execute is one cycle later.
        # SPEC? S is called "clocks per context slot" but the listed cycles make it the
        # period of a whole two-context round. The listed cycles are used.
        phase = (k - c * (self.s // 2)) % self.s
        if phase == 0:
            ctx.fetched = ctx.pc
        elif phase == 1 and ctx.fetched is not None:
            self.execute(c, k, captured_now)
            ctx.fetched = None
        if ctx.record and ctx.record["d"] == k:
            self.commit(c, k)

    def pins(self):
        uio_out = uio_oe = uo_out = 0
        for p in range(8):
            uio_oe |= self.pin_oe[p] << p
            uio_out |= (self.pin_oe[p] & self.pin_out[p]) << p
        for p in range(8, 15):
            uo_out |= self.pin_out[p] << p - 7
        return uio_out, uio_oe, uo_out

    def logical_inputs(self, c, physical):
        return sum((physical >> p & 1) << j for j, p in enumerate(self.input_map[c]))

    def event_unit(self, c, k):
        """4.3. Returns whether a capture happens in cycle k."""
        ctx = self.ctx[c]
        if ctx.armed is None:
            return False
        j, edge = ctx.armed
        p = self.input_map[c][j]
        value, previous = self.sync2 >> p & 1, self.sync2_prev >> p & 1
        matched = {
            "rise": value and not previous, "fall": previous and not value,
            "either": value != previous, "high": value == 1, "low": value == 0,
        }[edge]
        if not matched:
            return False
        if ctx.captured:
            # SPEC? Taken literally: a level that simply stays true matches every cycle
            # and so overruns.
            ctx.flags |= EVENT_OVERRUN
            return False
        ctx.capt = k
        ctx.captured = True
        if self.trace_mode == "Events":
            self.trace(ctx, j, k)
        return True

    def commit(self, c, d):
        """4.2 step 3 and 4.5."""
        ctx, rec = self.ctx[c], self.ctx[c].record
        for p in range(15):
            j = self.logical[p]
            if self.owner[p] != c or not rec["mask"] >> j & 1:
                continue
            out, oe = rec["out"] >> j & 1, rec["oe"] >> j & 1
            if self.open_drain[p]:
                # The staged oe bit has no effect on an open-drain pin (C2).
                out, oe = 0, 1 - out
            self.pin_out[p], self.pin_oe[p] = out, oe
        if rec["sample"]:
            ctx.sample = self.logical_inputs(c, self.sync2)
        if self.trace_mode == "Commits":
            self.trace(ctx, rec["out"], d)  # unmasked (C2)
        ctx.record = None

    def trace(self, ctx, tag, time):
        if len(ctx.trace) == TRACE_DEPTH:
            ctx.flags |= TRACE_LOST
        else:
            ctx.trace.append((tag, time & 0xFFFFFF))

    def release_pins(self, c):
        """Halted state of the pins (4.5)."""
        for p in range(15):
            # SPEC? A started context's pins keep this state until its first commit.
            if self.owner[p] == c:
                self.pin_oe[p] = 0
                self.pin_out[p] = self.idle[p] if p >= 8 else 0

    def stop(self, c):
        """Halt, by any cause: a pending action is cancelled."""
        self.ctx[c].running = False
        self.ctx[c].record = None
        self.ctx[c].fetched = None
        self.release_pins(c)

    def execute(self, c, k, captured_now):
        """One execute slot. The event unit has already run for cycle k (C2.1)."""
        ctx = self.ctx[c]
        address = ctx.fetched
        if address >= IMEM_DEPTH:
            # C2.6: running past word 127. Also RET to 128, after a CALL there (C2.12).
            self.history.append((k, c, address, 0xFFFF, "out_of_range", False))
            self.raise_fault(c, ILLEGAL)
            return
        word, decoded = self.imem[address], self.decoded[address]
        if decoded is None:
            self.history.append((k, c, address, word, "illegal", False))
            self.raise_fault(c, ILLEGAL)
            return
        op, mnemonic, f = decoded
        # The handler returns False if the instruction blocks or faults; otherwise it
        # completes, at the address the handler returns or else at pc + 1.
        target = self.perform(c, k, op, mnemonic, f, captured_now)
        completed = target is not False
        self.history.append((k, c, address, word, op, completed))
        if completed:
            ctx.pc = address + 1 if target is None else target

    def raise_fault(self, c, code):
        self.ctx[c].fault = code
        self.stop(c)

    def branch(self, c, address):
        """A taken jump, call or djnz (C2.6)."""
        if address >= IMEM_DEPTH:
            self.raise_fault(c, ILLEGAL)
            return False
        return address

    def perform(self, c, k, op, mnemonic, f, captured_now):
        """Effects of one legal instruction. None: next pc, int: jump, False: not done."""
        ctx, r = self.ctx[c], self.ctx[c].r

        # Data
        if op == "ldi":
            r[f["r"]] = f["imm"]
        elif op == "cmpi":
            self.alu(ctx, "sub", r[f["r"]], f["imm"])
        elif op == "alu":
            result = self.alu(ctx, "sub" if mnemonic == "cmp" else mnemonic,
                              r[f["rd"]], r[f["rs"]])
            if mnemonic != "cmp":
                r[f["rd"]] = result
        elif op == "shift":
            value = r[f["rd"]]
            ctx.c = value >> 7 if mnemonic == "shl" else value & 1
            value = value << 1 & 0xFF if mnemonic == "shl" else value >> 1
            r[f["rd"]] = value
            ctx.z = int(value == 0)

        # Control
        elif op == "jump":
            if mnemonic == "call":
                if ctx.link is not None:  # C2.5
                    self.raise_fault(c, ILLEGAL)
                    return False
                ctx.link = ctx.fetched + 1
            taken = {"jmp": True, "call": True, "jz": ctx.z, "jnz": not ctx.z, "jc": ctx.c,
                     "jnc": not ctx.c, "jto": ctx.to, "jnto": not ctx.to}[mnemonic]
            return self.branch(c, f["addr"]) if taken else None
        elif op == "djnz":
            r[f["r"]] = (r[f["r"]] - 1) & 0xFF
            return self.branch(c, f["addr"]) if r[f["r"]] else None
        elif op == "ret":
            if ctx.link is None:  # C2.5
                self.raise_fault(c, ILLEGAL)
                return False
            target, ctx.link = ctx.link, None
            return target
        elif op == "halt":
            self.stop(c)
        elif op == "fault":
            # Reported only in fw_fault; the 2-bit fault field stays 0 (C2).
            ctx.fw_fault = 0x10 | f["c"]
            self.stop(c)

        # Pins and shift register
        elif op == "stg_imm":
            setattr(ctx, f["field"], f["imm"])  # field is "out", "oe" or "mask"
        elif op == "stg_reg":
            setattr(ctx, f["field"], r[f["r"]])
        elif op in ("outb", "outl"):
            bit = ctx.sr >> 7 if op == "outb" else ctx.sr & 1
            ctx.out = ctx.out & ~(1 << f["j"]) | bit << f["j"]
        elif op in ("inb", "inr"):
            if ctx.record and ctx.record["sample"]:  # C2.4
                return False
            bit = ctx.sample >> f["j"] & 1
            ctx.sr = ctx.sr << 1 & 0xFF | bit if op == "inb" else bit << 7 | ctx.sr >> 1
        elif op == "ldsr":
            ctx.sr = r[f["r"]]
        elif op == "stsr":
            r[f["r"]] = ctx.sr
        elif op == "ssl":
            ctx.sr = ctx.sr << 1 & 0xFF
        elif op == "ssr":
            ctx.sr >>= 1

        # Time
        elif op in ("at_imm", "at_param"):
            offset = f["offset"] if op == "at_imm" else self.params[c][f["p"]]
            return self.accept(c, k, offset, f["sample"])
        elif op == "wait":
            return self.wait(ctx, k, None)
        elif op == "wait_imm":
            return self.wait(ctx, k, f["t"])
        elif op == "wait_param":
            return self.wait(ctx, k, self.params[c][f["p"]])
        elif op == "sync":
            ctx.ref = k
        elif op in ("arm", "disarm"):
            # SPEC? `arm none` clears `captured` like any ARM. A match of the old
            # condition in this same cycle is traced or counted as overrun, then cleared.
            ctx.armed = (f["j"], f["edge"]) if op == "arm" else None
            ctx.captured = False

        # Host and trace
        elif op == "push":
            if len(ctx.tx) == FIFO_DEPTH:
                return False
            ctx.tx.append(r[f["r"]])
        elif op == "pull":
            if not ctx.rx:
                return False
            r[f["r"]] = ctx.rx.pop(0)
        elif op == "ldp":
            r[f["r"]] = self.params[c][f["p"]] >> (8 if f["half"] == "hi" else 0) & 0xFF
        elif op == "mark":
            # C2.7: one entry per cycle, a capture wins. No entry in COMMITS mode (C2).
            if self.trace_mode == "Events" and captured_now:
                ctx.flags |= TRACE_LOST
            elif self.trace_mode != "Commits":
                self.trace(ctx, f["imm"], k)
        else:
            raise NotImplementedError(op)
        return None

    def alu(self, ctx, name, a, b):
        """Sets the flags and returns the 8-bit result."""
        # C2.2: C is the carry of add and "no borrow" of sub, others keep it.
        # C2.3: every operation but mov sets Z.
        result = {"mov": b, "add": a + b, "sub": a - b, "and": a & b, "or": a | b,
                  "xor": a ^ b}[name]
        if name == "add":
            ctx.c = int(result > 0xFF)
        elif name == "sub":
            ctx.c = int(a >= b)
        if name != "mov":
            ctx.z = int(result & 0xFF == 0)
        return result & 0xFF

    def accept(self, c, k, offset, sample):
        """AT, 4.2 step 2."""
        ctx = self.ctx[c]
        if ctx.record:
            return False
        d = (ctx.ref + offset) & M32
        if not L_MIN <= (d - k) & M32 < HALF:
            self.raise_fault(c, LATE)
            return False
        ctx.record = {"d": d, "out": ctx.out, "oe": ctx.oe, "mask": ctx.mask,
                      "sample": sample}
        ctx.ref = d
        return None

    def wait(self, ctx, k, timeout):
        """WAIT, 4.4. `captured` already includes a match in cycle k itself (C2.1)."""
        t = None if timeout is None else (ctx.ref + timeout) & M32
        if ctx.captured and (t is None or not before(t, ctx.capt)):
            ctx.ref = ctx.capt
            ctx.captured = False
            ctx.to = 0
            return None
        if t is not None and not before(k, t) and (k - t) & M32 < HALF:
            ctx.ref = t
            ctx.to = 1
            return None
        return False


# --- Structural validation of the JSON forms (spec/experiment.md) -----------------------------


def check(ok, message):
    if not ok:
        raise ValueError(message)


def is_int(value, low, high):
    return type(value) is int and low <= value <= high


def check_object(value, fields, what):
    check(isinstance(value, dict) and set(value) == set(fields),
          f"{what} must be an object with exactly the fields {sorted(fields)}")


def check_variant(value, names, what):
    check(isinstance(value, list) and len(value) == 1 and value[0] in names,
          f"{what} must be one of {[[n] for n in names]}")


def check_image(image):
    check(isinstance(image, dict), "image must be an object")
    check(image.get("format") == "pex-image-v0", "image.format must be pex-image-v0")
    words = image.get("words")
    check(isinstance(words, list) and len(words) <= IMEM_DEPTH, "image.words: at most 128")
    check(all(is_int(w, 0, 0xFFFF) for w in words), "image.words are 16-bit")
    check_object(image.get("entry"), ("ctx0", "ctx1"), "image.entry")


def check_config(config):
    # Values that fit their register but are illegal (host.md) pass here and give HOST_CFG.
    check_object(config, ("outputs", "input_map", "trace_mode", "entry"), "config")
    outputs, input_map, entry = config["outputs"], config["input_map"], config["entry"]
    check(isinstance(outputs, list) and len(outputs) == 15, "config.outputs: 15 pins")
    for o in outputs:
        check_object(o, ("owner", "logical", "mode", "idle"), "out_pin")
        check_variant(o["owner"], ("Unowned", "Ctx0", "Ctx1"), "owner")
        check_variant(o["mode"], ("Push_pull", "Open_drain"), "mode")
        check(is_int(o["logical"], 0, 7), "logical must be 0..7")
        check(type(o["idle"]) is bool, "idle must be a bool")
    check(isinstance(input_map, list) and len(input_map) == 2
          and all(isinstance(m, list) and len(m) == 8 for m in input_map),
          "config.input_map must be 2x8")
    check(all(is_int(p, 0, 15) for m in input_map for p in m), "input_map entries are 4-bit")
    check_variant(config["trace_mode"], ("Mark", "Events", "Commits"), "trace_mode")
    check(isinstance(entry, list) and len(entry) == 2
          and all(is_int(e, 0, 255) for e in entry), "config.entry must be two 8-bit ints")
