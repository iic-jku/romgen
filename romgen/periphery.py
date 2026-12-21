# SPDX-License-Identifier: Apache-2.0
"""Verilog of the macro: decoder, self-timed control, output latches, core.

Timing-relevant cells are instanced by name (`u_*`). The rest is behavioral
and mapped by Yosys.

    gclk rises -> busy -> precharge off -> (start delay) -> wordline on
    replica OUT rises -> (margin delay) -> done -> output latch opens
    done -> (pulse delay) -> busy reset -> latch closes, wordline off
    -> (start delay) -> precharge on -> done falls
"""

# Start delays in ascending order. flow.py takes the first one that leaves the
# address enough time.
START_CELLS = (("dlygate4sd1_1",), ("dlygate4sd2_1",), ("dlygate4sd3_1",), ("dlygate4sd3_1", "dlygate4sd1_1"),
               ("dlygate4sd3_1", "dlygate4sd2_1"), ("dlygate4sd3_1",) * 2, ("dlygate4sd3_1",) * 3)
LATCHES = 16
MARGIN_CELLS = ("dlygate4sd2_1",)
PULSE_CELLS = ("dlygate4sd1_1",)


def groups(row_bits: int) -> list[tuple[int, int]]:
    """Split the row address into predecoder groups as (lowest bit, bits)."""
    count = 1 if row_bits <= 3 else 2 if row_bits <= 6 else 3
    out, low = [], 0
    for i in range(count):
        size = -(-(row_bits - low) // (count - i))
        out.append((low, size))
        low += size
    return out


def verilog(plan, tech, name, core="rom_core", start=START_CELLS[0], margin=MARGIN_CELLS, pulse=PULSE_CELLS) -> str:
    p, pre = plan, tech.cell_prefix
    out = []
    a = out.append
    a(f"module {name} (input A_CLK, input A_MEN, input [{p.address_bits - 1}:0] A_ADDR, "
      f"output [{p.bits - 1}:0] A_DOUT);")
    a(f"  wire [{p.address_bits - 1}:0] addr;")
    a(f"  wire [{p.rows - 1}:0] in_n;")
    a(f"  wire [{p.mux - 1}:0] sel;")
    a(f"  wire [{p.bits}:0] out;")
    a("  wire clk_n, en, gclk, busy, busy_d, pc, wl_en, done, done_n, lat_pre;")
    a(f"  wire [{(p.bits - 1) // LATCHES}:0] lat_en;")

    def cell(kind, inst, **pins):
        a(f"  (* keep *) {pre}_{kind} {inst} (" + ", ".join(f".{k}({v})" for k, v in pins.items()) + ");")

    def chain(cells, tag, source, target):
        nets = [source] + [f"{tag}_{i}" for i in range(1, len(cells))] + [target]
        for i in range(1, len(cells)):
            a(f"  wire {tag}_{i};")
        for i, kind in enumerate(cells):
            cell(kind, f"u_{tag}{i}", A=nets[i], X=nets[i + 1])

    cell("inv_1", "u_clkn", A="A_CLK", Y="clk_n")
    cell("dlhq_1", "u_en", D="A_MEN", GATE="clk_n", Q="en")
    cell("and2_2", "u_gclk", A="A_CLK", B="en", X="gclk")
    for i in range(p.address_bits):
        cell("dfrbpq_1", f"u_addr{i}", D=f"A_ADDR[{i}]", CLK="gclk", RESET_B="1'b1", Q=f"addr[{i}]")
    cell("dfrbpq_2", "u_busy", D="1'b1", CLK="gclk", RESET_B="done_n", Q="busy")
    chain(start, "start", "busy", "busy_d")
    cell("or2_2", "u_pc", A="busy", B="busy_d", X="pc")
    cell("and2_2", "u_wlen", A="busy", B="busy_d", X="wl_en")
    chain(margin, "margin", f"out[{p.bits}]", "done")
    a("  wire done_d;")
    chain(pulse, "pulse", "done", "done_d")
    cell("inv_2", "u_donen", A="done_d", Y="done_n")
    # The enable pulse is short, one gate drives at most LATCHES of them.
    enables = -(-p.bits // LATCHES)
    cell("and2_2", "u_le", A="done", B="busy", X="lat_en[0]" if enables == 1 else "lat_pre")
    if enables > 1:
        for g in range(enables):
            cell("buf_4", f"u_le{g}", A="lat_pre", X=f"lat_en[{g}]")

    # Column select
    sel_bits = p.select_bits
    a(f"  assign sel = {{{p.mux - 1}'b0, 1'b1}} << addr[{sel_bits - 1}:0];")
    # Row predecoder. The last group carries the wordline enable.
    gs = groups(p.row_bits)
    for g, (low, size) in enumerate(gs):
        lo = sel_bits + low
        last = g == len(gs) - 1
        a(f"  wire [{(1 << size) - 1}:0] pre{g};")
        one = f"{{{(1 << size) - 1}'b0, 1'b1}} << addr[{lo + size - 1}:{lo}]"
        if last and len(gs) > 1:
            a(f"  wire [{(1 << size) - 1}:0] dec{g} = {one};")
            for i in range(1 << size):
                cell("and2_1", f"u_pre{i}", A=f"dec{g}[{i}]", B="wl_en", X=f"pre{g}[{i}]")
        else:
            a(f"  assign pre{g} = {one};")
    for r in range(p.data_rows):
        terms = [f"pre{g}[{r >> low & (1 << size) - 1}]" for g, (low, size) in enumerate(gs)]
        if len(gs) == 1:
            terms.append("wl_en")
        cell(f"nand{len(terms)}_1", f"u_row{r}", **dict(zip("ABC", terms)), Y=f"in_n[{r}]")
    if p.spare_row is not None:
        # Addresses without a data row, so that the replica ends every read.
        row = f"addr[{p.address_bits - 1}:{sel_bits}]"
        a(f"  wire spare = {row} >= {p.row_bits}'d{p.data_rows};")
        cell("nand2_1", "u_spare", A="spare", B="wl_en", Y=f"in_n[{p.spare_row}]")
    for r in range(p.data_rows + (p.spare_row is not None), p.rows):
        a(f"  assign in_n[{r}] = 1'b1;")
    for b in range(p.bits):
        a(f"  wire q{b};")
        cell("dlhq_1", f"u_lat{b}", D=f"out[{b}]", GATE=f"lat_en[{b // LATCHES}]", Q=f"q{b}")
        cell("buf_2", f"u_out{b}", A=f"q{b}", X=f"A_DOUT[{b}]")
    pins = [f".IN{r}(in_n[{r}])" for r in range(p.rows)]
    pins += [f".SEL{k}(sel[{k}])" for k in range(p.mux)] + [".PCB(pc)", ".PCS(pc)"]
    pins += [f".OUT{g}(out[{g}])" for g in range(p.bits + 1)]
    a(f"  (* keep *) {core} u_core (" + ", ".join(pins) + ");")
    a("endmodule")
    ports = [f"input IN{r}" for r in range(p.rows)] + [f"input SEL{k}" for k in range(p.mux)]
    ports += ["input PCB", "input PCS"] + [f"output OUT{g}" for g in range(p.bits + 1)]
    a(f"(* blackbox *) module {core} ({', '.join(ports)});\nendmodule")
    return "\n".join(out) + "\n"
