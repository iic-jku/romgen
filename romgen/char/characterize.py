# SPDX-License-Identifier: Apache-2.0
"""Timing and power of one macro at one corner.

One long simulation reads ones and zeros in turn. Copies of the input stage
and of the output stage in the same deck give the slew and load dependence, so
that one run fills the tables. Setup and hold come from OpenSTA on the routed
input stage with the foundry's standard cell data.
"""

import gzip
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..pnr.flow import annotated, lib_path, wire_lengths
from . import deck

SLEWS = (0.02, 0.10, 0.25, 0.50)            # ns, 20 to 80 %
LOADS = (0.002, 0.010, 0.030, 0.080, 0.200)  # pF
SLEW, LOAD = 0.10, 0.010                    # of the full read path
GUARD = 1.10                                # on minimum period and pulse widths


class TimingError(RuntimeError):
    pass


@dataclass
class Result:
    corner: str
    delay: dict         # rise, fall: [slew][load] in ns
    transition: dict    # rise, fall: [load] in ns
    constraint: dict    # (pin, setup or hold, rise or fall): [clock slew][data slew] in ns
    min_period: float
    min_high: float
    min_low: float
    cap: dict           # pin: pF
    energy: float       # pJ per read
    leakage: float      # nW
    checks: dict        # margins of the self-timed read in ns


def _full(slew_ns):
    """0 to 100 % ramp of a 20 to 80 % slew."""
    return slew_ns / 0.6 * 1e-9


def _copies(tech, clock_edges, high, clock_load):
    pre = tech.cell_prefix

    def lines(latch, vdd):
        out = [f"Elat clat 0 {latch['D']} 0 1", f"Elen clen 0 {latch['GATE']} 0 1"]
        for i, load in enumerate(LOADS):
            out += [f"Xcl{i} cq{i} clat clen VDD VSS {pre}_dlhq_1", f"Xco{i} co{i} cq{i} VDD VSS {pre}_buf_2",
                    f"Cco{i} co{i} VSS {load}p"]
        for i, slew in enumerate(SLEWS):
            half, points = _full(slew) / 2, [(0, 0)]
            for t in clock_edges:
                points += [(t - half, 0), (t + half, vdd), (t + high - half, vdd), (t + high + half, 0)]
            out += [f"Vck{i} ck{i} 0 {deck._pwl(points)}", f"Ven{i} cen{i} 0 {vdd}",
                    f"Xcg{i} cgk{i} ck{i} cen{i} VDD VSS {pre}_and2_2", f"Ccg{i} cgk{i} VSS {clock_load}p"]
        return out
    return lines


def constraints(plan, tech, name, work: Path, corner: str) -> dict:
    ports = " ".join(f"{{A_ADDR[{i}]}}" for i in range(plan.address_bits))
    (work / f"sta_{corner}.tcl").write_text(
        f"set top {name}\nset corner {corner}\nset prefix {tech.cell_prefix}\nset lib {lib_path(tech, corner)}\n"
        f"set slews {{{' '.join(map(str, SLEWS))}}}\nset addr_ports {{{ports}}}\n", encoding="utf-8")
    env = dict(os.environ, ROMGEN_CORNER=corner)
    log = work / f"sta_{corner}.log"
    done = subprocess.run(["sta", "-no_splash", "-exit", str(Path(__file__).with_name("sta.tcl"))], cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)
    log.write_text(done.stdout + done.stderr, encoding="utf-8")
    if (done.returncode or re.search(r"^(Error|Warning)", done.stdout + done.stderr, re.M)
            or not annotated(done.stdout)):
        raise TimingError(f"OpenSTA failed, see {log}")
    out = {}
    for line in (work / f"sta_{corner}.txt").read_text(encoding="utf-8").splitlines():
        pin, kind, edge, clk_slew, slew, value = line.split()
        key = (pin, {"max": "setup", "min": "hold"}[kind], edge)
        table = out.setdefault(key, [[0.0] * len(SLEWS) for _ in SLEWS])
        if abs(float(value)) > 100:  # sta.tcl starts at -1e9
            raise TimingError(f"no timing path for {pin} {key[1]}, see {log}")
        table[SLEWS.index(float(clk_slew))][SLEWS.index(float(slew))] = float(value)
    if len(out) != 8:
        raise TimingError(f"constraints missing, see {log}")
    return out


def cell_data(tech, corner) -> dict:
    """Leakage in nW and input capacitance in pF per standard cell."""
    text = gzip.decompress(lib_path(tech, corner).read_bytes()).decode("utf-8")
    unit = re.search(r'leakage_power_unit\s*:\s*"(\d+)([pnu])W"', text)
    scale = float(unit[1]) * {"p": 1e-3, "n": 1.0, "u": 1e3}[unit[2]]
    data = {}
    for block in re.split(r"\n\s*cell\s*\(\s*", text)[1:]:
        cell = block[:block.index(")")].strip().strip('"')
        leak = re.search(r"cell_leakage_power\s*:\s*([\d.eE+-]+)", block)
        caps = {}
        for pin in re.split(r"\n\s*pin\s*\(\s*", block)[1:]:
            c = re.search(r"\bcapacitance\s*:\s*([\d.eE+-]+)", pin)
            if c:
                caps[pin[:pin.index(")")].strip().strip('"')] = float(c[1])
        data[cell] = (float(leak[1]) * scale if leak else 0.0, caps)
    return data


def _bit_leakage(tech, corner, work: Path) -> float:
    """A of one contacted cell on a precharged bitline."""
    section, vdd, temp = deck.CORNERS[corner]
    data = deck.vacask.run(tech, [f"Vd d 0 {vdd}", f"X1 d 0 0 0 {tech.nmos} w=0.26u l=0.13u {deck.DRAIN}"],
                           section, temp, "op", ["i(Vd)"], work / "sim" / f"leak_{corner}")
    return abs(float(data["i(Vd)"][0]))


def characterize(plan, tech, name, work: Path, corner: str, ones: float) -> Result:
    """ones is the mean number of 1 bits in a word row outside the replica group."""
    work = Path(work)
    period, high = 24e-9, 12e-9
    reads = "ABAB"
    edges = [6e-9 + i * period for i in range(len(reads))]
    wires = wire_lengths(work)
    clock_load = (wires.get("gclk", 10) * deck.C_WIRE + 3.0 * (plan.address_bits + 1)) * 1e-3
    case = deck.Case(reads=reads, period=period, slew=_full(SLEW), load=LOAD * 1e-12, step=1e-11,
                     extra=_copies(tech, edges, high, clock_load),
                     save=[f"co{i}" for i in range(len(LOADS))] + [f"cgk{i}" for i in range(len(SLEWS))]
                     + ["done_n", "gclk"])
    w = deck.simulate(plan, tech, name, work, corner, case, f"char_{corner}")
    delay, transition, checks = _measure(w, reads)
    vdd = w.info["vdd"]

    # Next edge: control back, bitlines at 97 % of the supply again.
    ready = []
    for edge, read in zip(edges, reads):
        first = w.cross("done", 0.5, True, edge)
        times = [w.cross("done_n", 0.5, True, first), w.cross(f"wl{read.lower()}", 0.1, False, first)]
        for line in ("bl", "blr", "dl", "dlr"):
            if w.v[line][(w.t > edge) & (w.t < edge + period)].min() < 0.9 * vdd:
                low = w.cross(line, 0.9, False, edge)
                times.append(w.cross(line, 0.97, True, low))
        ready.append(max(times) - edge)
    min_period = GUARD * max(ready) * 1e9
    data = cell_data(tech, corner)
    pulse = _pulse_widths(w, edges)

    energy = {}
    for read in "AB":
        i = len(reads) - 2 + "AB".index(read)
        m = (w.t >= edges[i] - 0.5e-9) & (w.t <= edges[i] + period - 0.5e-9)
        idle = (w.t >= edges[i] - 3e-9) & (w.t <= edges[i] - 1e-9)
        current = -w.v["idd"] + np.median(w.v["idd"][idle])
        energy[read] = float(np.trapezoid(current[m], w.t[m]) * vdd * 1e12)
    per_column = max(0.0, (energy["A"] - energy["B"]) / w.info["columns"])
    _, instances = deck.assemble.netlist(name, work)
    leakage = sum(data[k][0] for k, _, _ in instances if k in data)
    contacts = plan.rows * plan.mux + ones * plan.data_rows
    leakage += contacts * _bit_leakage(tech, corner, work) * vdd * 1e9

    pins = {}
    for kind, _, nets in instances:
        for pin, net in nets.items():
            if net in ("A_CLK", "A_MEN") or net.startswith("A_ADDR"):
                pins[net] = pins.get(net, 0) + data[kind][1].get(pin, 0)
    for net in pins:
        pins[net] = round(pins[net] + wires.get(net, 0) * deck.C_WIRE * 1e-3, 6)
    return Result(corner, delay, transition, constraints(plan, tech, name, work, corner), min_period,
                  pulse[0], pulse[1], pins, energy["B"] + per_column * ones, leakage, checks)


def _measure(w, reads):
    edges, period = w.info["edges"], w.info["period"]
    find = lambda key, level, rising, i: _need(w.cross(key, level, rising, edges[i], edges[i] + period), key)
    delay, transition, checks = {}, {}, {}
    for edge, i in (("rise", 2), ("fall", 1)):
        up = edge == "rise"
        gclk = [find(f"cgk{s}", 0.5, True, i) for s in range(len(SLEWS))]
        shift = [g - gclk[SLEWS.index(SLEW)] for g in gclk]
        load = [find(f"co{k}", 0.5, up, i) - edges[i] for k in range(len(LOADS))]
        # The copies leave out the wire of the real output net.
        offset = find("dout", 0.5, up, i) - edges[i] - load[LOADS.index(LOAD)]
        delay[edge] = [[(s + l + offset) * 1e9 for l in load] for s in shift]
        a, b = (0.2, 0.8) if up else (0.8, 0.2)
        transition[edge] = [(find(f"co{k}", b, up, i) - find(f"co{k}", a, up, i)) * 1e9 for k in range(len(LOADS))]
    margins = {"address_settles": [], "latch_opens": [], "latch_closes": [], "hold": [], "precharge_off": [], "zero": []}
    for i, read in enumerate(reads):
        begin, end = edges[i], edges[i] + period
        enable = find("wl_en", 0.5, True, i)
        wordline = find(f"wl{read.lower()}", 0.5, True, i)
        opens, closes = find("le", 0.5, True, i), find("le", 0.5, False, i)
        for gate_enables, nets in w.info["settle"]:
            rises = [t for n in gate_enables if (t := w.cross(n, 0.5, True, begin, closes))]
            last = [t for n in nets for up in (True, False) if (t := _last(w, n, up, begin, closes))]
            if rises:
                margins["address_settles"].append(min(rises) - max(last, default=begin))
        margins["precharge_off"].append(wordline - find("pc", 0.9, True, i))
        if read == "A":
            data = find("out", 0.5, True, i)
            margins["latch_opens"].append(opens - data)
            margins["latch_closes"].append(closes - data)
            margins["hold"].append(find("out", 0.5, False, i) - closes)
        else:
            m = (w.t > begin) & (w.t < closes)
            margins["zero"].append(float(w.v["dl"][m].min() / w.info["vdd"]))
    for key, values in margins.items():
        if values:
            checks[key] = min(values) * (1 if key == "zero" else 1e9)
            if checks[key] <= (0.7 if key == "zero" else 0):
                raise TimingError(f"{key} margin is {checks[key]:.3f} in the read simulation")
    return delay, transition, checks


def _last(w, key, rising, after, before):
    y, x = w.v[key], 0.5 * w.info["vdd"]
    m = (w.t > after) & (w.t < before)
    t, y = w.t[m], y[m]
    up = (y[:-1] < x) & (y[1:] >= x) if rising else (y[:-1] > x) & (y[1:] <= x)
    at = np.nonzero(up)[0]
    return float(t[at[-1]]) if len(at) else None


def _need(value, key):
    if value is None:
        raise TimingError(f"{key} does not switch in the read simulation")
    return value


def _pulse_widths(w, edges):
    """High until busy is set, low until the enable latch is open, with a factor 2."""
    busy = max(_need(w.cross("busy", 0.5, True, e), "busy") - e for e in edges) * 1e9
    return 2 * busy, 2 * busy
