open! Base
open Hardcaml
open Signal

module I = struct
  type 'a t =
    { ui_in : 'a [@bits 8]
    ; uio_in : 'a [@bits 8]
    ; ena : 'a
    ; clk : 'a
    ; rst_n : 'a
    }
  [@@deriving hardcaml]
end

module O = struct
  type 'a t =
    { uo_out : 'a [@bits 8]
    ; uio_out : 'a [@bits 8]
    ; uio_oe : 'a [@bits 8]
    }
  [@@deriving hardcaml]
end

open Always

let any xs = List.fold xs ~init:gnd ~f:( |: )

let create scope (i : _ I.t) =
  let enabled = i.ena &: i.rst_n in
  let spec = Reg_spec.create ~clock:i.clk ~clear:~:enabled () in
  let sync x = reg spec (reg spec x) in
  let ui = sync i.ui_in in
  let pins = bits_lsb (ui.:[7, 3] @: sync i.uio_in) in
  let rdata = wire 8 and reject = wire 1 in
  let bus =
    Host_spi.create spec ~cs_n:ui.:(0) ~sck:ui.:(1) ~mosi:ui.:(2) ~rdata ~reject
  in
  let states = Array.init 2 ~f:(fun _ -> Lane.state spec) in
  let runs = states.(1).run.value @: states.(0).run.value in
  let busy = runs <>:. 0 in
  let at n = bus.addr ==:. n in
  let write c = bus.finish &: bus.is c in
  let read_map fields =
    List.map fields ~f:(fun (addr, x) -> mux2 (at addr) (uresize x 8) (zero 8))
    |> reduce ~f:( |: )
  in
  let config =
    List.concat
      [ [ 0, 8; 1, 8; 4, 2; 8, 8; 9, 8 ]
      ; List.init 15 ~f:(fun p -> 16 + p, 7)
      ; List.init 16 ~f:(fun p -> 48 + p, 4)
      ; List.init 16 ~f:(fun p -> 64 + p, 8)
      ]
    |> List.map ~f:(fun (addr, width) ->
      let we = write Write_cfg &: ~:busy &: at addr in
      addr, reg spec ~enable:we (sel_bottom bus.data width))
  in
  let cfg = List.Assoc.find_exn config ~equal:Int.equal in
  let mapped = any (List.map config ~f:(fun (addr, _) -> at addr)) in
  let trace_mode = cfg 4 in
  (* Configuration changes only while halted and at least a whole Ctrl frame
     before a start, so validity is registered to keep it off the execute path. *)
  let invalid =
    reg spec
      ((trace_mode ==:. 3)
       |: any (List.init 15 ~f:(fun p ->
         let field = cfg (16 + p) in
         (field.:[1, 0] ==:. 3) |: (if p >= 8 then field.:(5) else gnd))))
  in
  let ctrl = write Ctrl in
  let control c = bus.data ==:. Pex_host_proto.ctrl_byte c in
  let selected id = ctrl &: bus.addr.:(id) in
  let bad_ctrl =
    (bus.addr >:. 3)
    |: ~:(control Start |: control Halt |: control Clear_faults |: msb bus.data)
    |: (msb bus.data &: busy)
    |: any (List.init 2 ~f:(fun id ->
      let st = states.(id) in
      bus.addr.:(id) &: (control Start |: msb bus.data)
      &: ((st.fault.value <>:. 0) |: msb st.fw_fault.value)))
  in
  let bad_cfg id =
    reg spec
      (msb (cfg (8 + id))
       |: any (List.init 8 ~f:(fun j -> cfg (48 + (8 * id) + j) >:. 12)))
  in
  let bad_start =
    ctrl &: ~:bad_ctrl &: (control Start |: msb bus.data)
    &: (invalid |: any (List.init 2 ~f:(fun id -> selected id &: bad_cfg id)))
  in
  let command id = selected id &: ~:bad_ctrl &: ~:bad_start in
  let clear id = command id &: control Clear_faults in
  let host_error = Variable.reg spec ~width:1 in
  let bad_mem = busy |: (bus.addr >=:. Pex_host_proto.imem_depth) in
  (* The last falling SCK edge speculatively prepares another byte before CS rises. *)
  let invalid_read = reg spec ~enable:bus.prepare bad_mem in
  reject <== ((write Write_mem &: bad_mem)
              |: (write Read_mem &: invalid_read)
              |: (write Write_cfg &: (busy |: ~:mapped))
              |: (ctrl &: bad_ctrl));
  compile
    [ when_ (clear 0 |: clear 1) [ host_error <--. 0 ]
    ; when_ bus.error [ host_error <--. 1 ]
    ];
  (* The first fetch of a fresh run is C0, NOW=0. A join keeps slot parity. *)
  let now = Variable.reg spec ~width:32 in
  let fresh = ~:busy &: control Start &: (command 0 |: command 1) in
  compile [ when_ busy [ now <-- now.value +:. 1 ]; when_ fresh [ now <--. 0 ] ];
  let slot = lsb now.value in
  let fetch = mux2 slot states.(1).pc.value states.(0).pc.value in
  let address = mux2 busy fetch (sel_bottom bus.addr 8) in
  let we = write Write_mem &: lsb bus.index &: ~:bad_mem in
  let kind = `Ff_128x16 in
  assert (Imem.words kind = Pex_host_proto.imem_depth);
  let word = Imem.create ~kind scope ~clock:i.clk ~addr:address ~wdata:bus.word ~we in
  (* Track loaded words independently of RAM power-up values. *)
  let loaded = List.init (Imem.words kind) ~f:(fun n ->
    reg spec ~enable:(we &: at n) vdd)
  in
  let fetched = reg spec (mux (sel_bottom address 7) loaded) in
  let legal = fetched &: Decode.legal word in
  let lanes =
    Array.mapi states ~f:(fun id st ->
      let execute = reg spec (st.run.value &: (slot ==:. id)) in
      let inputs =
        List.init 8 ~f:(fun j -> mux (cfg (48 + (8 * id) + j)) pins)
        |> concat_lsb
      in
      let params = List.init 4 ~f:(fun j ->
        let addr = 64 + (8 * id) + (2 * j) in
        cfg (addr + 1) @: cfg addr)
      in
      Lane.create spec bus st ~id ~execute ~word ~legal ~inputs ~params ~trace_mode
        ~now:(mux2 fresh (zero 32) now.value) ~entry:(cfg (8 + id))
        ~start:(command id &: control Start &: ~:(st.run.value))
        ~step:(command id &: msb bus.data)
        ~abort:(command id &: control Halt) ~clear:(clear id)
        ~entry_write:(write Write_cfg &: ~:busy &: at (8 + id))
        ~bad_config:(selected id &: bad_start &: ~:(st.run.value)))
  in
  let status = [ 0, runs; 1, host_error.value ] @ lanes.(0).status @ lanes.(1).status in
  let sample f = mux2 (bus.is (Fifo_pop 1) |: bus.is (Trace_pop 1)) (f lanes.(1)) (f lanes.(0)) in
  let mem_byte = mux2 (lsb bus.index) (sel_top word 8) (sel_bottom word 8) in
  rdata <== mux2 (bus.is Read_mem) (mux2 bad_mem (zero 8) mem_byte)
    (mux2 (bus.is Read_cfg) (read_map config)
       (mux2 (bus.is Read_status) (read_map status)
          (mux2 (bus.is (Trace_pop 0) |: bus.is (Trace_pop 1))
             (sample (fun x -> x.trace_data)) (sample (fun x -> x.fifo_data)))));
  let pin p =
    let m = cfg (16 + p) in
    let owner = m.:[1, 0] and bit = m.:[4, 2] and od = m.:(5) in
    let select f = mux2 (owner ==:. 2) (f lanes.(1)) (f lanes.(0)) in
    let logical f = mux bit (bits_lsb (select f)) in
    let active = (owner <>:. 0) &: select (fun x -> x.active) in
    let update = select (fun x -> x.commit) &: logical (fun x -> x.mask) in
    let data = logical (fun x -> x.out) in
    let idle = if p < 8 then gnd else m.:(6) in
    let output = reg spec ~enable:(~:active |: update)
        (mux2 active (data &: ~:od) idle) in
    let oe = reg spec ~enable:(~:active |: update)
        (active &: mux2 od ~:data (logical (fun x -> x.oe))) in
    output, enabled &: oe
  in
  let outs, oes = List.unzip (List.init 15 ~f:pin) in
  { O.uo_out = concat_lsb (bus.miso :: List.drop outs 8)
  ; uio_out = concat_lsb (List.take outs 8)
  ; uio_oe = concat_lsb (List.take oes 8)
  }
;;
