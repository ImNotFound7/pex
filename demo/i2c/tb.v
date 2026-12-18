`timescale 1ns / 10ps
module tb;
    reg clk = 0, reset = 1;
    always #10 clk = ~clk;
    reg [2:0] addr;
    reg [7:0] data;
    reg strobe = 0, we = 0;
    wire [7:0] status;
    wire ack, irq;

    tri1 scl, sda;
    wire scl_out, sda_out, scl_oe_n, sda_oe_n;
    assign scl = scl_oe_n ? 1'bz : scl_out;
    assign sda = sda_oe_n ? 1'bz : sda_out;
`ifdef PEX
    reg [7:0] ui_in;
    reg ena, rst_n;
    wire [7:0] uo_out, uio_out, uio_oe;
    wire [7:0] uio_in = {6'b0, sda, scl};
    tt_um_imnotfound7_pex user_project (.*);
    wire hold_scl = uio_oe[0], hold_sda = uio_oe[1];
    assign scl = hold_scl ? uio_out[0] : 1'bz;
    assign sda = hold_sda ? uio_out[1] : 1'bz;
    always @(negedge clk)
        if (rst_n && ((uio_oe & uio_out) !== 0 || uio_oe[7:2] !== 0))
            $fatal(1, "Invalid PEX open-drain drive");
`else
    reg hold_scl = 0, hold_sda = 0;
    assign scl = hold_scl ? 1'b0 : 1'bz;
    assign sda = hold_sda ? 1'b0 : 1'bz;
`endif

    i2c_master_top ctrl (
        .wb_clk_i(clk), .wb_rst_i(reset), .arst_i(!reset),
        .wb_stb_i(strobe), .wb_cyc_i(strobe), .wb_we_i(we),
        .wb_adr_i(addr), .wb_dat_i(data), .wb_dat_o(status),
        .wb_ack_o(ack), .wb_inta_o(irq),
        .scl_pad_i(scl), .scl_pad_o(scl_out), .scl_padoen_o(scl_oe_n),
        .sda_pad_i(sda), .sda_pad_o(sda_out), .sda_padoen_o(sda_oe_n)
    );
    wire [5:0] pins = {scl, sda, !scl_oe_n, !sda_oe_n, hold_scl, hold_sda};
    wire [15:0] divider = ctrl.byte_controller.bit_controller.cnt;
endmodule
