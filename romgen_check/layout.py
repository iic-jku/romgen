# SPDX-License-Identifier: Apache-2.0
"""Content of the GDS: by geometry, and comparison of two versions."""

import klayout.db as kdb

from .spec import LAYERS, TEXT_LAYERS, Map


def read(path) -> kdb.Layout:
    layout = kdb.Layout()
    layout.read(str(path))
    if abs(layout.dbu - 0.001) > 1e-9:
        raise ValueError(f"{path}: database unit {layout.dbu}, expected 0.001")
    return layout


def find_mux(layout, rom) -> int:
    """The column mux follows from the number of transistor columns."""
    core = layout.cell(f"{rom.name}_core")
    if core is None:
        raise ValueError(f"cell {rom.name}_core is not in the layout")
    labels = {s.text_string for s in core.shapes(layout.layer(30, 25)).each() if s.is_text()}
    return len([x for x in labels if x.startswith("SEL")])


def check_bits(layout, rom, mux) -> list[str]:
    """Compare every drain contact and transistor with the bit map."""
    core = layout.cell(f"{rom.name}_core")
    if core is None:
        return [f"cell {rom.name}_core is not in the layout"]
    m = Map(rom, mux)
    region = lambda name: kdb.Region(core.begin_shapes_rec(layout.layer(*LAYERS[name])))
    contacts = {}
    window = kdb.Box(0, 0, m.contact(0, m.columns - 1)[0] + 2000, 1410 * (m.rows // 2 + 2))
    for polygon in region("cont").merged().each():
        box = polygon.bbox()
        if window.contains(box.center()):
            contacts[(box.center().x, box.center().y)] = (box.width(), box.height())
    gates = (region("activ").merged() & region("gatpoly").merged()).merged()
    channel = {}
    for polygon in gates.each():
        box = polygon.bbox()
        channel[(box.center().x, box.center().y)] = (box.width(), box.height())
    metal = region("metal1").merged()
    errors, seen, pads = [], set(), []
    for row in range(m.rows):
        for column in range(m.columns):
            x, y = m.contact(row, column)
            found = (x, y) in contacts
            expected = m.stored(row, column)
            if found:
                seen.add((x, y))
                pads.append(kdb.Box(x - 80, y - 80, x + 80, y + 80))
                if contacts[(x, y)] != (160, 160):
                    errors.append(f"row {row} column {column}: contact is {contacts[(x, y)]} nm")
            if found != bool(expected):
                bit, select = divmod(column, mux)
                where = "replica" if bit == rom.bits else f"address {row * mux + select} bit {bit}"
                errors.append(f"{where}: expected {expected}, found {int(found)}")
            gate = (x, y - 255 if row % 2 == 0 else y + 255)
            if channel.get(gate) != (260, 130):
                errors.append(f"row {row} column {column}: no transistor, found {channel.get(gate)}")
    if not (kdb.Region(pads) - metal).is_empty():
        errors.append("a drain contact is not covered by its bitline")
    # A contact anywhere else in a column, dummy rows included, is an error too.
    # A column is 470 nm wide, the regular contacts of the straps lie outside.
    columns = [m.contact(0, c)[0] for c in range(m.columns)]
    extra = [p for p in contacts if p not in seen and any(abs(p[0] - x) < 235 for x in columns)]
    errors += [f"unexpected contact at {x / 1000:.3f}, {y / 1000:.3f}" for x, y in sorted(extra)]
    return errors


def compare_cont_only(old, new, old_name=None, new_name=None) -> list[str]:
    """Fails if any mask layer other than Cont differs. Texts are exempt."""
    a, b = read(old), read(new)
    tops = [l.cell(n) if n else l.top_cell() for l, n in ((a, old_name), (b, new_name))]
    if None in tops:
        return ["top cell not found"]
    layers = {(i.layer, i.datatype) for l in (a, b) for i in l.layer_infos()} - TEXT_LAYERS
    errors = []
    for layer in sorted(layers):
        regions = [kdb.Region(t.begin_shapes_rec(l.layer(*layer))).merged() for t, l in zip(tops, (a, b))]
        difference = regions[0] ^ regions[1]
        if layer != LAYERS["cont"] and not difference.is_empty():
            box = difference.bbox()
            errors.append(f"layer {layer[0]}/{layer[1]} differs near {box.left / 1000:.3f}, {box.bottom / 1000:.3f}")
    return errors
