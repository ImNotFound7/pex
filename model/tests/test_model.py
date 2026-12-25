"""One test per timing rule; expected cycle numbers are derived by hand from the spec.
"C2.n" is rule n of docs/log/2026-12-25-proposed-spec-clarifications.md, which overrides everything else.

Facts used in every derivation (design 3.1, 4.1, 4.3), S=2 unless stated:
  * ctx0 fetches in even cycles and executes in odd ones, so without blocking its
    i-th instruction (i = 0, 1, ...) executes in cycle 1 + 2i; ctx1's in 2 + 2i.
  * A commit with deadline D is on the pins from cycle D+1.
  * A pad level present from cycle p is in flop 1 during p+1 and flop 2 during p+2,
    so an edge at the pad in cycle p gives CAPT = p+2.
"""
import json
from pathlib import Path

import pytest

from pex_model import Pex
from pex_model.isa import Isa

M32 = 1 << 32
SPEC = Path(__file__).resolve().parents[2] / "spec" / "isa.json"

# --- Encoders, hand-written from isa.md so they do not depend on the decoder. ---
MOV, ADD, SUB, AND, OR, XOR, CMP, SHL, SHR = range(9)
JMP, JZ, JNZ, JC, JNC, CALL, JTO, JNTO = range(8)
RISE, FALL, EITHER, HIGH, LOW = 1, 2, 3, 4, 5
OUT, OE, MASK = 0, 1, 2
ldi = lambda r, i: 0x0000 | r << 10 | i
cmpi = lambda r, i: 0x1000 | r << 10 | i
alu = lambda f, d, s=0: 0x2000 | f << 8 | d << 6 | s << 4
jump = lambda c, a: 0x3000 | c << 8 | a
djnz = lambda r, a: 0x4000 | r << 10 | a
stg = lambda f, i: 0x5000 | f << 10 | i
stgr = lambda f, r: 0x6000 | f << 8 | r << 6
outb = lambda j: 0x6300 | j
outl = lambda j: 0x6400 | j
inb = lambda j: 0x6500 | j
inr = lambda j: 0x6600 | j
ldsr = lambda r: 0x6700 | r << 6
stsr = lambda r: 0x6800 | r << 6
SSL, SSR = 0x6900, 0x6A00
at = lambda n, sample=0: 0x7000 | sample << 11 | n
wait_t = lambda t: 0x8000 | t
at_p = lambda p, sample=0: 0x9000 | sample << 4 | p
WAIT = 0x9100
wait_p = lambda p: 0x9200 | p
SYNC, DISARM, RET, HALT = 0x9300, 0x9400, 0x9500, 0x9600
arm = lambda j, e: 0x9400 | j << 4 | e
fault = lambda c: 0x9700 | c
push = lambda r: 0x9800 | r << 6
pull = lambda r: 0x9900 | r << 6
ldp = lambda r, p, hi: 0x9A00 | r << 6 | hi << 4 | p
mark = lambda i: 0xA000 | i
NOP = ldi(3, 0)
SPIN0 = jump(JMP, 0)


# --- Harness ---
def pin(owner="Unowned", logical=0, mode="Push_pull", idle=False):
    return {"owner": [owner], "logical": logical, "mode": [mode], "idle": idle}


def image(words):
    return {"format": "pex-image-v0", "words": words, "entry": {"ctx0": 0, "ctx1": 64}}


def config(pins=None, trace="Mark", entry=(0, 64), input_map=None):
    """pins: {output index: pin}. Default: uio[0..7] = ctx0 logical 0..7."""
    if pins is None:
        pins = {i: pin("Ctx0", i) for i in range(8)}
    return {
        "outputs": [pins.get(i, pin()) for i in range(15)],
        "input_map": input_map or [list(range(8)), list(range(8))],
        "trace_mode": [trace],
        "entry": list(entry),
    }


def make(prog0, prog1=(HALT,), mask=1, params=((0,) * 4, (0,) * 4), s=2, **cfg):
    """ctx0's program at address 0, ctx1's at 64; start(mask) has already acted, so the
    next step is cycle 0 of the run."""
    words = list(prog0) + [0xFFFF] * (64 - len(prog0)) + list(prog1)
    p = Pex(image(words), config(**cfg), params, s)
    start(p, mask)
    return p


def start(p, mask, inputs=0):
    """A Start acting in the cycle stepped here (C2.16); the run begins with the next step."""
    p.start(mask)
    return p.step(inputs)


def run(p, n, inputs=lambda k: 0):
    """Step n cycles; result[k] is what the pins show during the k-th stepped cycle.

    k, also the argument of `inputs`, restarts at 0 in every call."""
    return [p.step(inputs(k)) for k in range(n)]


def slots(p, ctx=0):
    return [(cycle, addr, done) for cycle, c, addr, _, _, done in p.history if c == ctx]


def rises(cycle, bit=0):
    return lambda k: (k >= cycle) << bit


STAGE1 = [stg(MASK, 1), stg(OE, 1), stg(OUT, 1)]  # cycles 1, 3, 5


# --- 3.1 slots -----------------------------------------------------------------
@pytest.mark.parametrize("s, ctx0, ctx1", [
    (2, [1, 3, 5, 7], [2, 4, 6, 8]),     # fetch 2m -> 2m+1; fetch 2m+1 -> 2m+2
    (4, [1, 5, 9, 13], [3, 7, 11, 15]),  # fetch 4m -> 4m+1; fetch 4m+2 -> 4m+3
])
def test_slot_phases(s, ctx0, ctx1):
    p = make([NOP] * 8, [NOP] * 8, mask=3, s=s)
    run(p, 16)
    assert [c for c, _, _ in slots(p, 0)][:4] == ctx0
    assert [c for c, _, _ in slots(p, 1)][:4] == ctx1


@pytest.mark.parametrize("started_at, first", [(5, 6), (6, 8)])
def test_second_context_joins_without_resetting_now(started_at, first):
    # ctx1 fetches in odd cycles: if its first cycle is 5 it fetches at 5 and executes at
    # 6; if it is 6 it has to wait for the fetch at 7. The Start acts one cycle earlier.
    p = make([SPIN0], [NOP] * 8, mask=1)
    run(p, started_at - 1)
    start(p, 2)
    assert p.now == started_at
    run(p, 6)
    assert slots(p, 1)[0][0] == first


@pytest.mark.parametrize("now, ref", [(5, 4), (6, 5), (0, M32 - 1), (M32 - 1, M32 - 2)])
def test_ref_of_a_joining_context_is_the_cycle_before_its_first(now, ref):
    # C2.11. The run is moved to `now` by hand to reach the wrap as well. start(3): ctx0 is
    # already running, so its REF must not move.
    p = make([SPIN0], [jump(JMP, 64)], mask=1)
    run(p, 5 + now % 2)
    p.now = (now - 1) % M32  # the Start acts in this cycle; same phase as before
    start(p, 3)
    assert p.now == now
    assert p.state(1)["ref"] == ref and p.state(0)["ref"] == 0


@pytest.mark.parametrize("offset, code", [(4, 0), (3, 1)])
def test_first_at_of_a_joining_context(offset, code):
    # Start acts in 4, ctx1's first cycle is 5: AT executes in 6, D = 4+n, lead = n-2.
    p = make([SPIN0], [at(offset), jump(JMP, 65)], mask=1)
    run(p, 4)
    start(p, 2)
    run(p, 2)
    assert slots(p, 1) == [(6, 64, code == 0)] and p.fault(1) == code


def test_ref_is_zero_when_a_run_restarts():
    p = make([SYNC, HALT], [SYNC, HALT], mask=3)
    run(p, 20)
    start(p, 3)
    assert p.now == 0 and p.state(0)["ref"] == p.state(1)["ref"] == 0


def test_start_resets_now_only_from_all_halted():
    p = make([HALT])
    run(p, 9)
    assert not p.running(0)
    start(p, 1)
    assert p.now == 0 and p.running(0)


# --- C2.16: Start is judged on the state at the start of its cycle k ------------------------
STOPS = [(HALT, 0, 0), (at(0), 1, 0), (0xFFFF, 2, 0), (fault(6), 0, 0x16)]  # word, fault, fw


def test_start_acts_during_the_cycle():
    p = make([jump(JMP, 0)], mask=0)
    p.start(1)
    assert not p.running(0)
    p.step(0)  # not a cycle of the run yet
    assert p.running(0) and p.now == 0 and p.history == []
    run(p, 2)
    assert slots(p) == [(1, 0, True)]


@pytest.mark.parametrize("word, code, fw", STOPS)
@pytest.mark.parametrize("other", [False, True])
def test_start_of_a_context_that_stops_in_the_same_cycle(word, code, fw, other):
    # It stops in 5 = k. It was running at the start of 5: no-op, no error, ends stopped.
    p = make([NOP, NOP, word], [jump(JMP, 64)], mask=3 if other else 1)
    run(p, 5)
    start(p, 1)
    assert not p.running(0) and not p.host_error and p.now == 6
    assert (p.fault(0), p.fw_fault(0)) == (code, fw)
    run(p, 6)
    assert not p.running(0) and slots(p)[-1][0] == 5
    assert p.now == (12 if other else 6)


@pytest.mark.parametrize("word, code, fw", STOPS)
@pytest.mark.parametrize("mask", [2, 3])
def test_start_joins_a_run_whose_other_context_stops_in_the_same_cycle(word, code, fw, mask):
    # ctx0 stops in 5 = k while ctx1 is started: ctx1 joins, first cycle 6, REF = 5. It
    # fetches in odd cycles: 7, executes 8. With mask 3 ctx0 is a no-op and stays stopped.
    p = make([NOP, NOP, word], [jump(JMP, 64)])
    run(p, 5)
    start(p, mask)
    assert (p.running(0), p.running(1)) == (False, True) and not p.host_error
    assert (p.fault(0), p.fw_fault(0)) == (code, fw)
    assert p.now == 6 and p.state(1)["ref"] == 5
    run(p, 4)
    assert not p.running(0) and slots(p, 1) == [(8, 64, True)]


@pytest.mark.parametrize("word, code, fw", STOPS)
def test_start_of_both_while_both_run_and_one_stops(word, code, fw):
    p = make([NOP, NOP, word], [jump(JMP, 64)], mask=3)
    run(p, 5)
    start(p, 3)
    assert (p.running(0), p.running(1)) == (False, True) and not p.host_error
    assert p.now == 6 and p.fault(0) == code and p.state(1)["ref"] == 0


@pytest.mark.parametrize("word, code, fw", STOPS)
def test_start_one_cycle_after_the_stop(word, code, fw):
    # k = 6: nothing runs any more. A clean HALT gives a new run, a fault an error.
    p = make([NOP, NOP, word])
    run(p, 6)
    start(p, 1)
    clean = not (code or fw)
    assert p.running(0) == clean and p.host_error == (not clean)
    assert p.now == (0 if clean else 6)


def test_host_cfg_while_the_other_context_stops_in_the_same_cycle():
    p = make([NOP, NOP, HALT], [NOP], input_map=[[0] * 8, [15] * 8])
    run(p, 5)
    start(p, 3)
    assert not p.running(0) and not p.running(1) and not p.host_error
    assert (p.fault(0), p.fault(1)) == (0, 3)


# --- 4.2 stage / accept / commit -------------------------------------------------
def test_at_chain_no_drift_visible_at_d_plus_1():
    # at 1,3,5 stage; at 7: D = 0+20. stg at 9; AT from 11 blocks while the record is
    # valid (through 20), accepted at 21: D = 20+10. stg 23; AT 25..29 blocks,
    # accepted 31: D = 40. Pins change at D+1 = 21, 31, 41.
    p = make(STAGE1 + [at(20), stg(OUT, 0), at(10), stg(OUT, 1), at(10), jump(JMP, 8)])
    pins = run(p, 50)
    assert [o & 1 for o, _, _ in pins] == [0] * 21 + [1] * 10 + [0] * 10 + [1] * 9
    assert [e for _, e, _ in pins] == [0] * 21 + [1] * 29
    assert [c for c, a, done in slots(p) if a in (3, 5, 7) and done] == [7, 21, 31]


def test_at_blocks_when_full_and_has_no_same_cycle_bypass():
    # First AT at 1: D = 11, an execute cycle of ctx0. The AT at 11 still sees a valid
    # record and blocks; earliest re-accept is the next slot, 13. REF moves only then.
    p = make([at(11), at(30), SPIN0])
    run(p, 12)
    assert slots(p) == [(1, 0, True)] + [(c, 1, False) for c in (3, 5, 7, 9, 11)]
    assert p.state(0)["ref"] == 11
    run(p, 2)
    assert slots(p)[-1] == (13, 1, True)
    assert p.state(0)["ref"] == 41


@pytest.mark.parametrize("first, second, late", [
    (20, 3, False), (20, 2, True),   # re-accept at 21: D=23 lead 2 ok, D=22 lead 1 LATE
    (21, 4, False), (21, 3, True),   # re-accept at 23: D=25 ok, D=24 LATE
])
def test_minimum_commit_spacing_by_phase(first, second, late):
    p = make([at(first), at(second)] + [NOP] * 20)
    run(p, 26)
    assert p.fault(0) == (1 if late else 0)


@pytest.mark.parametrize("offset, code", [(4, 0), (3, 1), (2, 1), (0, 1)])
def test_late_boundary(offset, code):
    # SYNC at 1: REF = 1. AT at 3: D = 1+n, lead = n-2; lead 2 is accepted, 1 is LATE.
    p = make([SYNC, at(offset), SPIN0], [NOP, jump(JMP, 64)], mask=3)
    run(p, 4)
    assert p.fault(0) == code
    assert p.running(0) == (code == 0)
    assert p.state(0)["ref"] == (1 if code else 5)
    assert p.state(0)["record"] is None if code else p.state(0)["record"]["d"] == 5
    run(p, 20)  # the other context is unaffected
    assert p.running(1) and p.fault(1) == 0
    assert [c for c, _, _ in slots(p, 1)] == list(range(2, 24, 2))


@pytest.mark.parametrize("lead, code", [((1 << 31) - 1, 0), (1 << 31, 1)])
def test_late_horizon(lead, code):
    p = make([at(0), SPIN0])
    p.ctx[0].ref = 1 + lead  # AT executes in cycle 1
    run(p, 2)
    assert p.fault(0) == code


def test_at_across_now_wrap():
    # Start at NOW = 2^32-8: AT at 2^32-7, D = 2^32-8+10 = 2 (mod 2^32), lead 9.
    # Stepped cycle index of D is 10, so the pins change at index 11.
    p = make([at(10), jump(JMP, 1)])
    ctx = p.ctx[0]
    p.now = ctx.ref = M32 - 8
    ctx.out = ctx.oe = ctx.mask = 1
    pins = run(p, 14)
    assert [e for _, e, _ in pins] == [0] * 11 + [1] * 3
    assert p.now == 6 and p.state(0)["ref"] == 2


def test_accept_snapshots_staging():
    # AT at 7 (D=20) snapshots out=1; staging out=0 at 9 must not leak into the commit.
    p = make(STAGE1 + [at(20), stg(OUT, 0), jump(JMP, 5)])
    assert run(p, 25)[21][:2] == (1, 1)


def test_at_param_uses_16_bits():
    p = make([at_p(2), SPIN0], params=((0, 0, 0xABCD, 0), (0,) * 4))
    run(p, 2)
    assert p.state(0)["record"]["d"] == 0xABCD


@pytest.mark.parametrize("pad_cycle, sampled", [(8, 1), (9, 0)])
def test_sample_is_synchronized_value_during_d(pad_cycle, sampled):
    # D = 10. A pad level from cycle 8 is in flop 2 during 10; from 9 only during 11.
    p = make([at(10, sample=1), NOP, NOP, NOP, NOP, inb(3)] + [NOP] * 9)
    run(p, 11, rises(pad_cycle, 3))
    assert p.state(0)["sample"] == sampled << 3
    run(p, 1)  # inb at cycle 11
    assert p.state(0)["sr"] == sampled


@pytest.mark.parametrize("d, reads_at", [(11, 13), (12, 13), (13, 15)])
@pytest.mark.parametrize("word, sr", [(inb(2), 0x01), (inr(2), 0x80)])
def test_inb_inr_wait_for_a_pending_sample(d, reads_at, word, sr):
    # C2.4. AT at 1; INB from 3 on sees a valid sampling record through cycle D and
    # blocks, D included; the first slot after D reads the new sample.
    p = make([at(d, sample=1), word, jump(JMP, 2)])
    run(p, reads_at + 1, lambda k: 4)
    assert [c for c, a, done in slots(p) if a == 1 and not done] == list(range(3, reads_at, 2))
    assert slots(p)[-1] == (reads_at, 1, True)
    assert p.state(0)["sr"] == sr


def test_inb_does_not_wait_for_an_action_without_sample():
    p = make([at(30), inb(0), inr(0), jump(JMP, 3)])
    run(p, 6)
    assert slots(p) == [(1, 0, True), (3, 1, True), (5, 2, True)]


def test_commit_without_sample_flag_keeps_sample():
    p = make([at(5), jump(JMP, 1)])
    run(p, 10, lambda k: 0xFF)
    assert p.state(0)["sample"] == 0


# --- 4.3 events --------------------------------------------------------------------
@pytest.mark.parametrize("edge, wave, capt", [
    (RISE, lambda k: 10 <= k < 15, 12), (FALL, lambda k: 10 <= k < 15, 17),
    (EITHER, lambda k: 10 <= k < 15, 12), (HIGH, lambda k: 10 <= k < 15, 12),
    (LOW, lambda k: k < 10, 12),
])
def test_event_conditions(edge, wave, capt):
    # Pad edge in cycle p -> CAPT = p+2, on a logical input remapped to ui_in[7] (12).
    p = make([arm(6, edge), jump(JMP, 1)], input_map=[[0, 1, 2, 3, 4, 5, 12, 7], [0] * 8])
    run(p, 25, lambda k: wave(k) << 12)
    assert p.state(0)["captured"] and p.state(0)["capt"] == capt


def test_arm_on_level_already_true_captures_next_cycle():
    # High since long before; ARM executes at 1, first evaluated cycle is 2.
    p = Pex(image([arm(0, HIGH), WAIT, SPIN0]), config(entry=(0, 0)))
    run(p, 5, lambda k: 1)
    start(p, 1, 1)
    run(p, 2, lambda k: 1)
    assert not p.state(0)["captured"]
    run(p, 1, lambda k: 1)
    assert p.state(0)["captured"] and p.state(0)["capt"] == 2
    run(p, 1, lambda k: 1)  # WAIT at 3
    assert p.state(0)["ref"] == 2


@pytest.mark.parametrize("pad_cycle, captured", [(4, False), (5, False), (6, True)])
def test_arm_takes_effect_the_cycle_after(pad_cycle, captured):
    # ARM at 7, first evaluated cycle 8. The synchronized edge is in cycle pad_cycle + 2:
    # 6 is before ARM, 7 is ARM's own cycle, 8 is the first one seen.
    p = make([NOP, NOP, NOP, arm(0, RISE), jump(JMP, 4)])
    run(p, 20, rises(pad_cycle))
    assert p.state(0)["captured"] == captured


def test_event_overrun_keeps_first_capture():
    # Edges at pads 10 and 12: CAPT = 12, second match in 14 sets the sticky flag.
    p = make([arm(0, EITHER), jump(JMP, 1)])
    wave = lambda k: 10 <= k < 12
    pins = [p.step(wave(k)) for k in range(14)]
    assert p.flags(0) == 0
    p.step(0)  # cycle 14
    assert p.flags(0) == 1 and p.state(0)["capt"] == 12
    p.clear_faults(1)
    assert p.flags(0) == 0


def test_arm_clears_capture_and_arm_none_disarms():
    p = make([arm(0, RISE)] + [NOP] * 7 + [DISARM] + [jump(JMP, 9)])
    run(p, 17, rises(5))  # CAPT = 7
    assert p.state(0)["captured"]
    run(p, 1, lambda k: 1)  # DISARM at 17
    assert not p.state(0)["captured"]
    run(p, 20, lambda k: k // 3 & 1)
    assert not p.state(0)["captured"] and p.flags(0) == 0


def test_condition_stays_armed_after_wait():
    # Edges at pads 10 and 20: two WAITs, one ARM.
    p = make([arm(0, EITHER), WAIT, WAIT, jump(JMP, 3)])
    run(p, 15, lambda k: k >= 10)
    assert p.state(0)["ref"] == 12
    run(p, 15, lambda k: k < 5)
    assert p.state(0)["ref"] == 22 and p.flags(0) == 0


# --- 4.4 WAIT, timeout, SYNC ----------------------------------------------------------
@pytest.mark.parametrize("pad, capt, done", [(10, 12, 13), (11, 13, 13)])
def test_wait_sets_ref_to_capt_regardless_of_phase(pad, capt, done):
    # Slots are odd. CAPT = 12 is seen by the slot at 13; CAPT = 13 is that slot's own
    # cycle and counts (C2.1). AT +9 commits at CAPT+9 in both cases, visible one later.
    p = make([arm(0, RISE), WAIT, at(9), jump(JMP, 3)])
    p.ctx[0].mask = p.ctx[0].oe = p.ctx[0].out = 1
    pins = run(p, 30, rises(pad))
    assert [c for c, a, d in slots(p) if a == 1 and d] == [done]
    assert [k for k, (_, e, _) in enumerate(pins) if e][0] == capt + 9 + 1


# Cycle in which WAIT completes for CAPT = T-1, T, T+1. Slots: ctx0 S=2 odd, ctx1 S=2 even,
# ctx0 S=4 1 mod 4 (17, 21, 25), ctx1 S=4 3 mod 4 (19, 23). An event completes in the first
# slot at or after CAPT, its own cycle included (C2.1), a timeout in the first at or after T.
# CAPT = T+1 is after T even if it matches in the deciding slot: timeout, REF = T, and the
# capture stays pending.
@pytest.mark.parametrize("base", [0, M32 - 20, M32 - 24])  # T at 20/21, 0/1, -4/-3
@pytest.mark.parametrize("s, ctx, t, decided", [
    (2, 0, 20, (19, 21, 21)), (2, 0, 21, (21, 21, 21)),
    (2, 1, 20, (20, 20, 20)), (2, 1, 21, (20, 22, 22)),
    (4, 0, 20, (21, 21, 21)), (4, 0, 21, (21, 21, 21)),
    (4, 1, 20, (19, 23, 23)), (4, 1, 21, (23, 23, 23)),
])
@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize("form", ["imm", "param"])
def test_timeout_tie(base, s, ctx, t, decided, delta, form):
    wait = wait_t(t) if form == "imm" else wait_p(1)
    prog = [arm(0, RISE), wait, jump(JMP, 64 * ctx + 2)]
    p = make(prog, prog, mask=1 << ctx, s=s, params=((0, t, 0, 0),) * 2)
    p.now = p.ctx[ctx].ref = base
    run(p, 32, rises(t + delta - 2))
    done = [(c - base) % M32 for c, a, d in slots(p, ctx) if a == 64 * ctx + 1 and d]
    st = p.state(ctx)
    assert done == [decided[delta + 1]]
    if delta <= 0:
        assert (st["ref"], st["to"], st["captured"]) == ((base + t + delta) % M32, 0, False)
    else:
        assert (st["ref"], st["to"]) == ((base + t) % M32, 1)
        assert st["captured"] and st["capt"] == (base + t + 1) % M32
    assert p.flags(ctx) == 0


@pytest.mark.parametrize("ctx, slot", [(0, 25), (1, 26)])
def test_post_timeout_capture_goes_to_next_wait(ctx, slot):
    # T = 20: timeout in slot 21 (ctx0) or 20 (ctx1). Pad edge in 23, CAPT = 25: ctx0's
    # own slot, or one before ctx1's slot at 26. TO goes 1 then 0.
    prog = [arm(0, RISE), wait_t(20), WAIT, jump(JMP, 64 * ctx + 3)]
    p = make(prog, prog, mask=1 << ctx)
    run(p, 22)
    assert (p.state(ctx)["ref"], p.state(ctx)["to"]) == (20, 1)
    run(p, slot - 21, rises(1))  # cycles 22..slot
    assert (p.state(ctx)["ref"], p.state(ctx)["to"]) == (25, 0)
    assert slots(p, ctx)[-1] == (slot, 64 * ctx + 2, True)


@pytest.mark.parametrize("ctx, own_slot", [(0, 13), (1, 14)])
@pytest.mark.parametrize("wait, params", [(WAIT, 0), (wait_t(100), 0), (wait_p(1), 100)])
@pytest.mark.parametrize("early", [0, 1])
def test_wait_counts_a_match_in_its_own_slot(ctx, own_slot, wait, params, early):
    # C2.1, every form, both phases: CAPT = the slot's own cycle, or one before it; WAIT
    # completes in the same slot, REF = CAPT, nothing left pending.
    prog = [arm(0, RISE), wait, jump(JMP, 64 * ctx + 2)]
    p = make(prog, prog, mask=1 << ctx, params=((0, params, 0, 0),) * 2)
    capt = own_slot - early
    run(p, 30, rises(capt - 2))
    assert [c for c, a, d in slots(p, ctx) if a == 64 * ctx + 1 and d] == [own_slot]
    st = p.state(ctx)
    assert (st["ref"], st["to"], st["captured"], p.flags(ctx)) == (capt, 0, False, 0)


def test_late_capture_present_when_timeout_is_decided_survives():
    # Context busy past T: WAIT +5 first executes at 21, CAPT = 12 is after T = 5.
    p = make([arm(0, RISE)] + [NOP] * 9 + [wait_t(5), WAIT, jump(JMP, 12)])
    run(p, 22, rises(10))
    assert (p.state(0)["ref"], p.state(0)["to"], p.state(0)["captured"]) == (5, 1, True)
    run(p, 2, lambda k: 1)
    assert (p.state(0)["ref"], p.state(0)["to"], p.state(0)["captured"]) == (12, 0, False)


def test_sync_sets_ref_to_execute_cycle():
    p = make([NOP, SYNC, SPIN0])
    run(p, 4)
    assert p.state(0)["ref"] == 3


# --- 4.5 pins --------------------------------------------------------------------------
def commit_once(pins, out, oe, mask):
    p = make([stg(OUT, out), stg(OE, oe), stg(MASK, mask), at(20), jump(JMP, 4)], pins=pins)
    res = run(p, 25)
    return res[20], res[21]


def test_open_drain_never_drives_high():
    pins = {i: pin("Ctx0", i, "Open_drain", idle=True) for i in range(8)}
    before, after = commit_once(pins, 0b10100101, 0xFF, 0xFF)
    assert before == (0, 0, 0)
    assert after == (0, 0b01011010, 0)  # logical 0 pulls low, logical 1 releases


def test_push_pull_oe_mask_and_uo_out_ignores_oe():
    pins = {0: pin("Ctx0", 0), 1: pin("Ctx0", 1), 2: pin("Ctx0", 2), 3: pin("Ctx0", 3),
            8: pin("Ctx0", 0), 9: pin("Ctx0", 1), 14: pin("Ctx0", 3, idle=True)}
    # out=0011 oe=0101 mask=0111. uio0 drives 1, uio1 oe=0, uio2 drives 0, uio3 masked.
    # uo_out[1] (index 8) = out[0], uo_out[2] = out[1], uo_out[7] masked: keeps idle 1.
    before, after = commit_once(pins, 0b0011, 0b0101, 0b0111)
    assert before == (0, 0, 0x80)
    assert after == (0b0001, 0b0101, 0x80 | 0b110)


def test_fan_out_and_unowned_and_foreign_pins():
    pins = {0: pin("Ctx0", 5), 3: pin("Ctx0", 5), 9: pin("Ctx0", 5),
            1: pin("Ctx1", 5), 2: pin("Unowned", 5, idle=True), 10: pin("Ctx1", 5)}
    before, after = commit_once(pins, 0xFF, 0xFF, 0xFF)
    assert before == (0, 0, 0)
    assert after == (0b1001, 0b1001, 1 << 2)


def test_both_contexts_commit_in_the_same_cycle():
    prog = [stg(OUT, 3), stg(OE, 3), stg(MASK, 3), at(20)]
    p = make(prog + [jump(JMP, 4)], prog + [jump(JMP, 68)], mask=3,
             pins={0: pin("Ctx0", 0), 1: pin("Ctx1", 0)})
    res = run(p, 22)
    assert res[20][:2] == (0, 0) and res[21][:2] == (3, 3)


# --- 4.2/4.6 cancellation -------------------------------------------------------------------
@pytest.mark.parametrize("stop, code, fw", [
    (HALT, 0, 0), (0xFFFF, 2, 0), (fault(0), 0, 0x10), (fault(9), 0, 0x19),
])
@pytest.mark.parametrize("d", [9, 10, 30])
def test_halt_and_fault_cancel_with_priority_over_commit(stop, code, fw, d):
    # AT at 7, the stopping instruction at 9. D=9 is the same-cycle case.
    pins = {0: pin("Ctx0"), 8: pin("Ctx0", idle=False)}
    p = make(STAGE1 + [at(d), stop], pins=pins, trace="Commits")
    res = run(p, 40)
    assert set(res) == {(0, 0, 0)}
    assert (p.fault(0), p.fw_fault(0), p.running(0)) == (code, fw, False)
    assert p.trace_pop(0) is None and p.state(0)["record"] is None


def test_commit_one_cycle_before_halt_happens_then_pins_go_idle():
    # D = 9; HALT at 11 ends the drive: visible in 10 and 11, halted state from 12.
    pins = {0: pin("Ctx0"), 8: pin("Ctx0")}
    p = make(STAGE1 + [at(9), NOP, HALT], pins=pins)
    res = run(p, 16)
    assert [k for k, r in enumerate(res) if r == (1, 1, 2)] == [10, 11]
    assert set(res[12:]) == {(0, 0, 0)}


def test_host_halt_acts_during_the_cycle():
    # C2.10. Halt in cycle 20 = D: that cycle still counts as running (pins, NOW), its
    # commit is suppressed and the halted state shows from 21.
    pins = {0: pin("Ctx0"), 8: pin("Ctx0")}
    p = make(STAGE1 + [at(20), jump(JMP, 4)], pins=pins, trace="Commits")
    run(p, 20)
    p.halt(1)
    assert p.step(0) == (0, 0, 0)
    assert not p.running(0) and p.now == 21 and p.state(0)["record"] is None
    assert set(run(p, 5)) == {(0, 0, 0)} and p.trace_pop(0) is None and p.now == 21


def test_host_halt_pins_still_drive_during_the_halt_cycle():
    # Committed at 9, driven from 10. Halt in cycle 14: still driven in 14, off in 15.
    pins = {0: pin("Ctx0"), 8: pin("Ctx0")}
    p = make(STAGE1 + [at(9), jump(JMP, 4)], pins=pins)
    run(p, 14)
    p.halt(1)
    assert [p.step(0), p.step(0)] == [(1, 1, 2), (0, 0, 0)]


@pytest.mark.parametrize("halt_at, pushed", [(4, []), (5, []), (6, [7])])
def test_host_halt_suppresses_the_instruction(halt_at, pushed):
    # PUSH executes at 5: a halt in 5 suppresses it, a halt in 6 is too late.
    p = make([ldi(0, 7), NOP, push(0), jump(JMP, 3)])
    run(p, halt_at)
    p.halt(1)
    run(p, 6)
    assert p.state(0)["tx"] == pushed and not p.running(0)


def test_host_halt_suppresses_a_fault_of_the_same_cycle():
    p = make([NOP, 0xFFFF])
    run(p, 3)
    p.halt(1)
    p.step(0)
    assert not p.running(0) and p.fault(0) == 0


def test_host_halt_does_not_suppress_the_capture():
    # Pad edge in 8: CAPT = 10, the cycle of the halt.
    p = make([arm(3, RISE), jump(JMP, 1)], trace="Events")
    run(p, 10, rises(8, 3))
    p.halt(1)
    p.step(1 << 3)
    assert not p.running(0)
    assert p.state(0)["captured"] and p.state(0)["capt"] == 10
    assert p.trace_pop(0) == (3, 10)


@pytest.mark.parametrize("stop", [HALT, 0xFFFF, fault(2), at(0), RET])
def test_firmware_halt_or_fault_does_not_suppress_the_capture(stop):
    # C2.15. The stopping instruction executes at 9 = CAPT (pad edge in 7).
    p = make([arm(3, RISE), NOP, NOP, NOP, stop], trace="Events")
    run(p, 12, rises(7, 3))
    assert not p.running(0) and slots(p)[-1][0] == 9
    assert p.state(0)["captured"] and p.state(0)["capt"] == 9 and drain(p) == [(3, 9)]


def test_host_halts_of_both_contexts_before_one_step():
    p = make([SPIN0], [jump(JMP, 64)], mask=3)
    run(p, 7)
    p.halt(1)
    p.halt(2)
    assert p.running(0) and p.running(1)
    p.step(0)
    assert not p.running(0) and not p.running(1) and p.now == 8


def test_host_halt_leaves_the_other_context_alone():
    p = make([SPIN0], [jump(JMP, 64)], mask=3)
    run(p, 7)
    p.halt(1)
    run(p, 6)
    assert p.running(1) and [c for c, _, _ in slots(p, 1)] == [2, 4, 6, 8, 10, 12]


def test_unowned_uo_out_shows_its_idle_value():
    # C2.8, halted, running and after a commit to the same logical index.
    pins = {9: pin("Unowned", 0, idle=True), 10: pin("Unowned", 0), 1: pin(idle=True)}
    p = make([HALT], mask=0, pins=pins)
    assert p.step(0) == (0, 0, 1 << 2)
    before, after = commit_once(pins, 0, 0xFF, 0xFF)
    assert before == after == (0, 0, 1 << 2)


def test_idle_values_while_halted_and_until_first_commit():
    p = make([jump(JMP, 0)], mask=0, pins={8: pin("Ctx0", idle=True), 9: pin("Ctx1")})
    assert p.step(0) == (0, 0, 2)
    assert start(p, 1) == (0, 0, 2)
    assert set(run(p, 6)) == {(0, 0, 2)}


# --- Decode, illegal words, addresses ----------------------------------------------------------
def test_decoder_legal_count():
    # Hand count from isa.md, in table order (ops 0..A).
    expected = (1024 + 1024 + 7 * 16 + 8 + 2048 + 1024 + 768 + 12 + 4 * 8 + 4 + 4 + 1 + 1
                + 4096 + 4096 + 8 + 1 + 4 + 1 + 1 + 8 * 5 + 1 + 1 + 16 + 4 + 4 + 32 + 256)
    isa = Isa()
    assert sum(isa.decode(w) is not None for w in range(65536)) == expected


def illegal_words():
    entries = json.loads(SPEC.read_text())["instructions"]
    words = [op << 12 | low for op in range(0xB, 0x10) for low in (0, 1, 0xFFF)]
    for e in entries:
        base = e["match_value"]
        for f in e["fields"]:
            base |= f["min"] << f["lo"]
        if e["id"] == "disarm":  # some of its low bits select `arm` instead
            words += [base | x for x in (8, 0x80, 6, 7, 0x10, 0x70)]
            continue
        words += [base | 1 << b for b in range(16) if e["must_be_zero_mask"] >> b & 1]
    words += [alu(f, 0) for f in range(9, 16)]                    # unassigned alu values
    words += [0x5C00, 0x5CFF]                                     # stg field 3
    words += [0x6000 | s << 8 for s in range(0xB, 0x10)]          # unassigned op 6 subs
    words += [0x9000 | s << 8 for s in range(0xB, 0x10)]          # unassigned op 9 subs
    return sorted(set(words))


@pytest.mark.parametrize("word", illegal_words(), ids=hex)
def test_illegal_word_faults(word):
    p = make([word], [NOP, jump(JMP, 64)], mask=3)
    run(p, 10)
    assert (p.fault(0), p.running(0)) == (2, False)
    assert (p.fault(1), p.running(1)) == (0, True)
    assert slots(p, 0) == [(1, 0, False)]


def out_of_range_image(words):
    # Address 0 pushes to the host: an aliased access to 128 would be visible as a push.
    return Pex(image(words), config(entry=(1, 1)))


DEC_LOOP = djnz(0, 128)  # r0 = 0 wraps to 255: taken


@pytest.mark.parametrize("words, faults_at", [
    ([push(0), jump(JMP, 128)], 1),   # C2.6: in the branch's own slot
    ([push(0), jump(CALL, 255)], 1),
    ([push(0), DEC_LOOP], 1),
    ([push(0), jump(JMP, 127)] + [0xFFFF] * 125 + [NOP], 5),          # runs past 127: next slot
    ([push(0), jump(JMP, 127)] + [0xFFFF] * 125 + [jump(JZ, 0)], 5),  # untaken branch at 127
])
def test_out_of_range_address_is_not_aliased(words, faults_at):
    p = out_of_range_image(words)
    start(p, 1)
    run(p, faults_at)
    assert p.running(0) and p.fault(0) == 0
    run(p, 1)
    assert not p.running(0) and p.fault(0) == 2
    run(p, 10)
    assert p.state(0)["tx"] == [] and slots(p)[-1][0] == faults_at


@pytest.mark.parametrize("setup, branch", [
    (NOP, jump(JZ, 200)), (NOP, jump(JC, 128)), (NOP, jump(JTO, 255)),
    (ldi(0, 1), djnz(0, 200)),
])
def test_untaken_out_of_range_branch_is_harmless(setup, branch):
    p = make([setup, branch, jump(JMP, 2)])
    run(p, 10)
    assert p.fault(0) == 0 and slots(p)[1:3] == [(3, 1, True), (5, 2, True)]


def test_unused_words_trap():
    p = make([NOP])
    run(p, 6)
    assert p.fault(0) == 2 and slots(p)[-1] == (3, 1, False)


# --- HOST_CFG, start, structural validation -----------------------------------------------------
BAD_CONFIGS = [
    (dict(pins={8: pin("Ctx0", 0, "Open_drain")}), 3, 3),
    (dict(entry=(128, 64)), 3, 3),
    (dict(input_map=[[0] * 7 + [13], [0] * 8]), 3, 3),
    (dict(input_map=[[0] * 7 + [13], [0] * 8]), 2, 0),  # only masked contexts are checked
    (dict(entry=(128, 64)), 2, 0),
]


@pytest.mark.parametrize("cfg, mask, code", BAD_CONFIGS)
def test_host_cfg(cfg, mask, code):
    p = make([NOP], [jump(JMP, 64)], mask=mask, **cfg)
    for c in (0, 1):
        masked = mask >> c & 1
        assert p.fault(c) == (code if masked else 0)
        assert p.running(c) == bool(masked and not code)


@pytest.mark.parametrize("word, code", [(0xFFFF, 2), (fault(3), 0)])
def test_start_is_all_or_nothing(word, code):
    # C2.9: ctx0 has a fault (or firmware fault), so start(3) starts neither.
    p = make([word], [jump(JMP, 64)])
    run(p, 3)
    start(p, 3)
    assert p.host_error and not p.running(0) and not p.running(1)
    assert p.fault(0) == code and p.fault(1) == 0
    start(p, 2)  # a frame without ctx0 is fine
    assert p.running(1)
    p.clear_faults(1)
    assert not p.host_error
    start(p, 3)
    assert p.running(0) and p.running(1) and not p.host_error


def test_host_cfg_spares_a_running_context_and_the_host_error_flag():
    p = make([SPIN0], [NOP], mask=1, input_map=[[0] * 8, [15] * 8])
    run(p, 5)
    start(p, 3)
    assert p.running(0) and p.fault(0) == 0
    assert not p.running(1) and p.fault(1) == 3 and not p.host_error
    start(p, 2)  # now HOST_CFG itself is an uncleared fault
    assert p.host_error and p.fault(1) == 3


def test_fault_check_comes_before_the_configuration_check():
    # C2.14: ctx0's fault rejects the frame, ctx1's illegal input map is not reported.
    p = make([0xFFFF], [NOP], input_map=[[0] * 8, [15] * 8])
    run(p, 3)
    start(p, 3)
    assert p.host_error and (p.fault(0), p.fault(1)) == (2, 0)


def test_restart_gives_an_identical_run():
    p = make(STAGE1 + [arm(0, HIGH), wait_t(15), at(8), stg(OUT, 0), at(5), NOP, NOP, NOP, HALT])
    first = run(p, 60)
    start(p, 1)
    assert run(p, 60) == first and any(e for _, e, _ in first)


@pytest.mark.parametrize("breakage", [
    lambda i, c: i.update(words=[0] * 129), lambda i, c: i.update(words=[65536]),
    lambda i, c: i.update(format="x"), lambda i, c: i.pop("words"),
    lambda i, c: c.update(extra=1), lambda i, c: c.pop("entry"),
    lambda i, c: c["outputs"].pop(), lambda i, c: c["outputs"][0].update(owner=["Ctx2"]),
    lambda i, c: c["outputs"][0].update(logical=8), lambda i, c: c.update(trace_mode=["None"]),
    lambda i, c: c.update(entry=[0, 256]), lambda i, c: c["input_map"][0].pop(),
    lambda i, c: c["outputs"][0].update(idle=0), lambda i, c: c.update(entry=[True, 0]),
])
def test_malformed_input_raises(breakage):
    i, c = image([NOP]), config()
    breakage(i, c)
    with pytest.raises(ValueError):
        Pex(i, c)


@pytest.mark.parametrize("kw", [dict(s=3), dict(params=((0,) * 4, (0, 0, 0, 65536))),
                                dict(params=((0,) * 4,))])
def test_malformed_arguments_raise(kw):
    with pytest.raises(ValueError):
        Pex(image([NOP]), config(), **kw)


# --- FIFOs -------------------------------------------------------------------------------------------
def test_push_blocks_when_full_and_keeps_order():
    # PUSH, ADD, JMP is a 6-cycle loop: pushes at 5, 11, 17, 23 fill the FIFO, the fifth
    # at 29 blocks.
    p = make([ldi(0, 5), ldi(1, 1), push(0), alu(ADD, 0, 1), jump(JMP, 2)])
    run(p, 60)
    assert p.state(0)["tx"] == [5, 6, 7, 8]
    blocked = [c for c, a, d in slots(p) if a == 2 and not d]
    assert blocked == list(range(29, 60, 2))
    assert p.pop(0) == 5
    run(p, 2)  # cycle 61 completes the push
    assert slots(p)[-1] == (61, 2, True)
    assert [p.pop(0) for _ in range(4)] == [6, 7, 8, 9]
    assert p.flags(0) == 0
    assert p.pop(0) == 0 and p.flags(0) == 8


def test_pull_blocks_when_empty_and_keeps_order():
    p = make([pull(0), pull(1), pull(2), jump(JMP, 3)])
    run(p, 10)
    assert [d for _, _, d in slots(p)] == [False] * 5
    for b in (0x11, 0x22, 0x33):
        p.push(0, b)
    run(p, 6)
    assert p.state(0)["r"][:3] == [0x11, 0x22, 0x33] and p.flags(0) == 0


def test_host_push_overflow_drops_the_byte():
    p = make([HALT], mask=0)
    for b in range(5):
        p.push(1, b)
        assert p.state(1)["rx"] == list(range(b)) and p.flags(1) == 0
        p.step(0)  # also with everything halted, a push acts in the next step
    assert p.flags(1) == 4 and p.flags(0) == 0
    assert p.state(1)["rx"] == [0, 1, 2, 3]


@pytest.mark.parametrize("push_in, pulled_at", [(4, 5), (5, 7), (6, 7)])
def test_pull_does_not_see_a_push_of_the_same_cycle(push_in, pulled_at):
    # C2.10. PULL retries in odd cycles.
    p = make([pull(0), jump(JMP, 1)])
    run(p, push_in)
    p.push(0, 0x5A)
    run(p, 6)
    assert [c for c, a, d in slots(p) if a == 0 and d] == [pulled_at]
    assert p.state(0)["r"][0] == 0x5A


@pytest.mark.parametrize("push_in, rx, flags", [(5, [2, 3, 4], 4), (6, [2, 3, 4, 9], 0)])
def test_push_to_full_fifo_is_dropped_even_if_firmware_pulls(push_in, rx, flags):
    # The PULL at 5 makes room only for a push in cycle 6 or later.
    p = make([NOP, NOP, pull(0), jump(JMP, 3)], mask=0)
    for b in (1, 2, 3, 4):
        p.push(0, b)
        p.step(0)
    start(p, 1)
    run(p, push_in)
    p.push(0, 9)
    run(p, 3)
    assert p.state(0)["r"][0] == 1 and p.state(0)["rx"] == rx and p.flags(0) == flags


def test_pushes_to_both_contexts_before_one_step():
    p = make([HALT], mask=0)
    p.push(0, 1)
    p.push(1, 2)
    p.step(0)
    assert p.state(0)["rx"] == [1] and p.state(1)["rx"] == [2]


def test_push_and_halt_before_one_step():
    p = make([pull(0), jump(JMP, 1)])
    run(p, 5)
    p.halt(1)
    p.push(0, 7)
    run(p, 3)
    assert not p.running(0) and p.state(0)["rx"] == [7]


# --- 6 trace -------------------------------------------------------------------------------------------
def drain(p, ctx=0):
    out = []
    while (e := p.trace_pop(ctx)) is not None:
        out.append(e)
    return out


TRACE_PROG = STAGE1 + [arm(4, RISE), at(20), mark(0x42), jump(JMP, 6)]  # AT at 9, MARK at 11


@pytest.mark.parametrize("mode, entries", [
    ("Mark", [(0x42, 11)]),
    ("Events", [(0x42, 11), (4, 17)]),   # pad 15 -> CAPT 17, tag = logical pin
    ("Commits", [(1, 20)]),              # tag = logical out, time = D
])
def test_trace_modes_and_times(mode, entries):
    p = make(TRACE_PROG, trace=mode)
    run(p, 30, rises(15, 4))
    assert drain(p) == entries


def test_trace_time_is_24_bits():
    p = make([mark(1), HALT])
    p.now = 0x5000000 - 2 + 0x1000000  # MARK one cycle later: ...FFFFFF
    run(p, 2)
    assert drain(p) == [(1, 0xFFFFFF)]


def test_trace_lost_drops_the_new_entry():
    p = make([mark(i) for i in range(9)] + [HALT])
    run(p, 16)
    assert p.flags(0) == 0
    run(p, 10)
    assert p.flags(0) == 2
    assert drain(p) == [(i, 1 + 2 * i) for i in range(8)]


# --- 8 ALU, control, SR, parameters ----------------------------------------------------------------------
def one(word, **state):
    p = make([word] + [NOP] * 8, params=((0x1234, 0xABCD, 0, 0), (0,) * 4))
    for name, value in state.items():
        setattr(p.ctx[0], name, value)
    run(p, 2)
    return p.state(0)


@pytest.mark.parametrize("word, a, b, c_in, res, z, c", [
    (alu(ADD, 0, 1), 200, 100, 0, 44, 0, 1), (alu(ADD, 0, 1), 128, 128, 0, 0, 1, 1),
    (alu(ADD, 0, 1), 1, 2, 1, 3, 0, 0),  # C in is not added
    (alu(SUB, 0, 1), 5, 5, 0, 0, 1, 1), (alu(SUB, 0, 1), 4, 5, 1, 255, 0, 0),
    (alu(SUB, 0, 1), 6, 5, 0, 1, 0, 1),
    (alu(CMP, 0, 1), 5, 5, 0, 5, 1, 1), (alu(CMP, 0, 1), 4, 5, 1, 4, 0, 0),
    (cmpi(0, 7), 7, 0, 0, 7, 1, 1), (cmpi(0, 8), 7, 0, 1, 7, 0, 0),
    (alu(AND, 0, 1), 0xF0, 0x0F, 1, 0, 1, 1), (alu(OR, 0, 1), 0xF0, 0x0F, 0, 0xFF, 0, 0),
    (alu(XOR, 0, 1), 0xFF, 0xFF, 1, 0, 1, 1), (alu(AND, 0, 1), 1, 2, 0, 0, 1, 0),
    (alu(SHL, 0), 0x81, 0, 0, 0x02, 0, 1), (alu(SHL, 0), 0x01, 0, 1, 0x02, 0, 0),
    (alu(SHL, 0), 0x80, 0, 0, 0, 1, 1), (alu(SHR, 0), 0x81, 0, 0, 0x40, 0, 1), (alu(SHR, 0), 0x01, 0, 0, 0, 1, 1),
])
def test_alu_and_flags(word, a, b, c_in, res, z, c):
    st = one(word, r=[a, b, 0, 0], z=0, c=c_in)
    assert (st["r"][0], st["r"][1], st["z"], st["c"]) == (res, b, z, c)


@pytest.mark.parametrize("word", [alu(MOV, 2, 1), ldi(2, 0), stsr(2), ldp(2, 2, 0), ldsr(1),
                                  pull(2), djnz(3, 5)])
@pytest.mark.parametrize("z, c", [(0, 1), (1, 0)])
def test_instructions_that_leave_flags(word, z, c):
    # Every result written here is 0 with z = 0, and 9 (where possible) with z = 1.
    v = 9 * z
    st = one(word, z=z, c=c, r=[0, v, 5, v + 1], sr=v, rx=[v])
    assert (st["z"], st["c"]) == (z, c)


@pytest.mark.parametrize("cond, flag, when", [
    (JZ, "z", 1), (JNZ, "z", 0), (JC, "c", 1), (JNC, "c", 0), (JTO, "to", 1), (JNTO, "to", 0)])
def test_conditional_jumps(cond, flag, when):
    assert one(jump(cond, 9), **{flag: when})["pc"] == 9
    assert one(jump(cond, 9), **{flag: 1 - when})["pc"] == 1


def test_djnz_loop_leaves_flags():
    # LDI, CMPI 3-3 (Z=1), three DJNZ: two taken, one not, then HALT at 1 + 2*5 = 11.
    p = make([ldi(0, 3), cmpi(0, 3), djnz(0, 2), HALT])
    run(p, 12)
    assert [a for _, a, _ in slots(p)] == [0, 1, 2, 2, 2, 3]
    assert p.state(0)["z"] == 1 and p.state(0)["r"][0] == 0
    assert one(djnz(0, 7), r=[0, 0, 0, 0])["pc"] == 7  # 0 wraps to 255, non-zero


def test_call_ret():
    #               0          1              2    3
    p = make([jump(CALL, 3), jump(CALL, 3), HALT, RET])  # the link can be used again
    run(p, 12)
    assert [a for _, a, _ in slots(p)] == [0, 3, 1, 3, 2] and p.fault(0) == 0


@pytest.mark.parametrize("prog, addrs", [
    ([RET], [0]),                                         # bare RET
    ([jump(CALL, 2), HALT, jump(CALL, 1)], [0, 2]),       # nested CALL
    ([jump(CALL, 2), RET, RET], [0, 2, 1]),               # RET cleared the link
])
def test_call_ret_misuse_is_illegal(prog, addrs):
    # C2.5
    p = make(prog)
    run(p, 12)
    assert [a for _, a, _ in slots(p)] == addrs and not slots(p)[-1][2]
    assert p.fault(0) == 2


def test_start_clears_the_link():
    p = make([jump(CALL, 1), HALT])
    for _ in range(2):  # a stale link would make the second CALL ILLEGAL
        run(p, 8)
        assert p.fault(0) == 0 and not p.running(0)
        start(p, 1)


def test_ldp_halves():
    assert one(ldp(2, 0, 0))["r"][2] == 0x34
    assert one(ldp(2, 0, 1))["r"][2] == 0x12
    assert one(ldp(3, 1, 1))["r"][3] == 0xAB


def test_stage_forms():
    st = one(stgr(OE, 2), r=[0, 0, 0x5A, 0])
    assert st["stage"] == {"out": 0, "oe": 0x5A, "mask": 0}
    assert one(stg(MASK, 0xC3))["stage"]["mask"] == 0xC3


@pytest.mark.parametrize("sr, msb, lsb", [(0x80, 1, 0), (0x01, 0, 1)])
def test_outb_outl_do_not_shift(sr, msb, lsb):
    for word, bit in ((outb(3), msb), (outl(3), lsb)):
        st = one(word, sr=sr, out=0xF7 if bit else 0xFF)
        assert st["stage"]["out"] == (0xFF if bit else 0xF7) and st["sr"] == sr


def test_sr_transfers_and_shifts():
    assert one(ldsr(1), r=[0, 0x9C, 0, 0])["sr"] == 0x9C
    assert one(stsr(1), sr=0x9C)["r"][1] == 0x9C
    assert one(SSL, sr=0x9D)["sr"] == 0x3A
    assert one(SSR, sr=0x9D)["sr"] == 0x4E
    assert one(inb(2), sr=0x9C, sample=0x04)["sr"] == 0x39
    assert one(inr(2), sr=0x1D, sample=0x04)["sr"] == 0x8E


@pytest.mark.parametrize("out, shift, order", [
    (outb(0), SSL, [0, 0, 1, 0, 1, 1, 0, 1]), (outl(0), SSR, [1, 0, 1, 1, 0, 1, 0, 0])])
def test_non_palindromic_byte_both_orders(out, shift, order):
    # 0x2D, one bit every 10 cycles: commits at 20, 30, ..., visible one later.
    prog = [ldi(0, 0x2D), ldsr(0), stg(MASK, 1), stg(OE, 1), ldi(1, 8), stg(OUT, 0), SYNC,
            out, shift, at(10), djnz(1, 7), jump(JMP, 11)]
    p = make(prog)  # SYNC executes at 13, so commits at 23, 33, ..., 93
    res = run(p, 110)
    assert [res[24 + 10 * i][0] for i in range(8)] == order
    assert [res[33 + 10 * i][0] for i in range(8)] == order


# --- 4.6 firmware fault ------------------------------------------------------------------------------------
@pytest.mark.parametrize("code", range(16))
def test_firmware_fault_code(code):
    p = make([fault(code)], [jump(JMP, 64)], mask=3)
    run(p, 5)
    assert p.fw_fault(0) == 0x10 | code and p.fault(0) == 0
    assert not p.running(0) and p.running(1) and p.fw_fault(1) == 0
    p.clear_faults(1)
    assert p.fw_fault(0) == 0


# --- Trace collisions, and readings chosen where the spec is open (README): pinned here so a change is deliberate ----------------
def test_reading_level_that_stays_true_overruns():
    # Level true throughout, ARM at 3: CAPT = 4, the match in cycle 5 overruns.
    p = make([NOP, arm(0, HIGH), jump(JMP, 2)])
    run(p, 5, lambda k: 1)
    assert p.flags(0) == 0
    run(p, 1, lambda k: 1)
    assert p.flags(0) == 1 and p.state(0)["capt"] == 4


def test_reading_match_in_the_cycle_wait_consumes_is_an_overrun():
    # Edges in sync cycles 12 and 13; WAIT consumes CAPT = 12 in slot 13.
    p = make([arm(0, EITHER), WAIT, jump(JMP, 2)])
    run(p, 20, lambda k: k == 10)
    assert p.state(0)["ref"] == 12 and not p.state(0)["captured"] and p.flags(0) == 1


def test_reading_tie_event_is_traced():
    p = make([arm(2, RISE), wait_t(21), jump(JMP, 2)], trace="Events")
    run(p, 25, rises(19, 2))
    assert drain(p) == [(2, 21)] and p.state(0)["to"] == 0


def test_reading_halted_context_is_inert_and_now_holds():
    p = make([arm(0, EITHER), HALT], [NOP] * 5 + [HALT], mask=3, trace="Events")
    run(p, 30, lambda k: k // 3 & 1)  # ctx1's HALT executes at 12
    assert p.now == 13
    assert p.flags(0) == 0 and drain(p) == []


@pytest.mark.parametrize("mode, pad, entries, flags", [
    ("Events", 11, [(5, 13)], 2),               # C2.7: MARK dropped, TRACE_LOST
    ("Events", 10, [(5, 12), (0x99, 13)], 0),
    ("Mark", 11, [(0x99, 13)], 0),
])
def test_one_trace_entry_per_cycle(mode, pad, entries, flags):
    p = make([arm(5, RISE)] + [NOP] * 5 + [mark(0x99), HALT], trace=mode)
    run(p, 16, rises(pad, 5))
    assert drain(p) == entries and p.flags(0) == flags


def test_one_trace_entry_limit_is_per_context():
    p = make([arm(5, RISE), jump(JMP, 1)], [NOP] * 5 + [mark(0x99), HALT], mask=3, trace="Events")
    run(p, 16, rises(10, 5))  # ctx0 captures in 12, ctx1's MARK executes in 12
    assert drain(p, 0) == [(5, 12)] and drain(p, 1) == [(0x99, 12)]
    assert p.flags(0) == p.flags(1) == 0


def test_mark_next_to_an_overrun_match_is_kept():
    # Only a capture makes a trace entry: edges in 7 (CAPT) and 13 (overrun, MARK at 13).
    p = make([arm(5, EITHER)] + [NOP] * 5 + [mark(0x99), HALT], trace="Events")
    run(p, 16, lambda k: (5 <= k < 11) << 5)
    assert drain(p) == [(5, 7), (0x99, 13)] and p.flags(0) == 1


def test_ret_to_128_traps_in_the_next_slot():
    # C2.12: CALL at 127 saves 128. RET (address 2, slot 5) completes, slot 7 is ILLEGAL.
    p = make([jump(JMP, 127)] + [NOP] * 1 + [RET] + [0xFFFF] * 61,
             [0xFFFF] * 63 + [jump(CALL, 2)])
    run(p, 12)
    assert [(c, d) for c, _, d in slots(p)] == [(1, True), (3, True), (5, True), (7, False)]
    assert p.fault(0) == 2


def test_run_speed():
    import time
    p = make([SPIN0], [jump(JMP, 64)], mask=3)
    t = time.perf_counter()
    run(p, 5000)
    assert time.perf_counter() - t < 1
