open! Base
open Hardcaml
open Signal

(* Tested against Pex_isa.decode over the entire word space. *)
let legal w =
  let sub = w.:[11, 8] and edge = w.:[2, 0] in
  let clear mask = (w &: of_int ~width:16 mask) ==:. 0 in
  let imm = clear 0x300 in
  let io =
    mux sub
      [ clear 63; clear 63; clear 63; clear 248; clear 248; clear 248; clear 248
      ; clear 63; clear 63; clear 255; clear 255; gnd ]
  in
  let misc =
    mux sub
      [ clear 0xec; clear 255; clear 252; clear 255
      ; clear 0x88 &: (edge <:. 6) &: ((edge <>:. 0) |: clear 255)
      ; clear 255; clear 255; clear 240; clear 63; clear 63; clear 44; gnd ]
  in
  mux w.:[15, 12]
    [ imm; imm; (sub <=:. 8) &: mux2 (sub >=:. 7) (clear 63) (clear 15)
    ; ~:(w.:(11)); imm; imm &: (w.:[11, 10] <>:. 3); io
    ; vdd; vdd; misc; clear 0xf00; gnd ]
;;

let%test_unit "all encodings agree with the assembler" =
  let input = input "w" 16 in
  let sim = Cyclesim.create (Circuit.create_exn ~name:"decode" [ output "ok" (legal input) ]) in
  let word = Cyclesim.in_port sim "w" and ok = Cyclesim.out_port sim "ok" in
  for i = 0 to 65535 do
    word := Bits.of_int ~width:16 i;
    Cyclesim.cycle sim;
    assert (Bool.equal (Bits.to_bool !ok) (Option.is_some (Pex_isa.decode i)))
  done
;;
