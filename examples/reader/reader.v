// SPDX-License-Identifier: Apache-2.0
// Registers in front of and behind a generated ROM. A request returns its word
// with valid_o three clock edges later.
`default_nettype none
module reader (
`ifdef USE_POWER_PINS
    inout wire VDD,
    inout wire VSS,
`endif
    input wire clk_i,
    input wire rst_ni,
    input wire request_i,
    input wire [7:0] address_i,
    output reg valid_o,
    output reg [7:0] data_o
);
    reg request, reading;
    reg [7:0] address;
    wire [7:0] word;

    example_rom i_rom (
`ifdef USE_POWER_PINS
        .VDD(VDD),
        .VSS(VSS),
`endif
        .A_CLK(clk_i),
        .A_MEN(request),
        .A_ADDR(address),
        .A_DOUT(word)
    );

    always @(posedge clk_i or negedge rst_ni)
        if (!rst_ni) begin
            request <= 1'b0;
            reading <= 1'b0;
            valid_o <= 1'b0;
        end else begin
            request <= request_i;
            reading <= request;
            valid_o <= reading;
        end

    always @(posedge clk_i) begin
        address <= address_i;
        data_o <= word;
    end
endmodule
`default_nettype wire
