# SPDX-License-Identifier: Apache-2.0
"""Netlists from the GDS and from CDL or SPICE files in one simple form.

A netlist is (ports, devices, cells): devices are (kind, drain, gate, source)
with kind n or p, cells are (type, {pin: net}). The core is flat transistors,
the periphery stays at the level of the standard cells.
"""

import re
from dataclasses import dataclass, field

import klayout.db as kdb

from .spec import LAYERS


@dataclass
class Netlist:
    ports: set = field(default_factory=set)
    devices: list = field(default_factory=list)
    cells: list = field(default_factory=list)


def from_spice(path, rom) -> Netlist:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"\n\+", " ", text)
    subckts = {}
    for name, ports, body in re.findall(r"^\.SUBCKT (\S+)([^\n]*)\n(.*?)^\.ENDS", text, re.M | re.S | re.I):
        subckts[name] = (ports.split(), [l.split() for l in body.splitlines() if l and l[0] in "MX"])
    ports, lines = subckts[rom.name]
    out = Netlist(set(ports))
    for fields in lines:
        plain = [f for f in fields if "=" not in f]
        cell, nets = plain[-1], plain[1:-1]
        pins = subckts[cell][0]
        if len(pins) != len(nets):
            raise ValueError(f"{fields[0]}: {len(nets)} nets for {len(pins)} pins")
        connection = dict(zip(pins, nets))
        if cell != f"{rom.name}_core":
            out.cells.append((cell, connection))
            continue
        for device in subckts[cell][1]:
            drain, gate, source, _, model = device[1:6]
            net = lambda n: connection.get(n, f"core/{n}")
            out.devices.append(("n" if "nmos" in model else "p", net(drain), net(gate), net(source)))
    return out


def from_gds(layout, rom, prefix) -> Netlist:
    """Own extraction with klayout.db. Standard cells are black boxes with labeled pins."""
    layout = layout.dup()
    top = layout.cell(rom.name)
    core = layout.cell(f"{rom.name}_core")
    layers = {k: layout.layer(*v) for k, v in LAYERS.items()}
    core.flatten(-1, True)
    out = Netlist()

    # Transistors of the core, with nets per geometry.
    names, devices = _extract(layout, core, layers, True)
    core_devices = [(k, *(names(n) for n in nets)) for k, nets in devices]

    # Wires of the top level with the pins of the cells below. Every cell pin
    # is a probe point: a label position on a pin of the placed cell.
    probes = []
    for instance in list(top.each_inst()):
        cell = instance.cell
        is_core = cell.cell_index() == core.cell_index()
        if not is_core and not cell.name.startswith(prefix + "_"):
            continue
        transforms = [instance.trans]
        if instance.is_regular_array():
            transforms = [kdb.Trans(instance.a * i + instance.b * j) * instance.trans
                          for i in range(max(1, instance.na)) for j in range(max(1, instance.nb))]
        for trans in transforms:
            pins = {}
            for metal, label in (("metal1", (8, 25)), ("metal2", (10, 25)), ("metal3", (30, 25))):
                for shape in cell.shapes(layout.layer(*label)).each():
                    if shape.is_text() and not re.match(r"(BL|WL)\d+$", shape.text_string if is_core else ""):
                        pins.setdefault(shape.text_string, []).append((metal, trans * shape.text_pos.to_p()
                                                                       if hasattr(shape.text_pos, "to_p") else trans * kdb.Point(shape.text_pos.x, shape.text_pos.y)))
            probes.append((cell.name, is_core, pins))
    nets, _ = _extract(layout, top, layers, False)
    for name, is_core, pins in probes:
        connection = {}
        for pin, places in pins.items():
            found = {nets.at(metal, point) for metal, point in places} - {None}
            if len(found) > 1:
                raise ValueError(f"pin {pin} of {name} sits on {sorted(found)}")
            connection[pin] = found.pop() if found else f"open/{name}/{pin}/{len(out.cells)}"
        if is_core:
            for kind, *terminals in core_devices:
                out.devices.append((kind, *(connection.get(t, f"core/{t}") for t in terminals)))
        else:
            out.cells.append((name, connection))
    out.ports = nets.labels
    return out


class _Nets:
    def __init__(self, l2n, regions, circuit):
        self.l2n, self.regions, self.circuit = l2n, regions, circuit
        self.labels = {n.name for n in circuit.each_net() if n.name}

    def __call__(self, net):
        return net.expanded_name()

    def at(self, metal, point):
        net = self.l2n.probe_net(self.regions[metal], point)
        return net.expanded_name() if net else None


def _extract(layout, cell, layers, devices):
    l2n = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(layout, cell, []))
    l2n.threads = 4
    make = lambda name: l2n.make_polygon_layer(layers[name], name)
    r = {name: make(name) for name in ("activ", "gatpoly", "cont", "metal1", "via1", "metal2", "via2", "metal3",
                                       "via3", "metal4", "psd", "nwell")}
    texts = {m: l2n.make_text_layer(layout.layer(*l), f"{m}_label")
             for m, l in (("metal1", (8, 25)), ("metal2", (10, 25)), ("metal3", (30, 25)), ("metal4", (50, 25)))}
    found = []
    if devices:
        gate = r["activ"] & r["gatpoly"]
        diffusion = r["activ"] - r["gatpoly"]
        ngate, pgate = gate - r["nwell"], gate & r["nwell"]
        nsd, psd = diffusion - r["nwell"], diffusion & r["nwell"]
        poly = r["gatpoly"]
        for layer in (poly, nsd, psd, r["cont"]):
            l2n.connect(layer)
        for layer in (poly, nsd, psd, r["metal1"]):
            l2n.connect(r["cont"], layer)
    for name in ("metal1", "via1", "metal2", "via2", "metal3", "via3", "metal4"):
        l2n.connect(r[name])
    for via, low, high in (("via1", "metal1", "metal2"), ("via2", "metal2", "metal3"), ("via3", "metal3", "metal4")):
        l2n.connect(r[via], r[low])
        l2n.connect(r[via], r[high])
    for metal, text in texts.items():
        l2n.connect(r[metal], text)
    l2n.extract_netlist()
    circuit = l2n.netlist().circuit_by_name(cell.name)
    nets = _Nets(l2n, r, circuit)
    nets.keep = (l2n, texts)
    if devices:
        # The device extractor of KLayout takes minutes on the long shared
        # diffusions. All gates are rectangles, so the nets beside them do it.
        for kind, gates, sd in (("n", ngate, nsd), ("p", pgate, psd)):
            for polygon in gates.merged().each():
                if not polygon.is_box():
                    raise ValueError(f"gate at {polygon.bbox()} is not a rectangle")
                b, c = polygon.bbox(), polygon.bbox().center()
                probe = lambda layer, x, y: l2n.probe_net(layer, kdb.Point(x, y))
                sides = [n for n in (probe(sd, c.x, b.top + 10), probe(sd, c.x, b.bottom - 10),
                                     probe(sd, b.left - 10, c.y), probe(sd, b.right + 10, c.y)) if n]
                gate_net = probe(poly, c.x, c.y)
                if len(sides) != 2 or gate_net is None:
                    raise ValueError(f"gate at {b} has {len(sides)} diffusions")
                found.append((kind, (sides[0], gate_net, sides[1])))
    return nets, found
