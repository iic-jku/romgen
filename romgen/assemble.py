# SPDX-License-Identifier: Apache-2.0
"""Merge the routed periphery, the standard cells and the core into one GDS."""

import re
from pathlib import Path

import klayout.db as kdb

from .layout.draw import nm
from .pnr.flow import SHIFT


def merge(tech, name: str, core, core_layout: kdb.Layout, placed, work: Path) -> kdb.Layout:
    options = kdb.LoadLayoutOptions()
    lefdef = options.lefdef_config
    lefdef.read_lef_with_def = False
    lefdef.lef_files = [str(tech.cells / "lef" / f"{tech.cell_prefix}_tech.lef"),
                        str(tech.cells / "lef" / f"{tech.stdcell}.lef"), str(work / "core.lef")]
    lefdef.map_file = str(tech.root / "libs.tech" / "klayout" / "tech" / f"{tech.cell_prefix}.map")
    lefdef.net_property_name = lefdef.instance_property_name = lefdef.pin_property_name = None
    lefdef.dbu = 0.001
    layout = kdb.Layout()
    layout.read(str(work / "out.def"), options)
    top = layout.cell(name)
    top.transform(kdb.Trans(0, -nm(round(SHIFT, 3))))
    cells = kdb.Layout()
    cells.read(str(tech.cells / "gds" / f"{tech.stdcell}.gds"))

    for index in list(top.each_child_cell()):
        cell = layout.cell(index)
        if cell.name.startswith(tech.cell_prefix + "_"):
            source = cells.cell(cell.name)
            if source is None:
                raise RuntimeError(f"{cell.name} is not in the standard cell GDS")
            cell.clear()
            cell.copy_tree(source)
        elif cell.name.startswith("rom_core"):
            layout.delete_cell_rec(index)
    core_cell = layout.create_cell(f"{name}_core")
    core_cell.copy_tree(core_layout.cell(core.name))
    for index in core_cell.called_cells():
        layout.rename_cell(index, f"{name}_{layout.cell(index).name.removeprefix('rom_')}")
    dx, dy = nm(placed.core_x - core.box[0]), nm(placed.core_y - core.box[1])
    top.insert(kdb.CellInstArray(core_cell.cell_index(), kdb.Trans(dx, dy)))
    _supply_vias(tech, layout, top, core, dx, dy, work)

    # The core keeps its pin labels: LVS then compares it as a block of its own.
    label = layout.layer(*tech.layers["metal4_label"])
    for net, x, _ in straps(work):  # the DEF reader names only one strap per supply
        top.shapes(label).insert(kdb.Text(net, x, nm(placed.height) // 2 // 5 * 5))
    boundary = layout.layer(*tech.layers["boundary"])
    top.shapes(boundary).clear()
    top.shapes(boundary).insert(kdb.Box(0, 0, nm(placed.width), nm(placed.height)))
    for index in core_cell.called_cells() + [core_cell.cell_index()]:
        layout.cell(index).shapes(boundary).clear()
    return layout


def straps(work: Path):
    """Metal4 supply straps of the DEF as (net, center x, width) in nm."""
    text = (work / "out.def").read_text(encoding="utf-8")
    special = text[text.index("\nSPECIALNETS"):text.index("\nEND SPECIALNETS")]
    found = []
    for block in re.split(r"\n\s*- ", special)[1:]:
        for m in re.finditer(r"Metal4 (\d+) \+ SHAPE STRIPE \( (\d+) \d+ \) \( (\d+) \d+ \)", block):
            if m[2] == m[3]:
                found.append((block.split()[0], int(m[2]), int(m[1])))
    return sorted(found, key=lambda s: s[1])


def _supply_vias(tech, layout, top, core, dx, dy, work):
    via = layout.layer(*tech.layers["via3"])
    count = {"VDD": 0, "VSS": 0}
    for net, x, width in straps(work):
        for pin in core.pins:
            if pin.name != net:
                continue
            x0, y0, x1, y1 = (nm(v) for v in pin.box)
            if x - width // 2 < x0 + dx or x + width // 2 > x1 + dx:
                continue
            y = (y0 + y1) // 2 + dy
            for i in (-410, 0, 410):
                top.shapes(via).insert(kdb.Box(x + i - 95, y - 95, x + i + 95, y + 95))
            count[net] += 1
    if not all(count.values()):
        raise RuntimeError(f"a supply strap misses the core: {count}")


def netlist(name: str, work: Path):
    """Ports and flat instances (cell, instance, {pin: net}) of the routed periphery."""
    text = (work / "out.v").read_text(encoding="utf-8")
    ports = []
    for _, high, port in re.findall(r"^\s*(input|output|inout)\s+(?:\[(\d+):0\]\s+)?(\S+);", text, re.M):
        ports += [f"{port}[{i}]" for i in range(int(high) + 1)] if high else [port]
    if re.search(r"^\s*assign ", text, re.M):
        raise RuntimeError("the routed netlist has net aliases")
    instances = []
    for kind, inst, pins in re.findall(r"^\s*(\w+) (\\\S+ |\w+) \((\..*?)\);", text, re.M | re.S):
        nets = {k: v.strip().lstrip("\\").strip() for k, v in re.findall(r"\.(\w+)\s*\(([^()]*)\)", pins)}
        inst = inst.strip().lstrip("\\").replace("/", "_")
        instances.append((f"{name}_core" if kind == "rom_core" else kind, inst, nets))
    return ports, instances


def pin_order(text: str) -> dict:
    return {m[1]: m[2].split() for m in re.finditer(r"^\.SUBCKT (\S+) (.*)$", text, re.M | re.I)}


def instance_lines(instances, order) -> list[str]:
    return [f"X{inst} " + " ".join(nets.get(p) or f"nc_{inst}_{p}" for p in order[kind]) + f" {kind}"
            for kind, inst, nets in instances]


def cdl(tech, name: str, core_cdl: str, work: Path) -> str:
    """Flat netlist of the macro on top of the core and the standard cells."""
    library = (tech.cells / "cdl" / f"{tech.stdcell}.cdl").read_text(encoding="utf-8")
    ports, instances = netlist(name, work)
    used = {kind for kind, _, _ in instances}
    cells = [m[0] for m in re.finditer(r"^\.SUBCKT (\S+) .*?^\.ENDS.*?$", library, re.M | re.S | re.I) if m[1] in used]
    lines = instance_lines(instances, pin_order(library) | pin_order(core_cdl))
    return "\n\n".join([*cells, core_cdl.strip(), "\n".join(
        [f".SUBCKT {name} {' '.join(ports)}", *lines, ".ENDS"])]) + "\n"


def spice(tech, name: str, core_cdl: str, work: Path) -> str:
    """Same netlist for simulation: the PDK transistors are subcircuits there."""
    text = cdl(tech, name, core_cdl, work)
    return re.sub(r"^M", "XM", re.sub(r"^\*\.PININFO.*\n", "", text, flags=re.M), flags=re.M)
