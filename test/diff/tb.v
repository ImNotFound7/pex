// Replays a run-length encoded pin stimulus and logs the output pins whenever they change.
// Stimulus line: <cycles> <rst_n> <ui_in> <uio_in>. Entry i is applied in the middle of cycle i.
`default_nettype none
`timescale 1ns / 1ps
module tb;
  reg clk = 1, rst_n = 0;
  reg [7:0] ui_in = 1, uio_in = 0;
  wire [7:0] uo_out, uio_out, uio_oe;
  reg [23:0] last;
  reg [1023:0] name;
  integer in, out, n, i, cycle = 0;
  reg r; reg [7:0] ui, uio;

  tt_um_imnotfound7_pex dut (
      .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
      .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));

  always #10 clk = ~clk;

  initial begin
    if (!$value$plusargs("stim=%s", name)) $fatal(1, "+stim missing");
    in = $fopen(name, "r");
    if (!$value$plusargs("log=%s", name)) $fatal(1, "+log missing");
    out = $fopen(name, "w");
    while ($fscanf(in, "%d %b %h %h\n", n, r, ui, uio) == 4)
      for (i = 0; i < n; i = i + 1) begin
        @(negedge clk);
        if (cycle == 0 || {uo_out, uio_out, uio_oe} !== last) begin
          last = {uo_out, uio_out, uio_oe};
          $fwrite(out, "%0d %h %h %h\n", cycle, uo_out, uio_out, uio_oe);
        end
        rst_n = r; ui_in = ui; uio_in = uio;
        cycle = cycle + 1;
      end
    $fwrite(out, "end %0d\n", cycle);
    $finish;
  end
endmodule
