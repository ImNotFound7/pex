open! Base
open Hardcaml
open Signal
open Always

type t = { level : Signal.t; full : Signal.t; empty : Signal.t; head : Signal.t }

let create spec ~depth ~push ~data ~pop =
  let bits = Int.ceil_log2 depth in
  assert (1 lsl bits = depth);
  let rd = Variable.reg spec ~width:bits and wr = Variable.reg spec ~width:bits in
  let count = Variable.reg spec ~width:(bits + 1) in
  let full = msb count.value and empty = count.value ==:. 0 in
  let put = push &: ~:full and take = pop &: ~:empty in
  let entries =
    List.init depth ~f:(fun i -> reg spec ~enable:(put &: (wr.value ==:. i)) data)
  in
  compile
    [ when_ put [ wr <-- wr.value +:. 1 ]
    ; when_ take [ rd <-- rd.value +:. 1 ]
    ; when_ (put ^: take)
        [ count <-- mux2 put (count.value +:. 1) (count.value -:. 1) ]
    ];
  { full; empty; level = uresize count.value 8
  ; head = mux2 empty (zero (width data)) (mux rd.value entries)
  }
;;
