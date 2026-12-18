open! Base
open Hardcaml
open Signal
open Always

(* All strobes are in the core clock domain. The first falling edge after
   turnaround snapshots the read byte, including its FIFO availability. *)
type t =
  { is : Pex_host_proto.cmd -> Signal.t
  ; addr : Signal.t
  ; index : Signal.t
  ; data : Signal.t
  ; word : Signal.t
  ; finish : Signal.t
  ; prepare : Signal.t
  ; miso : Signal.t
  ; error : Signal.t
  }

let create spec ~cs_n ~sck ~mosi ~rdata ~reject =
  let r width = Variable.reg ~width spec in
  let stage = r 3 and count = r 3 and cmd = r 8 and addr = r 16 in
  let index = r 2 and rx = r 8 and tx = r 8 and low = r 8 in
  let prev = reg spec sck in
  let rise = sck &: ~:prev and fall = ~:sck &: prev in
  let data = lsbs rx.value @: mosi in
  let is c = cmd.value ==:. Pex_host_proto.cmd_byte c in
  let mem = is Read_mem |: is Write_mem in
  let reading =
    is Read_mem |: is Read_cfg |: is Read_status
    |: is (Fifo_pop 0) |: is (Fifo_pop 1)
    |: is (Trace_pop 0) |: is (Trace_pop 1)
  in
  let valid = reading |: is Write_mem |: is Write_cfg |: is Ctrl
              |: is (Fifo_push 0) |: is (Fifo_push 1) in
  let payload = ~:cs_n &: (stage.value ==:. 4) in
  let finish = payload &: rise &: (count.value ==:. 7) in
  let prepare = payload &: fall &: (count.value ==:. 0) &: reading in
  let bad_cmd = ~:cs_n &: (stage.value ==:. 1) &: ~:valid in
  compile
    [ if_ cs_n
        [ stage <--. 0; count <--. 0; index <--. 0; tx <--. 0 ]
        [ when_ rise
            [ rx <-- data
            ; count <-- count.value +:. 1
            ; when_ (count.value ==:. 7)
                [ switch stage.value
                    [ of_int ~width:3 0, [ cmd <-- data; stage <--. 1 ]
                    ; of_int ~width:3 1, [ addr <-- data @: zero 8; stage <--. 2 ]
                    ; of_int ~width:3 2,
                      [ addr <-- sel_top addr.value 8 @: data
                      ; stage <-- mux2 reading (of_int ~width:3 3) (of_int ~width:3 4)
                      ]
                    ; of_int ~width:3 3, [ stage <--. 4 ]
                    ; of_int ~width:3 4,
                      [ low <-- data
                      ; index <-- index.value +:. 1
                      ; when_ ((mem &: lsb index.value) |: is Read_cfg |: is Write_cfg
                               |: is Read_status)
                          [ addr <-- addr.value +:. 1 ]
                      ; when_ (is Ctrl) [ stage <--. 5 ]
                      ]
                    ]
                ]
            ]
        ; when_ (payload &: fall)
            [ tx <-- mux2 prepare rdata (sll tx.value 1) ]
        ; when_ (reject |: bad_cmd) [ stage <--. 5; tx <--. 0 ]
        ]
    ];
  { is; addr = addr.value; index = index.value; data; word = data @: low.value
  ; finish; prepare; miso = ~:cs_n &: msb tx.value; error = bad_cmd |: reject
  }
;;
