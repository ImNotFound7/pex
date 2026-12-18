(** PEX top level, wired to the Tiny Tapeout user-project pins. *)

open! Base
open Hardcaml

module I : sig
  type 'a t =
    { ui_in : 'a
    ; uio_in : 'a
    ; ena : 'a
    ; clk : 'a
    ; rst_n : 'a
    }
  [@@deriving hardcaml]
end

module O : sig
  type 'a t =
    { uo_out : 'a
    ; uio_out : 'a
    ; uio_oe : 'a
    }
  [@@deriving hardcaml]
end

(** Two alternating contexts with SPI loading, scheduled I/O and event capture.
    Low [ena] or [rst_n] releases bidirectional pins and clears state on the clock. *)
val create : Scope.t -> Signal.t I.t -> Signal.t O.t
