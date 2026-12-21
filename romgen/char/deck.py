# SPDX-License-Identifier: Apache-2.0
"""Simulation of one read port in VACASK.

The routed periphery is simulated cell by cell. Of the core, the last columns
(replica group, at least one data group, whole strap segments) are drawn out
with two wordlines. Every other row, column and output bit is a lumped load.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import assemble
from ..layout.columns import SENSE_WN, SENSE_WP
from ..layout.core import STRAP_EVERY
from ..layout.driver import WN, WP
from ..pnr.flow import C_WIRE, wire_lengths
from . import cells, vacask

CORNERS = {  # name: (model section, supply, temperature)
    "slow_1p08V_125C": ("mos_ss", 1.08, 125),
    "typ_1p20V_25C": ("mos_tt", 1.20, 25),
    "fast_1p32V_m40C": ("mos_ff", 1.32, -40),
}

# fF per column or row, extracted with Magic from a 32 x 32 core. Bitlines
# couple mostly to each other.
C_BL_GND, C_BL_BL, C_WL, C_SEL, C_PCB, C_PCS = 0.036, 0.068, 0.20, 0.27, 0.18, 0.19
# ohm. The process specification has no salicided Activ value. 15 per square is
# twice the 7 of salicided poly, to cover 125 C and the narrow line.
R_STRIP = 15 * 0.47 / 0.16
R_STRAP = 25             # contact of a ground strip to its strap
R_WL = 0.103 * 0.47 / 0.20
R_BL = 0.135 * 0.705 / 0.16
C_GATE = {"nand2_1": 3.0, "nand3_1": 3.0, "dlhq_1": 3.0}  # fF, input of a cell left out
MAX_STEP = 0.2e-9
DRAIN = "ad=0.0832p pd=0.90u as=0.0376p ps=0.47u"


@dataclass
class Case:
    """Contents of the two simulated rows and stimulus of one run."""
    row_a: list = None          # one entry per column, default all ones
    row_b: list = None          # default zeros outside the replica group
    filled: bool = True         # drain contacts in all other rows
    reads: str = "ABAB"
    period: float = 20e-9
    high: float | None = None   # clock high time, default half of the period
    slew: float = 0.1e-9        # 0 to 100 %
    load: float = 10e-15
    enable: str | None = None   # A_MEN per clock edge, default all 1
    setup: float = 1e-9         # address and enable change this long before the edge
    hold: float | None = None   # and go back this long after it, default no change
    mismatch: int | None = None  # random seed
    step: float = 5e-12
    extra: object = field(default_factory=list)  # lines, or a function of the latch pins and the supply
    save: list = field(default_factory=list)


def simulated_columns(plan) -> range:
    first = plan.cols - 2 * plan.mux
    return range(first // STRAP_EVERY * STRAP_EVERY, plan.cols)


def _pwl(points) -> str:
    return "PWL(" + " ".join(f"{t:.6g} {v:.6g}" for t, v in points) + ")"


def circuit(plan, tech, name, work: Path, corner: str, case: Case) -> dict:
    """Elements of the simulation, probes, and where to find what in the result."""
    section, vdd, temp = CORNERS[corner]
    if case.mismatch is not None:
        section += "_mismatch"
    p, cols = plan, simulated_columns(plan)
    replica = range(p.bits * p.mux, p.cols)
    sel = p.mux - 1
    rows = {"A": p.data_rows - 1, "B": 0}
    if sel + p.mux * rows["A"] >= p.words:
        rows["A"] -= 1
    data = {"A": case.row_a or [1] * p.cols,
            "B": case.row_b or [int(c in replica) for c in range(p.cols)]}
    mm = " mm_ok=1" if case.mismatch is not None else ""
    out = [f"Vdd VDD 0 {vdd}", "Vss VSS 0 0"]
    a = out.append

    def mos(tag, model, d, g, s, w, more=""):
        bulk = "VDD" if model == tech.pmos else "VSS"
        a(f"X{tag} {d} {g} {s} {bulk} {model} w={w}u l=0.13u {more}{mm}")

    def cap(tag, net, ff, other="VSS"):
        a(f"C{tag} {net} {other} {ff:.4f}f")

    # --- core -------------------------------------------------------------
    rest = p.cols - len(cols)
    groups = [g for g in range(p.bits + 1) if g * p.mux in cols and (g + 1) * p.mux - 1 in cols]
    other_groups = p.bits + 1 - len(groups)
    for tag, row in rows.items():
        mos(f"wn{tag}", tech.nmos, f"wl{tag}0", f"in_n[{row}]", "VSS", WN, "ad=0.2p pd=1.3u as=0.2p ps=1.3u")
        mos(f"wp{tag}", tech.pmos, f"wl{tag}0", f"in_n[{row}]", "VDD", WP, "ad=0.4p pd=2u as=0.4p ps=2u")
        a(f"Rwl{tag} wl{tag}0 wl{tag}1 {max(rest, 1) * R_WL:.3f}")
        if rest:
            for end in "01":
                mos(f"wlr{tag}{end}", tech.nmos, "VSS", f"wl{tag}{end}", "VSS", 0.26, f"m={rest / 2}")
                cap(f"wlr{tag}{end}", f"wl{tag}{end}", rest / 2 * C_WL)
        cap(f"wl{tag}", f"wl{tag}1", len(cols) * C_WL)
        # Ground strip with straps at the segment ends.
        for i, c in enumerate(cols):
            at = f"g{tag}{c}"
            before = f"gs{tag}{c}" if c % STRAP_EVERY == 0 else f"g{tag}{c - 1}"
            a(f"Rg{tag}{c} {before} {at} {R_STRIP:.2f}")
            if c % STRAP_EVERY == 0:
                a(f"Rs{tag}{c} gs{tag}{c} VSS {R_STRAP}")
                if i:
                    a(f"Rh{tag}{c} g{tag}{c - 1} gs{tag}{c} {R_STRIP:.2f}")
            if c == cols[-1]:
                a(f"Rs{tag}e {at} VSS {R_STRIP + R_STRAP:.2f}")
            drain = (f"blt{c}" if tag == "A" else f"bl{c}") if data[tag][c] else f"od{tag}{c}"
            mos(f"b{tag}{c}", tech.nmos, drain, f"wl{tag}1", at, 0.26, DRAIN)
    for c in cols:
        a(f"Rbl{c} blt{c} bl{c} {p.rows * R_BL:.2f}")
        for end in (f"blt{c}", f"bl{c}"):
            cap(f"g_{end}", end, (p.rows + 4) / 2 * C_BL_GND)
            if c + 1 in cols:
                cap(f"c_{end}", end, (p.rows + 4) / 2 * C_BL_BL, end.replace(str(c), str(c + 1)))
        if case.filled or c in replica:
            for end in (f"blt{c}", f"bl{c}"):
                a(f"Xo_{end} {end} VSS VSS VSS {tech.nmos} w=0.26u l=0.13u {DRAIN} m={(p.rows - 2) / 2}")
        for i in range(2):
            mos(f"pc{c}_{i}", tech.pmos, f"bl{c}", "pcb", "VDD", 0.26, "ad=0.0832p pd=0.9u as=0.0376p ps=0.47u")
        mos(f"x{c}", tech.nmos, f"dl{c // p.mux}", f"sel{c % p.mux}", f"bl{c}", 0.26,
            "ad=0.0676p pd=0.78u as=0.0676p ps=0.78u")
    for g in groups:
        cap(f"dl{g}", f"dl{g}", 0.2 * (p.mux * 0.52 + 6) + 0.1 * p.mux)
        mos(f"sn{g}", tech.nmos, f"out{g}", f"dl{g}", "VSS", SENSE_WN, "ad=0.176p pd=1.74u as=0.176p ps=1.74u")
        mos(f"sp{g}", tech.pmos, f"out{g}", f"dl{g}", "VDD", SENSE_WP, "ad=0.336p pd=2.74u as=0.2p ps=1.43u")
        mos(f"sc{g}", tech.pmos, f"dl{g}", "pcs", "VDD", SENSE_WP, "ad=0.336p pd=2.74u as=0.2p ps=1.43u")
        cap(f"out{g}", f"out{g}", 0.7)
    for k in range(p.mux):
        cap(f"sel{k}", f"sel{k}", p.cols * C_SEL)
        if other_groups:
            mos(f"selr{k}", tech.nmos, "VSS", f"sel{k}", "VSS", 0.26, f"m={other_groups}")
    cap("pcb", "pcb", p.cols * C_PCB)
    cap("pcs", "pcs", p.cols * C_PCS)
    if rest:
        mos("pcbr", tech.pmos, "VDD", "pcb", "VDD", 0.26, f"m={2 * rest}")
    if other_groups:
        mos("pcsr", tech.pmos, "VDD", "pcs", "VDD", SENSE_WP, f"m={other_groups}")

    # --- periphery ----------------------------------------------------------
    _, instances = assemble.netlist(name, work)
    core = next(nets for kind, _, nets in instances if kind == f"{name}_core")
    names = {core["PCB"]: "pcb", core["PCS"]: "pcs"}
    joined = core["PCB"] == core["PCS"]
    names |= {core[f"SEL{k}"]: f"sel{k}" for k in range(p.mux)}
    names |= {core[f"OUT{g}"]: f"out{g}" for g in range(p.bits + 1)}
    names |= {core[f"IN{r}"]: f"in_n[{r}]" for r in rows.values()}
    if joined:
        a("Vpc pcs pcb 0")
        names[core["PCB"]] = "pcb"
    tied = {f"{tech.cell_prefix}_{k}" for k in ("fill_1", "fill_2", "fill_4", "fill_8", "decap_4", "decap_8")}
    keep_rows = {f"u_row{r}" for r in rows.values()}
    keep_bits = {g for g in groups if g < p.bits}
    loads, kept = {}, []
    dead = {f"q{b}" for b in range(p.bits) if b not in keep_bits}
    dead |= {f"out[{b}]" for b in range(p.bits) if b not in keep_bits}
    for kind, inst, nets in instances:
        if kind in tied or kind == f"{name}_core":
            continue
        short = kind.removeprefix(tech.cell_prefix + "_")
        lone_row = inst.startswith("u_row") and inst not in keep_rows
        lone_bit = re.fullmatch(r"u_(lat|out)(\d+)", inst)
        if lone_row or lone_bit and int(lone_bit[2]) not in keep_bits:
            for pin, net in nets.items():
                if pin in "ABC" and lone_row or pin == "GATE":
                    loads[net] = loads.get(net, 0) + C_GATE[short]
            continue
        kept.append((kind, inst, {k: names.get(v, v) for k, v in nets.items()}))
    order = vacask.cell_pins(tech)
    lines = assemble.instance_lines(kept, order)
    out += lines
    live = {n for _, _, nets in kept for n in nets.values()}
    for i, (net, length) in enumerate(wire_lengths(work).items()):
        target = names.get(net, net)
        ff = length * C_WIRE + loads.pop(net, 0)
        if target in live and net not in dead and target not in ("VDD", "VSS"):
            cap(f"wire{i}", target, ff)
    for b in sorted(keep_bits):
        a(f"Cload{b} A_DOUT[{b}] VSS {case.load}")

    # --- stimulus -----------------------------------------------------------
    enable = case.enable or "1" * len(case.reads)
    high = case.high or case.period / 2
    t0 = 6e-9
    edges = [t0 + i * case.period for i in range(len(case.reads))]
    clk = [(0, 0)]
    for t in edges:
        half = case.slew / 2
        clk += [(t - half, 0), (t + half, vdd), (t + high - half, vdd), (t + high + half, 0)]
    a(f"Vclk A_CLK 0 {_pwl(clk)}")

    # Defined start: without it the operating point can be the metastable state
    # of the busy flip-flop, which then turns into a read before the first clock.
    out.append(f"Vpor por 0 {_pwl([(0, vdd), (0.5e-9, vdd), (0.6e-9, 0)])}")
    out.append(f"Xpor done_n por VSS VSS {tech.nmos} w=4u l=0.13u")

    def data_input(pin, values):
        points = [(0, vdd * values[0])]
        level = values[0]
        for t, value in zip(edges, values):
            if case.hold is not None:  # valid only around the edge
                level = 1 - value
                points += [(t - case.setup - case.slew / 2 - 0.1e-9, points[-1][1]),
                           (t - case.setup - case.slew / 2 - 0.05e-9, vdd * level)]
            if value != level:
                points += [(t - case.setup - case.slew / 2, vdd * level), (t - case.setup + case.slew / 2, vdd * value)]
            level = value
            if case.hold is not None:
                points += [(t + case.hold - case.slew / 2, vdd * value), (t + case.hold + case.slew / 2, vdd * (1 - value))]
                level = 1 - value
        a(f"V{pin} {pin} 0 {_pwl(_ordered(points))}")

    data_input("A_MEN", [int(e) for e in enable])
    address = [rows[r] * p.mux + sel for r in case.reads]
    for i in range(p.address_bits):
        data_input(f"A_ADDR[{i}]", [x >> i & 1 for x in address])
    stop = edges[-1] + case.period
    probes = ["A_CLK", "wlA1", "wlB1", "le_lat", "pcb", "busy", "done", "wl_en"]
    lat = next(nets for _, inst, nets in kept if inst == f"u_lat{p.bits - 1}")
    probes[3] = lat["GATE"]
    probes += [f"dl{p.bits - 1}", f"out{p.bits - 1}", f"dl{p.bits}", f"out{p.bits}", f"A_DOUT[{p.bits - 1}]"]
    # Address side of the row gates, it has to settle before the enable.
    enables = {nets["X"] for _, inst, nets in kept if inst.startswith("u_pre")} | {"wl_en"}
    buffers = [nets for kind, _, nets in kept if re.search(r"_buf_\d+$", kind)]
    while more := {nets["X"] for nets in buffers if nets["A"] in enables} - enables:
        enables |= more  # the router buffers nets with a high fanout
    # Pairs of enable nets and address nets that meet at the same kind of gate.
    settle = []
    for gates in ([n for _, inst, n in kept if inst in keep_rows],
                  [n for _, inst, n in kept if re.fullmatch(r"u_pre\d+|u_spare", inst)]):
        inputs = {net for nets in gates for pin, net in nets.items() if pin in "ABC"}
        settle.append((sorted(inputs & enables), sorted(inputs - enables)))
    row_nets = sorted({net for pair in settle for nets in pair for net in nets} - {"wl_en"})
    save = [f"bl{c}" for c in (cols[-1], cols[-1] - p.mux)] + row_nets + case.save
    probes += save
    out += case.extra(lat, vdd) if callable(case.extra) else case.extra
    keys = ["clk", "wla", "wlb", "le", "pc", "busy", "done", "wl_en", "dl", "out", "dlr", "outr", "dout", "blr", "bl"]
    return {"elements": out, "section": section, "temp": temp, "stop": stop, "probes": dict(zip(keys + save[2:], probes)), "vdd": vdd, "edges": edges, "period": case.period, "settle": settle, "columns": len([c for c in cols if c not in replica]),
            "lat": lat, "rows": rows}


def _ordered(points):
    """PWL times have to increase."""
    out = []
    for t, v in points:
        out.append((max(t, out[-1][0] + 1e-13) if out else t, v))
    return out


@dataclass
class Wave:
    t: np.ndarray
    v: dict
    info: dict

    def cross(self, key, level, rising=True, after=0.0, before=1.0):
        """First crossing time, None without one. level is relative to VDD."""
        y, x = self.v[key], level * self.info["vdd"]
        up = (y[:-1] < x) & (y[1:] >= x) if rising else (y[:-1] > x) & (y[1:] <= x)
        for i in np.nonzero(up)[0]:
            t = self.t[i] + (x - y[i]) / (y[i + 1] - y[i]) * (self.t[i + 1] - self.t[i])
            if t >= after:
                return t if t < before else None
        return None

    def at(self, key, t):
        return float(np.interp(t, self.t, self.v[key]))


def simulate(plan, tech, name, work, corner, case: Case, tag: str) -> Wave:
    info = circuit(plan, tech, name, work, corner, case)
    probes = info["probes"]
    order = vacask.cell_pins(tech)
    used = {e.split()[-1] for e in info["elements"] if e[0] == "X" and e.split()[-1] in order}
    library = {k: (order[k], v[1]) for k, v in cells.extract(tech, used, Path(work) / "cells").items()}
    data = vacask.run(tech, info["elements"], info["section"], info["temp"],
                      f"tran step={case.step} stop={info['stop']} maxstep={MAX_STEP}",
                      [*dict.fromkeys(probes.values()), "i(Vdd)"], Path(work) / "sim" / tag, seed=case.mismatch,
                      cells=library)
    plain = lambda n: re.sub(r"\[(\d+)\]", r"_\1", n)
    waves = {key: data[plain(net)] for key, net in probes.items()}
    return Wave(data["time"], waves | {"idd": data["i(Vdd)"]}, info)
