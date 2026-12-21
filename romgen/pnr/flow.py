# SPDX-License-Identifier: Apache-2.0
"""Synthesis and place and route of the periphery."""

import gzip
import math
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .. import periphery

SITE, ROW = 0.48, 3.78
MARGIN = 0.96           # cell rows to the macro edge
STRAP_W, STRAP_SPACE, MAX_PITCH, STRAP_OFFSET = 1.2, 1.6, 24.0, 1.6
DENSITIES = (0.62, 0.53, 0.45, 0.37)  # tried in this order until routing is clean
ROW_Y0 = 1.26           # first cell row above the lower edge
SHIFT = ROW - ROW_Y0    # OpenROAD snaps rows to multiples of ROW, so the DEF sits higher by this


SETTLE = 0.15           # margin of the wordline enable, relative to the address delay
C_WIRE = 0.20           # fF per um of routing
R_WIRE = 0.50           # ohm per um of routing, the whole length counts for every pin
OUTPUT_PINS = {"X", "Y", "Q", "Q_N", "L_HI", "L_LO"}
STA_CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")


class FlowError(RuntimeError):
    pass


class Unroutable(FlowError):
    pass


@dataclass
class Placed:
    width: float
    height: float
    core_x: float
    core_y: float


def run(cmd, cwd: Path, log: str, timeout=3600):
    with open(cwd / log, "w", encoding="utf-8") as f:
        code = subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=f, stderr=subprocess.STDOUT,
                              timeout=timeout).returncode
    text = (cwd / log).read_text(encoding="utf-8", errors="replace")
    if code or re.search(r"^\[ERROR|^ERROR", text, re.M):
        tail = "\n".join(text.splitlines()[-15:])
        raise FlowError(f"{cmd[0]} failed, see {cwd / log}\n{tail}")
    return text


def write_spef(work: Path, name: str):
    """RC star per net for OpenSTA. It ignores nets without pins and resistors."""
    from ..assemble import netlist
    out = ['*SPEF "IEEE 1481-1998"', f'*DESIGN "{name}"', '*DATE "-"', '*VENDOR "-"', '*PROGRAM "-"', '*VERSION "-"',
           '*DESIGN_FLOW "-"', "*DIVIDER /", "*DELIMITER :", "*BUS_DELIMITER [ ]", "*T_UNIT 1 NS", "*C_UNIT 1 FF",
           "*R_UNIT 1 OHM", "*L_UNIT 1 HENRY", ""]
    ports, instances = netlist(name, work)
    pins = {}
    for kind, inst, nets in instances:
        for pin, net in nets.items():
            if net not in ("VDD", "VSS", ""):
                output = pin.startswith("OUT") if kind.endswith("_core") else pin in OUTPUT_PINS
                pins.setdefault(net, []).append((f"*I {inst}:{pin}", "O" if output else "I", output))
    for port in ports:
        if port in pins:
            output = not port.startswith("A_DOUT")  # an input port drives its net
            pins[port].append((f"*P {port}", "I" if output else "O", output))
    lengths = wire_lengths(work)
    for net, ends in pins.items():
        um = lengths.get(net, 0)
        out += [f"*D_NET {net} {um * C_WIRE:.4f}", "*CONN", *(f"{end} {way}" for end, way, _ in ends),
                "*CAP", f"1 {net}:1 {um * C_WIRE:.4f}", "*RES"]
        for i, (end, _, driver) in enumerate(ends, 1):
            out.append(f"{i} {net}:1 {end[3:]} {0.01 if driver else max(0.01, um * R_WIRE):.3f}")
        out += ["*END", ""]
    (work / "wires.spef").write_text("\n".join(out), encoding="utf-8")


def wire_lengths(work: Path) -> dict:
    """Routed um per net."""
    lines = (work / "wires.csv").read_text(encoding="utf-8").splitlines()[1:]
    return {f[1].replace("\\", ""): float(f[2]) for f in map(str.split, lines)}


def annotated(log: str) -> bool:
    """True if every net of an OpenSTA run got its wire load."""
    return re.findall(r"^Found (\d+) (?:partially )?unannotated", log, re.M) == ["0", "0"]


def settle_margin(tech, name, work: Path) -> float:
    """Worst ratio over the corners of the address margin to the address delay."""
    write_spef(work, name)
    ratios = []
    for corner in STA_CORNERS:
        env = dict(os.environ, ROMGEN_LIB=str(lib_path(tech, corner)), ROMGEN_TOP=name)
        done = subprocess.run(["sta", "-no_splash", "-exit", str(Path(__file__).with_name("settle.tcl"))], cwd=work,
                              env=env, capture_output=True, text=True, timeout=600)
        (work / f"settle_{corner}.log").write_text(done.stdout + done.stderr, encoding="utf-8")
        found = re.search(r"^SETTLE (\S+) (\S+)$", done.stdout, re.M)
        if not found or not annotated(done.stdout):
            raise FlowError(f"OpenSTA failed, see {work / f'settle_{corner}.log'}")
        ratios.append(float(found[1]) / float(found[2]))
    return min(ratios)


def periphery_for(plan, tech, core, name, work: Path):
    """Synthesis and routing with the shortest start delay that is safe."""
    for start in periphery.START_CELLS:
        synthesize(plan, tech, name, work, start=start)
        placed = place_and_route(plan, tech, core, name, work)
        ratio = settle_margin(tech, name, work)
        if ratio >= SETTLE:
            return placed
        print(f"[INFO] start delay {'+'.join(start)} leaves {ratio:.2f} of the address delay, trying a longer one")
    raise FlowError("the address decoder is too slow for every start delay")


def _core_lef(core, name) -> str:
    x0, y0, x1, y1 = core.box
    w, h = x1 - x0, y1 - y0
    out = ["VERSION 5.7 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', f"MACRO {name}", "  CLASS BLOCK ;",
           "  ORIGIN 0 0 ;", f"  SIZE {w:.3f} BY {h:.3f} ;"]
    by_name = {}
    for pin in core.pins:
        by_name.setdefault(pin.name, []).append(pin)
    for pin_name, shapes in by_name.items():
        use = {"VDD": "POWER", "VSS": "GROUND"}.get(pin_name, "SIGNAL")
        out += [f"  PIN {pin_name}", f"    DIRECTION {shapes[0].direction} ;", f"    USE {use} ;", "    PORT"]
        for s in shapes:
            a, b, c, d = s.box
            out.append(f"      LAYER {s.layer.capitalize()} ;")
            out.append(f"        RECT {a - x0:.3f} {b - y0:.3f} {c - x0:.3f} {d - y0:.3f} ;")
        out += ["    END", f"  END {pin_name}"]
    out.append("  OBS")
    for layer, left, low in (("Metal1", 0, 0), ("Metal2", 0.81, 0.81), ("Metal3", 0.81, 0.50)):
        out += [f"    LAYER {layer} ;", f"      RECT {left:.3f} {low:.3f} {w:.3f} {h:.3f} ;"]
    out += ["  END", f"END {name}", "END LIBRARY", ""]
    return "\n".join(out)


def _core_lib(plan, core, name) -> str:
    """Pin capacitances for buffering. Timing arcs are not needed here."""
    width = core.box[2] - core.box[0]
    gate, wire = 1.4e-3, 0.17e-3  # pF per um of gate width and of line
    caps = {f"IN{r}": 2.28 * gate for r in range(plan.rows)}
    caps |= {f"SEL{k}": plan.cols / plan.mux * 0.26 * gate + 2 * width * wire for k in range(plan.mux)}
    caps |= {"PCB": plan.cols * 0.52 * gate + 2 * width * wire,
             "PCS": (plan.bits + 1) * 1.05 * gate + 2 * width * wire}
    pins = [f"  pin({n}) {{ direction : input; capacitance : {c:.6f}; }}" for n, c in caps.items()]
    pins += [f"  pin(OUT{g}) {{ direction : output; function : \"0\"; max_capacitance : 0.03; }}"
             for g in range(plan.bits + 1)]
    return "\n".join([
        "library(rom_core) {", '  delay_model : table_lookup; time_unit : "1ns"; voltage_unit : "1V";',
        '  current_unit : "1mA"; capacitive_load_unit(1, pf); pulling_resistance_unit : "1kohm";',
        '  leakage_power_unit : "1pW"; nom_voltage : 1.08; nom_temperature : 125; nom_process : 1;',
        "  input_threshold_pct_rise : 50; input_threshold_pct_fall : 50; output_threshold_pct_rise : 50;",
        "  output_threshold_pct_fall : 50; slew_lower_threshold_pct_rise : 20; slew_upper_threshold_pct_rise : 80;",
        "  slew_lower_threshold_pct_fall : 20; slew_upper_threshold_pct_fall : 80;",
        f"  cell({name}) {{ area : 1; interface_timing : true;", *pins, "  }", "}", ""])


def lib_path(tech, corner) -> Path:
    return tech.cells / "lib" / f"{tech.stdcell}_{corner}.lib.gz"


def synthesize(plan, tech, name, work: Path, **delays) -> str:
    """Returns the mapped netlist with every remaining generic cell mapped."""
    lib = work / "slow.lib"
    lib.write_bytes(gzip.decompress(lib_path(tech, "slow_1p08V_125C").read_bytes()))
    (work / "rtl.v").write_text(periphery.verilog(plan, tech, name, **delays), encoding="utf-8")
    dont = " ".join(f"-dont_use {tech.cell_prefix}_{c}" for c in ("lgcp_1", "slgcp_1", "sighold", "*_16"))
    pre = tech.cell_prefix
    (work / "synth.ys").write_text(f"""read_liberty -lib slow.lib
read_verilog rtl.v
hierarchy -check -top {name}
synth -flatten -top {name}
abc -liberty slow.lib {dont}
hilomap -hicell {pre}_tiehi L_HI -locell {pre}_tielo L_LO
setundef -zero
opt_clean -purge
check -assert
tee -o stat.txt stat -liberty slow.lib
write_verilog -noattr -noexpr -nohex -nodec netlist.v
""", encoding="utf-8")
    run(["yosys", "synth.ys"], work, "synth.log")
    return (work / "stat.txt").read_text(encoding="utf-8")


def _cell_area(netlist: str, tech) -> tuple[float, float]:
    """Area of the row decoder and of everything else."""
    lef = (tech.cells / "lef" / f"{tech.stdcell}.lef").read_text(encoding="utf-8")
    width = {m[1]: float(m[2]) for m in re.finditer(r"MACRO (\S+).*?SIZE\s+([\d.]+)\s+BY", lef, re.S)}
    left = other = 0.0
    for kind, inst in re.findall(rf"^\s*({tech.cell_prefix}_\w+) (\S+) \(", netlist, re.M):
        if inst.startswith(("u_row", "u_pre", "u_spare")):
            left += width[kind] * ROW
        else:
            other += width[kind] * ROW
    return left, other


def place_and_route(plan, tech, core, name, work: Path) -> Placed:
    for density in DENSITIES[plan.rows > 128:]:  # long decoders never fit the first
        try:
            return _place_and_route(plan, tech, core, name, work, density)
        except Unroutable as err:
            print(f"[WARNING] utilization {density}: {err}")
    raise FlowError(f"no routable periphery found, see {work}")


def _place_and_route(plan, tech, core, name, work: Path, density) -> Placed:
    netlist = (work / "netlist.v").read_text(encoding="utf-8")
    left_area, other_area = _cell_area(netlist, tech)
    x0, y0, x1, y1 = core.box
    core_w, core_h = x1 - x0, y1 - y0
    # Row decoder left of the core, everything else below it.
    left_w = max(12 * SITE * 2, left_area * 1.25 / density / core_h)
    left_w = math.ceil(left_w / SITE) * SITE
    spill = 0.25 * other_area + 0.1 * left_area  # buffers and tie cells
    rows_below = max(4, math.ceil((other_area + spill) / density / (left_w + core_w) / ROW))
    core_x = round(MARGIN + left_w + 1.44, 3)
    rows_below += rows_below % 2  # an N-well corner on a VDD rail violates NW.d
    core_y = round(ROW_Y0 + rows_below * ROW + 0.76, 3)
    width = round(math.ceil((core_x + core_w) / SITE) * SITE, 3)
    height = round(math.ceil((core_y + core_h) / 0.42) * 0.42, 3)
    rows_total = int((height - ROW_Y0 - 0.6) / ROW)

    # One strap pair at the left edge, one at the start of the bit array, even
    # steps between them. So the narrowest array still gets both supplies.
    first = core_x - x0 + STRAP_W / 2 - MARGIN - STRAP_OFFSET
    pitch = round(math.floor(first / math.ceil(first / MAX_PITCH) / 0.01) * 0.01, 3)

    pins = {}
    track = lambda x: round(round(x / SITE) * SITE, 3)
    taken = set()

    def under_strap(x):
        # The via stacks of the straps end in Metal2 pads on the lowest rail.
        at = (x - MARGIN - STRAP_OFFSET + 1) % pitch - 1
        return min(abs(at), abs(at - STRAP_W - STRAP_SPACE)) < STRAP_W / 2 + 0.13 + 0.24

    def put(pin, x):
        x = track(x)
        while x in taken or under_strap(x):
            x = round(x + SITE, 3)
        taken.add(x)
        pins[pin] = x

    def taken_near(x):
        taken.update(round(x + k * SITE, 3) for k in (-1, 1))

    out_x = {p.name: (p.box[0] + p.box[2]) / 2 - x0 + core_x for p in core.pins}
    for b in range(plan.bits):
        put(f"A_DOUT[{b}]", out_x[f"OUT{b}"])
        taken_near(pins[f"A_DOUT[{b}]"])
    controls = ["A_CLK", "A_MEN"] + [f"A_ADDR[{i}]" for i in range(plan.address_bits)]
    for i, pin in enumerate(controls):
        put(pin, 1.44 + i * max(2, int(core_x / SITE / (len(controls) + 1))) * SITE)
        taken_near(pins[pin])
    if max(pins.values()) > width - 0.5:
        raise FlowError("the pins do not fit on the bottom edge")

    pre = tech.cell_prefix
    values = {
        "top": name, "die_w": width, "die_y0": round(SHIFT, 3), "die_y1": round(height + SHIFT, 3), "row_x0": MARGIN, "row_y0": ROW,
        "row_x1": width - MARGIN, "row_y1": round(ROW + rows_total * ROW, 3),
        "cut_x": round(core_x - 1.0, 3), "cut_y": round(core_y + SHIFT - 0.5, 3), "core_x": core_x,
        "core_y": round(core_y + SHIFT, 3),
        "strap_w": STRAP_W, "strap_space": STRAP_SPACE, "strap_pitch": pitch, "strap_offset": STRAP_OFFSET,
        "density": round(density + 0.12, 3), "site": "CoreSite", "pin_y": round(SHIFT + 0.26, 3),
        "tech_lef": tech.cells / "lef" / f"{pre}_tech.lef", "cell_lef": tech.cells / "lef" / f"{tech.stdcell}.lef",
        "lib_slow": "slow.lib",
        "tiehi": f"{pre}_tiehi/L_HI", "tielo": f"{pre}_tielo/L_LO",
        "fillers": " ".join(f"{pre}_{c}" for c in ("decap_8", "decap_4", "fill_8", "fill_4", "fill_2", "fill_1")),
        "tracks": "tracks.tcl", "pin_x": " ".join(f"{{{k}}} {v}" for k, v in pins.items()),
    }
    (work / "setup.tcl").write_text("".join(f"set {k} {{{v}}}\n" for k, v in values.items()), encoding="utf-8")
    steps = {}
    info = tech.root / "libs.tech" / "librelane" / tech.stdcell / "tracks.info"
    for line in info.read_text(encoding="utf-8").splitlines():
        if line.strip():
            layer, axis, offset, step = line.split()
            steps.setdefault(layer, {})[axis] = (offset, step)
    (work / "tracks.tcl").write_text("".join(
        f"make_tracks {n} -x_offset {v['X'][0]} -x_pitch {v['X'][1]} -y_offset {v['Y'][0]} -y_pitch {v['Y'][1]}\n"
        for n, v in steps.items()), encoding="utf-8")
    (work / "core.lef").write_text(_core_lef(core, "rom_core"), encoding="utf-8")
    (work / "core.lib").write_text(_core_lib(plan, core, "rom_core"), encoding="utf-8")
    script = Path(__file__).with_name("periphery.tcl")
    (work / "drc.rpt").unlink(missing_ok=True)
    text = run(["openroad", "-exit", "-no_splash", "-threads", "4", script], work, "pnr.log")
    drc = (work / "drc.rpt")
    if drc.exists() and drc.read_text(encoding="utf-8").strip():
        raise Unroutable(f"routing violations remain, see {drc}")
    return Placed(width, height, core_x, core_y)
