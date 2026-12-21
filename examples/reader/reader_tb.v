// SPDX-License-Identifier: Apache-2.0
// Reads every address of the finished chip netlist and prints the words.
`timescale 1ns/1ps
module reader_tb;
    reg clk = 0, rst_n = 0, request = 0;
    reg [7:0] address = 0;
    wire valid;
    wire [7:0] data;
    wire vdd = 1'b1, vss = 1'b0;
    integer i, file;

    reader dut (
`ifdef USE_POWER_PINS
        .VDD(vdd), .VSS(vss),
`endif
        .clk_i(clk), .rst_ni(rst_n), .request_i(request), .address_i(address),
        .valid_o(valid), .data_o(data));

    always #10 clk = ~clk;

    initial begin
        file = $fopen("read.hex", "w");
        repeat (3) @(negedge clk);
        rst_n = 1;
        for (i = 0; i < 256; i = i + 1) begin
            request = 1;
            address = i;
            @(negedge clk);
        end
        request = 0;
        repeat (5) @(negedge clk);
        $fclose(file);
        $finish;
    end

    always @(negedge clk)
        if (valid === 1'b1)
            $fdisplay(file, "%h", data);
endmodule
