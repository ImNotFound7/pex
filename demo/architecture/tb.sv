`timescale 1ns/1ps
module tb #(parameter PREPARED = 0);
    reg clk = 0, reset, run, parity, cfg_we;
    always #10 clk = !clk;
    reg [7:0] pins, cfg_data;
    reg [2:0] cfg_addr;
    reg [15:0] p3;
    reg [15:0] rom [0:15];
    wire [3:0] pc;
    wire [7:0] out, oe;
    wire [31:0] capt, ref_time;
    wire selected, timeout, fault, late, committed;
    localparam [7:0] MASK = 8'h3f, OWNED = 8'hdf;
    localparam [15:0] ZERO = 16'hf5f1, ONE = 16'hfae8; // OE, OUT
    reply #(.PREPARED(PREPARED)) dut(.insn(rom[pc]), .owned(OWNED), .*);

    task tick;
        begin @(posedge clk); #1; end
    endtask

    task start(input integer k, input integer bytes);
        reg [63:0] desc;
        integer i;
        begin
            run = 0;
            reset = 1;
            cfg_we = 0;
            pins = 0;
            p3 = 60;
            tick;
            reset = 0;
            if (PREPARED) begin
                desc = {8'd1, k[15:0], MASK, ONE, ZERO};
                for (i = 0; i < bytes; i = i+1) begin
                    cfg_we = 1;
                    cfg_addr = i;
                    cfg_data = desc[i*8 +: 8];
                    tick;
                end
                cfg_we = 0;
                rom[0] = 16'hb001; // ARM_REPLY 0,rise
                rom[1] = 16'h3001; // park
            end else begin
                rom[0] = 16'h9401; // ARM 0,rise
                rom[1] = 16'h9100; // WAIT
                rom[2] = 16'h7805; // AT +5,sample (mask still zero)
                rom[3] = {8'h58, MASK};
                rom[4] = 16'h6501; // INB 1
                rom[5] = 16'h6800; // STSR R0
                rom[6] = 16'h1000; // CMPI R0,0
                rom[7] = 16'h310c; // JZ 12
                rom[8] = {8'h50, ONE[7:0]};
                rom[9] = {8'h54, ONE[15:8]};
                rom[10] = 16'h7000 + (k-5);
                rom[11] = 16'h300b;
                rom[12] = {8'h50, ZERO[7:0]};
                rom[13] = {8'h54, ZERO[15:8]};
                rom[14] = rom[10];
                rom[15] = 16'h300f;
            end
            run = 1;
        end
    endtask

    integer k, slot, phase, value, cycle, misses, total, failed;
    reg expect_late, sample_commit, reply_commit;
    reg [15:0] expected;
    initial begin
        total = 0;
        failed = 0;
        for (k = 32; k >= (PREPARED ? 0 : 5); k = k-1) begin
            misses = 0;
            for (slot = 0; slot < 2; slot = slot+1)
            for (phase = 0; phase < 8; phase = phase+1)
            for (value = 0; value < 2; value = value+1) begin
                parity = slot;
                start(k, 8);
                pins[1] = value;
                expect_late = k < (PREPARED ? 2 : 20+slot);
                for (cycle = 0; cycle < 50; cycle = cycle+1) begin
                    tick;
                    // First sampled at edge 8, synchronized match at edge 10.
                    if (cycle == 7) begin
                        #(0.25 + 2.5*phase);
                        pins[0] = 1;
                    end
                    if (cycle == 12) pins[0] = 0;
                    // A second edge must not re-fire the descriptor.
                    if (PREPARED && cycle == 18) pins[0] = 1;
                    sample_commit = !PREPARED && cycle == 15;
                    reply_commit = !expect_late && cycle == 10+k;
                    expected = (!expect_late && cycle >= 10+k) ?
                        ((value ? ONE : ZERO) & {2{MASK & OWNED}}) : 0;
                    if (committed !== (sample_commit || reply_commit) ||
                        {oe, out} !== expected || timeout !== 0)
                        $fatal(1, "bad reply B=%d K=%d slot=%d phase=%d bit=%d cycle=%d",
                               PREPARED, k, slot, phase, value, cycle);
                end
                if ({fault,late} !== {2{expect_late}} ||
                    (!expect_late && (capt !== 10 || ref_time !== 10+k ||
                                      (PREPARED && selected !== value[0]))))
                    $fatal(1, "bad status K=%d slot=%d", k, slot);
                misses = misses + late;
            end
            $display("B=%0d K=%0d missed=%0d/32", PREPARED, k, misses);
            total = total + 32;
            failed = failed + misses;
        end
        $display("B=%0d trials=%0d missed=%0d", PREPARED, total, failed);

        parity = 0;
        start(20, 7);
        rom[0] = 16'hb001;
        tick;
        if (fault !== 1) $fatal(1, "partial descriptor or illegal opcode accepted");
        if (PREPARED) begin
            start(20, 8);
            rom[0] = 16'h7008;
            rom[1] = 16'hb001;
            repeat (3) tick;
            if (fault !== 1 || dut.pending !== 0) $fatal(1, "collision");
        end
        for (slot = 0; slot < 2; slot = slot+1)
        for (k = 9; k <= 11; k = k+1) begin
            parity = slot;
            start(2, 8);
            if (!PREPARED) begin
                rom[1] = 16'h9203; // WAIT P3
                rom[2] = 16'h3002;
            end
            p3 = k;
            repeat (8) tick;
            pins = 3;
            for (cycle = 8; cycle <= 14; cycle = cycle+1) begin
                tick;
                if (committed !== (PREPARED && k >= 10 && cycle == 12) ||
                    (k == 9 && {oe, out} !== 0))
                    $fatal(1, "expiry=%d cycle=%d", k, cycle);
            end
            if (fault !== 0 || timeout !== (k == 9) || dut.reserved !== 0 ||
                ref_time !== (k == 9 ? 9 : PREPARED ? 12 : 10))
                $fatal(1, "reservation, timeout or REF");
        end
        if (PREPARED) begin
            run = 0;
            tick;
            run = 1;
            repeat (2) tick;
            if (fault !== 1 || {oe,out} !== 0) $fatal(1, "descriptor survived stop");
        end
        for (slot = 0; slot < 2; slot = slot+1) begin
            parity = slot;
            start(PREPARED ? 2 : 23, 8);
            if (PREPARED) begin
                rom[1] = 16'h3002; // skip the slot at/before the first commit
                rom[2] = 16'hb001;
                rom[3] = 16'h3003;
            end else begin
                rom[3] = 16'h6501; // try INB before or at sample commit
                rom[4] = {8'h58, MASK};
            end
            repeat (8) tick;
            pins = 3;
            tick;
            pins[0] = 0;
            repeat (4) tick;
            if (PREPARED) begin
                if (committed !== 1 || selected !== 1) $fatal(1, "first match");
                pins = 1;
                repeat (5) tick; // capture 15, commit 17
                if (fault !== 0 || committed !== 1 || capt !== 15 || selected !== 0 ||
                    {oe, out} !== (ZERO & {2{MASK & OWNED}})) $fatal(1, "re-arm");
            end else begin
                repeat (3) tick;
                if (pc !== 3) $fatal(1, "stale sample consumed");
                repeat (18) tick;
                if (committed !== 1 || {oe, out} !== (ONE & {2{MASK & OWNED}}))
                    $fatal(1, "interlock retry");
            end
        end
        $display("PASS");
        $finish;
    end
endmodule
