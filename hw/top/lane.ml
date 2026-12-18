open! Base
open Hardcaml
open Signal
open Always

type state =
  { run : Variable.t
  ; pc : Variable.t
  ; fault : Variable.t
  ; fw_fault : Variable.t
  }

let state spec =
  let r width = Variable.reg spec ~width in
  { run = r 1; pc = r 8; fault = r 2; fw_fault = r 5 }
;;

type result =
  { commit : Signal.t
  ; out : Signal.t
  ; oe : Signal.t
  ; mask : Signal.t
  ; active : Signal.t
  ; status : (int * Signal.t) list
  ; fifo_data : Signal.t
  ; trace_data : Signal.t
  }

let create spec (bus : Host_spi.t) st ~id ~now ~execute ~word:w ~legal ~inputs
    ~params ~entry ~entry_write ~start ~step ~abort ~clear ~bad_config ~trace_mode =
  let r width = Variable.reg spec ~width in
  let pc = st.pc.value in
  let running = st.run.value in
  let issue = running &: execute &: ~:abort in
  let op i = w.:[15, 12] ==:. i and code i = w.:[15, 8] ==:. i in
  let imm = sel_bottom w 8 and sub = w.:[11, 8] and j = w.:[2, 0] in
  let param = mux w.:[1, 0] params in
  let sr = r 8 and regs = List.init 4 ~f:(fun _ -> r 8) in
  let z = r 1 and carry = r 1 and timeout = r 1 in
  let link = r 8 and linked = r 1 and steps = r 8 in
  let rd = mux2 (op 0 |: op 1 |: op 4) w.:[11, 10] w.:[7, 6] in
  let read index = mux index (List.map regs ~f:Variable.value) in
  let a = read rd and b = mux2 (op 1) imm (read w.:[5, 4]) in
  let sum = uresize a 9 +: uresize b 9 in
  let diff = uresize a 9 -: uresize b 9 in
  let alu =
    mux sub [ b; sel_bottom sum 8; sel_bottom diff 8; a &: b; a |: b; a ^: b
            ; sel_bottom diff 8; sll a 1; srl a 1 ]
  in
  let jump =
    op 3 &: mux w.:[10, 8]
      [ vdd; z.value; ~:(z.value); carry.value; ~:(carry.value); vdd
      ; timeout.value; ~:(timeout.value) ]
  in
  let branch = jump |: (op 4 &: (a <>:. 1)) in
  let next_pc = mux2 branch imm (mux2 (code 0x95) link.value (pc +:. 1)) in
  let illegal =
    ~:legal |: msb pc |: (branch &: msb imm)
    |: (code 0x35 &: linked.value) |: (code 0x95 &: ~:(linked.value))
  in
  (* Physical sampling runs every cycle, including the other context's slot. *)
  let arm = r 3 and pin = r 3 and captured = r 1 and capt = r 32 in
  let level x = mux pin.value (bits_lsb x) in
  let prev = level (reg spec inputs) and curr = level inputs in
  let hit =
    running &: mux arm.value
      [ gnd; ~:prev &: curr; prev &: ~:curr; prev ^: curr; curr; ~:curr; gnd ]
  in
  let capture = hit &: ~:(captured.value) in
  let event_time = mux2 captured.value capt.value now in
  let reference = r 32 and deadline = r 32 and pending = r 1 in
  let stage = r 8 and oe = r 8 and mask = r 8 in
  let saved = r 8 and saved_oe = r 8 and saved_mask = r 8 in
  let sample = r 8 and sampling = r 1 in
  let at = op 7 |: code 0x90 and wait = op 8 |: code 0x91 |: code 0x92 in
  let offset =
    mux2 (op 9) param (uresize (mux2 (op 7) (gnd @: w.:[10, 0]) w.:[11, 0]) 16)
  in
  let target = reference.value +: uresize offset 32 in
  let delta = target -: now in
  let late = at &: ~:(pending.value) &: (msb delta |: (delta <:. 2)) in
  let event =
    (captured.value |: hit) &: (code 0x91 |: ~:(msb (target -: event_time)))
  in
  let expired = ~:(code 0x91) &: (msb delta |: (delta ==:. 0)) in
  let failed = issue &: (illegal |: late |: code 0x97) in
  let stop = abort |: failed |: (issue &: (code 0x96 |: (steps.value ==:. 1))) in
  let active = running &: ~:stop in
  let commit = active &: pending.value &: (deadline.value ==: now) in
  (* Snapshot queue availability when the SPI response begins. An empty read
     must not consume a byte that arrived while the host was shifting. *)
  let rx_pop = wire 1 and tx_put = wire 1 in
  let rx_push = bus.finish &: bus.is (Fifo_push id) in
  let rx = Pex_fifo.create spec ~depth:4 ~push:rx_push ~data:bus.data ~pop:rx_pop in
  let tx_valid = r 1 in
  let tx_read = bus.finish &: bus.is (Fifo_pop id) in
  let tx = Pex_fifo.create spec ~depth:4 ~push:tx_put ~data:a ~pop:(tx_read &: tx_valid.value) in
  let blocked =
    (at &: pending.value)
    |: (wait &: ~:(event |: expired))
    |: ((code 0x65 |: code 0x66) &: pending.value &: sampling.value)
    |: (code 0x98 &: tx.full) |: (code 0x99 &: rx.empty)
  in
  let retire = issue &: ~:failed &: ~:blocked in
  rx_pop <== (retire &: code 0x99);
  tx_put <== (retire &: code 0x98);
  let mark = retire &: op 10 in
  let log_event = (trace_mode ==:. 1) &: capture in
  let log_commit = (trace_mode ==:. 2) &: commit in
  let log_mark = (trace_mode <>:. 2) &: mark in
  let log = log_event |: log_commit |: log_mark in
  let tag = mux2 log_event (uresize pin.value 8) (mux2 log_commit saved.value imm) in
  let trace_read = bus.is (Trace_pop id) in
  let trace_valid = r 1 and trace_word = r 32 in
  let trace =
    Pex_fifo.create spec ~depth:8 ~push:log ~data:(sel_bottom now 24 @: tag)
      ~pop:(bus.finish &: trace_read &: (bus.index ==:. 3) &: trace_valid.value)
  in
  let flags = r 4 in
  let flag_events =
    (tx_read &: ~:(tx_valid.value)) @: (rx_push &: rx.full)
    @: ((log &: trace.full) |: (log_event &: log_mark)) @: (hit &: captured.value)
  in
  let input_bit = mux j (bits_lsb sample.value) in
  let bit_mask = binary_to_onehot j in
  let out_bit = mux2 (code 0x63) (msb sr.value) (lsb sr.value) in
  let write_reg =
    op 0 |: (op 2 &: (sub <>:. 6)) |: op 4 |: code 0x68 |: code 0x99 |: code 0x9a
  in
  let result =
    mux2 (op 0) imm
      (mux2 (op 2) alu
         (mux2 (op 4) (a -:. 1)
            (mux2 (code 0x68) sr.value
               (mux2 (code 0x99) rx.head (mux2 w.:(4) (sel_top param 8) (sel_bottom param 8))))))
  in
  let set_stage =
    List.mapi [ stage; oe; mask ] ~f:(fun n dst ->
      when_ ((op 5 &: (w.:[11, 10] ==:. n)) |: code (0x60 + n))
        [ dst <-- mux2 (op 5) imm a ])
  in
  compile
    [ when_ (bus.prepare &: bus.is (Fifo_pop id)) [ tx_valid <-- ~:(tx.empty) ]
    ; when_ (bus.prepare &: trace_read &: (bus.index ==:. 0))
        [ trace_valid <-- ~:(trace.empty); trace_word <-- trace.head ]
    ; flags <-- (mux2 clear (zero 4) flags.value |: flag_events)
    ; when_ clear [ st.fault <--. 0; st.fw_fault <--. 0 ]
    ; when_ bad_config [ st.fault <--. 3 ]
    ; when_ start
        [ st.run <--. 1; st.pc <-- entry; reference <-- now
        ; proc (List.map (regs @ [ sr; z; carry; timeout; linked; stage; mask; oe
                                   ; sample; steps; captured; pending; arm ])
                  ~f:(fun x -> x <--. 0))
        ]
    ; when_ entry_write [ st.pc <-- bus.data; reference <-- now ]
    ; when_ step
        [ st.run <--. 1; steps <-- (gnd @: sel_bottom bus.data 7) +:. 1 ]
    ; when_ capture [ captured <--. 1; capt <-- now ]
    ; when_ commit
        [ pending <--. 0; when_ sampling.value [ sample <-- inputs ] ]
    ; when_ (issue &: (steps.value <>:. 0)) [ steps <-- steps.value -:. 1 ]
    ; when_ retire
        [ st.pc <-- next_pc
        ; when_ write_reg
            (List.mapi regs ~f:(fun i dst -> when_ (rd ==:. i) [ dst <-- result ]))
        ; when_ (op 1 |: (op 2 &: (sub <>:. 0)))
            [ z <-- (mux2 (op 1) (sel_bottom diff 8) alu ==:. 0)
            ; when_ (code 0x21) [ carry <-- msb sum ]
            ; when_ (op 1 |: code 0x22 |: code 0x26) [ carry <-- ~:(msb diff) ]
            ; when_ (code 0x27) [ carry <-- msb a ]
            ; when_ (code 0x28) [ carry <-- lsb a ]
            ]
        ; when_ (code 0x35) [ link <-- pc +:. 1; linked <--. 1 ]
        ; when_ (code 0x95) [ linked <--. 0 ]
        ; proc set_stage
        ; when_ (code 0x63 |: code 0x64)
            [ stage <-- ((stage.value &: ~:bit_mask) |: mux2 out_bit bit_mask (zero 8)) ]
        ; when_ (code 0x65) [ sr <-- lsbs sr.value @: input_bit ]
        ; when_ (code 0x66) [ sr <-- input_bit @: msbs sr.value ]
        ; when_ (code 0x67) [ sr <-- a ]
        ; when_ (code 0x69) [ sr <-- sll sr.value 1 ]
        ; when_ (code 0x6a) [ sr <-- srl sr.value 1 ]
        ; when_ (code 0x94) [ captured <--. 0; arm <-- j; pin <-- w.:[6, 4] ]
        ; when_ (code 0x93) [ reference <-- now ]
        ; when_ wait
            [ timeout <-- ~:event
            ; reference <-- mux2 event event_time target
            ; when_ event [ captured <--. 0 ]
            ]
        ; when_ at
            [ reference <-- target; deadline <-- target; pending <--. 1
            ; saved <-- stage.value; saved_oe <-- oe.value; saved_mask <-- mask.value
            ; sampling <-- mux2 (op 7) w.:(11) w.:(4)
            ]
        ]
    ; when_ failed
        [ if_ illegal [ st.fault <--. 2 ]
            [ if_ late [ st.fault <--. 1 ] [ st.fw_fault <-- vdd @: sel_bottom w 4 ] ]
        ]
    ; when_ stop [ st.run <--. 0; pending <--. 0 ]
    ];
  let base = 0x20 + (4 * id) in
  { commit; out = saved.value; oe = saved_oe.value; mask = saved_mask.value; active
  ; status =
      [ 8 + id, st.fault.value; 10 + id, st.fw_fault.value; 16 + id, flags.value
      ; base, rx.level; base + 1, tx.level; base + 2, trace.level ]
  ; fifo_data = tx.head
  ; trace_data = mux bus.index [ sel_bottom trace.head 8; trace_word.value.:[15, 8]
                               ; trace_word.value.:[23, 16]; trace_word.value.:[31, 24] ]
  }
;;
