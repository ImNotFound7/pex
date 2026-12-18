(* Prints the Verilog for the TT user project to stdout. [dune build @gen]
   diffs it against the committed [src/project.v]; add [--auto-promote] to
   refresh that file. *)

open! Base
open Hardcaml
module Circuit = Circuit.With_interface (Pex_top.I) (Pex_top.O)

(* The circuit emitted as the top module. Change only this to emit a
   different circuit. *)
let top = Pex_top.create

let () =
  let scope = Scope.create ~flatten_design:true () in
  let buffer = Buffer.create 4096 in
  Rtl.output ~output_mode:(To_buffer buffer) Verilog
    (Circuit.create_exn ~name:"tt_um_imnotfound7_pex" (top scope));
  (* Hardcaml v0.17 emits nonblocking assignments for combinational mux cases. *)
  let mux = ref false in
  String.split_lines (Buffer.contents buffer)
  |> List.iter ~f:(fun line ->
    (match String.strip line with
     | "always @* begin" -> mux := true
     | "endcase" -> mux := false
     | _ -> ());
    Stdio.print_endline
      (if !mux then String.substr_replace_first line ~pattern:" <= " ~with_:" = " else line))
;;
