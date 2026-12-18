// Single-context timing experiment. The harness supplies a word at PC.
// PREPARED adds a path to the scheduled hardware, preserving the latter.
module reply #(parameter PREPARED = 0) (
    input wire clk, reset, run, parity,
    input wire [15:0] insn,
    input wire [7:0] pins, owned,
    input wire cfg_we, input wire [2:0] cfg_addr, input wire [7:0] cfg_data,
    input wire [15:0] p3,
    output reg [3:0] pc,
    output reg [7:0] out, oe,
    output reg [31:0] capt, ref_time,
    output reg selected, timeout, fault, late, committed
);
    reg [31:0] now;
    reg [7:0] meta, sync;
    reg prev, armed, captured;
    wire rise = sync[0] && !prev;
    wire issue = now[0] == parity;

    reg [7:0] sample, sr, r0, stage_out, stage_oe, stage_mask;
    reg z;
    reg pending, sampling;
    reg [31:0] deadline;
    reg [7:0] saved_out, saved_oe, saved_mask;
    wire [7:0] mask = saved_mask & owned;

    // Eight stopped-only writes. The upper five bits of byte 7 are reserved.
    reg [63:0] desc;
    reg [7:0] written;
    reg running, reserved;
    wire [15:0] delay_k = desc[55:40];
    wire choice = sync[desc[58:56]];
    wire [15:0] pair = choice ? desc[31:16] : desc[15:0];
    wire fire = PREPARED && reserved && rise;
    wire at = issue && insn[15:12] == 4'h7 && !pending && !reserved;
    wire [31:0] target = (fire ? now : ref_time) + (fire ? delay_k : {5'd0, insn[10:0]});
    wire [31:0] lead = target - now;
    wire [31:0] limit = ref_time + p3;
    wire [31:0] remaining = limit - now;
    wire [31:0] event_time = captured ? capt : now;
    wire [31:0] margin = limit - event_time;
    wire invalid_arm = !PREPARED || pending || !(&written) || |desc[63:59]
                       || remaining[31] || remaining == 0;

    always @(posedge clk) begin
        running <= run;
        meta <= pins;
        sync <= meta;
        prev <= sync[0];
        committed <= 0;
        if (reset || (!run && running))
            written <= 0;
        else if (!run && cfg_we) begin
            desc[cfg_addr*8 +: 8] <= cfg_data;
            written[cfg_addr] <= 1;
        end

        if (reset || !run) begin
            now <= 0;
            ref_time <= 0;
            pc <= 0;
            armed <= 0;
            captured <= 0;
            reserved <= 0;
            selected <= 0;
            pending <= 0;
            fault <= 0;
            late <= 0;
            timeout <= 0;
            out <= 0;
            oe <= 0;
            stage_mask <= 0;
            sr <= 0;
        end else if (!fault) begin
            now <= now + 1;
            if (armed && rise && !captured) begin
                capt <= now;
                captured <= 1;
            end
            if (pending && deadline == now) begin
                pending <= 0;
                out <= (out & ~mask) | (saved_out & mask);
                oe <= (oe & ~mask) | (saved_oe & mask);
                if (sampling) sample <= sync;
                committed <= 1;
            end

            if (reserved) begin
                // The instruction blocks the lane. A match wins at expiry.
                if (rise || now == limit) begin
                    reserved <= 0;
                    pc <= pc + 1;
                    timeout <= !rise;
                    if (rise) begin
                        capt <= now;
                        selected <= choice;
                    end else ref_time <= limit;
                end
            end else if (issue) begin
                pc <= pc + 1;
                // Only the encodings used by the benchmark are implemented.
                casez (insn)
                    16'h9401: begin armed <= 1; captured <= 0; end // ARM 0,rise
                    16'h9100, 16'h9203: begin // WAIT / WAIT P3
                        if ((captured || (armed && rise)) && (!insn[9] || !margin[31])) begin
                            ref_time <= event_time;
                            captured <= 0;
                            timeout <= 0;
                        end else if (insn[9] && (remaining[31] || remaining == 0)) begin
                            ref_time <= limit;
                            timeout <= 1;
                        end else pc <= pc;
                    end
                    16'h7???: if (pending) pc <= pc;
                    16'h650?: begin // INB j
                        if (pending && sampling) pc <= pc;
                        else sr <= {sr[6:0], sample[insn[2:0]]};
                    end
                    16'h6800: r0 <= sr;
                    16'h1000: z <= r0 == 0;
                    16'h310?: if (z) pc <= insn[3:0];
                    16'h300?: pc <= insn[3:0];
                    16'h50??: stage_out <= insn[7:0];
                    16'h54??: stage_oe <= insn[7:0];
                    16'h58??: stage_mask <= insn[7:0];
                    16'hb001: begin // experiment-only ARM_REPLY 0,rise
                        if (invalid_arm || delay_k < 2) begin
                            fault <= 1;
                            late <= !invalid_arm && delay_k < 2;
                            pending <= 0;
                            committed <= 0;
                            out <= 0;
                            oe <= 0;
                        end else begin
                            armed <= 0;
                            reserved <= 1;
                            pc <= pc;
                        end
                    end
                    default: begin
                        fault <= 1;
                        pending <= 0;
                        committed <= 0;
                        out <= 0;
                        oe <= 0;
                    end
                endcase
            end

            if (at || fire) begin
                if (lead[31] || lead < 2) begin
                    fault <= 1;
                    late <= 1;
                    out <= 0;
                    oe <= 0;
                end else begin
                    ref_time <= target;
                    deadline <= target;
                    pending <= 1;
                    sampling <= !fire && insn[11];
                    saved_out <= fire ? pair[7:0] : stage_out;
                    saved_oe <= fire ? pair[15:8] : stage_oe;
                    saved_mask <= fire ? desc[39:32] : stage_mask;
                end
            end
        end
    end
endmodule
