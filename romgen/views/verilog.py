# SPDX-License-Identifier: Apache-2.0
"""Verilog simulation model and black box."""

PORTS = """`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input A_CLK,
    input A_MEN,
    input [{high}:0] A_ADDR,
    output {kind}[{top}:0] A_DOUT"""


def model(name, plan, words, digest, typ) -> str:
    """typ is the characterization at the typical corner, or None for a model without delays."""
    p = plan
    digits = (p.bits + 3) // 4
    ports = PORTS.format(high=p.address_bits - 1, top=p.bits - 1, kind="")
    body = "\n".join(f"        mem[{a}] = {p.bits}'h{w:0{digits}x};" for a, w in enumerate(words))
    specify = ""
    if typ:
        from ..char.characterize import LOAD, LOADS, SLEW, SLEWS
        s, l = SLEWS.index(SLEW), LOADS.index(LOAD)
        worst = lambda pin, kind: max(typ.constraint[(pin, kind, e)][s][s] for e in ("rise", "fall"))
        check = lambda pin, bit: (f"        $setuphold (posedge A_CLK, {bit}, {max(0, worst(pin, 'setup')):.3f}, "
                                  f"{max(0, worst(pin, 'hold')):.3f});")
        # Icarus Verilog takes no bit select in a timing check.
        checks = "\n".join([check("A_MEN", "A_MEN"), "`ifndef __ICARUS__"]
                           + [check("A_ADDR", f"A_ADDR[{i}]") for i in range(p.address_bits)] + ["`endif"])
        specify = f"""
`ifndef FUNCTIONAL
    specify
        (posedge A_CLK *> (A_DOUT : 1'bx)) = ({typ.delay['rise'][s][l]:.3f}, {typ.delay['fall'][s][l]:.3f});
{checks}
        $period (posedge A_CLK, {typ.min_period:.3f});
        $width (posedge A_CLK, {typ.min_high:.3f});
        $width (negedge A_CLK, {typ.min_low:.3f});
    endspecify
`endif
"""
    return f"""// SPDX-License-Identifier: Apache-2.0
// romgen, content sha256 {digest}
// {p.words} words of {p.bits} bits. Unused addresses read 0.
// Define FUNCTIONAL to leave out the delays and timing checks.
`timescale 1ns/1ps
`celldefine
module {name} (
{ports}
);
    reg [{p.bits - 1}:0] mem [0:{p.words - 1}];
    reg [{p.bits - 1}:0] data;

    assign A_DOUT = data;

    always @(posedge A_CLK)
        if (A_MEN === 1'b1) begin
            if (^A_ADDR === 1'bx)
                data <= {{{p.bits}{{1'bx}}}};
            else if (A_ADDR <= {p.address_bits}'d{p.words - 1})
                data <= mem[A_ADDR];
            else
                data <= {{{p.bits}{{1'b0}}}};
        end else if (A_MEN !== 1'b0)
            data <= {{{p.bits}{{1'bx}}}};
{specify}
    initial begin
{body}
    end
endmodule
`endcelldefine
"""


def blackbox(name, plan, digest) -> str:
    ports = PORTS.format(high=plan.address_bits - 1, top=plan.bits - 1, kind="")
    return f"""// SPDX-License-Identifier: Apache-2.0
// romgen, content sha256 {digest}
(* blackbox *)
module {name} (
{ports}
);
endmodule
"""
