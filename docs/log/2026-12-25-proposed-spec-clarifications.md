# Proposed spec clarifications, 25 December 2026

Status: PROPOSED, awaiting approval by the project owner. These settle points the October design and
`spec/` leave open. They override both, and the earlier clarifications, where they conflict.

1. **WAIT and a match in its own slot.** A condition match in cycle k counts as captured for a WAIT
   executing in cycle k, with CAPT = k. This holds for every WAIT form, not only at the timeout tie.
   The usual comparison with T still applies.
2. **Carry.** After sub, cmp and cmpi, C = 1 when no borrow occurred (a >= b, unsigned). After add, C is
   the carry out. shl/shr put the shifted-out bit in C. Other ALU operations leave C unchanged.
3. **Zero.** Every ALU operation except mov sets Z from its result (cmp/cmpi from the difference).
   mov, ldi, ldp, pull, stsr and djnz change no flag.
4. **INB and INR wait for a pending sample.** While the action record is valid and has its sample flag
   set, INB and INR block, as AT does on a full record. So `at +n, sample` followed by `inb j` always
   reads the new sample. They do not block on a pending action without the sample flag.
5. **Call and return.** The link register is one deep and has a valid bit, clear at START. CALL sets it.
   RET uses the link and clears it. CALL while it is set, and RET while it is clear, are ILLEGAL.
6. **Addresses outside memory.** A taken jump, call or djnz to an address >= 128 raises ILLEGAL in the
   branch's own slot. An untaken one has no such effect. Running past word 127 raises ILLEGAL in the next
   slot. An entry address >= 128 gives HOST_CFG at START.
7. **One trace entry per context per cycle.** In EVENTS mode, if a capture and a MARK fall in the same
   cycle, the capture is recorded, the MARK is dropped and TRACE_LOST is set.
8. **Unowned `uo_out` pins** show their configured idle value.
9. **START is all or nothing.** If any masked context has an uncleared fault or firmware fault, the whole
   frame is rejected with a host error and nothing starts. The same check applies even if the other masked
   context could start. HOST_CFG is set only on masked contexts that are not running. HOST_CFG does not
   set the host error flag.
10. **Host actions take effect at a clock edge.** A host halt or FIFO push acts during one cycle k, on the
    state at the start of k, and takes effect at the edge ending k. A halt in cycle k therefore suppresses
    that context's instruction and commit in k, and the pins show the halted state from k+1. Event capture
    in cycle k still happens. A push in cycle k to a FIFO that is full at the start of k is dropped even
    if firmware pulls in k. A PULL in k does not see a byte pushed in k.

Confirmed as already read by the model: event unit inert while halted; a match while a WAIT consumes an
earlier capture is an overrun; START clears all execution state but not FIFOs, trace or sticky flags;
FAULT sets only the firmware fault field; staged oe is ignored on open-drain pins; the COMMITS tag is the
unmasked staged out value; MARK records nothing in COMMITS mode; NOW holds while nothing runs.

Added after the first review of the rules above:

11. **REF at START.** If no context was running, NOW restarts at 0 and REF is 0. If the other context was
    already running, REF is the value of NOW in the cycle in which the Start acted, which is one less than
    the first cycle of the joining context's run.
12. **CALL in word 127** saves return address 128. The RET that uses it completes, and the next slot raises
    ILLEGAL (rule 6, running past the end). It never aliases to word 0.
13. **Flags, completed.** ldsr changes no flag. shl and shr set Z from their result.
14. **Uncleared fault and illegal configuration together at START.** The fault check comes first: host error,
    no HOST_CFG.
15. **Firmware HALT or a fault in cycle k** still lets an event be captured in k, like a host halt (rule 10).
16. **Start follows rule 10 too.** A Start acts during one cycle k, on the state at the start of k, and takes
    effect at the edge ending k. "Running", "uncleared fault" and "no context was running" in rules 9, 11 and 14
    all refer to that state. So a Start on a context that halts or faults in k is still a no-op on a running
    context, with no error, and that context ends up stopped. If the other context stops in k, the started one still joins the
    run in progress: NOW = k+1 in its first cycle and REF = k.
