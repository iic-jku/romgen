# SPDX-License-Identifier: Apache-2.0
"""LEF view, read back from the finished GDS."""

import re

import klayout.db as kdb

ROUTING = ("metal1", "metal2", "metal3", "metal4")
KEEPOFF = 250  # nm from a pin to the obstruction, above the wide-metal spacing


def _antenna_data(tech):
    """Gate and diffusion area per standard cell pin."""
    text = (tech.cells / "lef" / f"{tech.stdcell}.lef").read_text(encoding="utf-8")
    data = {}
    for cell, body in re.findall(r"^MACRO (\S+)(.*?)^END \1", text, re.M | re.S):
        for pin, pin_body in re.findall(r"^  PIN (\S+)(.*?)^  END \1", body, re.M | re.S):
            areas = {k: sum(map(float, re.findall(rf"ANTENNA{k}AREA ([\d.]+)", pin_body))) for k in ("GATE", "DIFF")}
            data[(cell, pin)] = areas
    return data


def pins(layout, tech, name) -> dict:
    """name: (layer, merged region) from the pin shapes and labels of the top cell."""
    top, found = layout.cell(name), {}
    for metal in ROUTING:
        region = kdb.Region(top.shapes(layout.layer(*tech.layers[f"{metal}_pin"]))).merged()
        for shape in top.shapes(layout.layer(*tech.layers[f"{metal}_label"])).each():
            if shape.is_text():
                hit = region.interacting(kdb.Region(kdb.Box(shape.text_pos.x, shape.text_pos.y, shape.text_pos.x,
                                                            shape.text_pos.y).enlarged(5, 5)))
                if not hit.is_empty():
                    layer, old = found.get(shape.text_string, (metal, kdb.Region()))
                    found[shape.text_string] = (layer, (old + hit).merged())
    return found


def write(name, tech, layout, instances, wires, digest) -> str:
    top = layout.cell(name)
    box = kdb.Region(top.shapes(layout.layer(*tech.layers["boundary"]))).bbox()
    um = lambda v: f"{v / 1000:.3f}"
    antenna = _antenna_data(tech)
    found = pins(layout, tech, name)
    out = ["# SPDX-License-Identifier: Apache-2.0", f"# romgen, content sha256 {digest}", "VERSION 5.7 ;",
           'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {name}", "  CLASS BLOCK ;", "  ORIGIN 0 0 ;",
           f"  FOREIGN {name} 0 0 ;", f"  SIZE {um(box.width())} BY {um(box.height())} ;", "  SYMMETRY X Y R90 ;"]
    blocked = {metal: kdb.Region(box) for metal in ROUTING}
    for pin in sorted(found, key=lambda n: (re.sub(r"\[\d+\]", "", n), int((re.findall(r"\[(\d+)\]", n) or [0])[0]))):
        metal, region = found[pin]
        supply = {"VDD": "POWER", "VSS": "GROUND"}.get(pin)
        direction = "INOUT" if supply else "OUTPUT" if pin.startswith("A_DOUT") else "INPUT"
        out += [f"  PIN {pin}", f"    DIRECTION {direction} ;", f"    USE {supply or ('CLOCK' if pin == 'A_CLK' else 'SIGNAL')} ;"]
        if supply:
            out.append("    SHAPE FEEDTHRU ;")
        else:
            hits = [antenna[(kind, p)] for kind, _, nets in instances for p, net in nets.items()
                    if net == pin and (kind, p) in antenna]
            wire = wires.get(pin, 0) * 0.2
            out.append(f"    ANTENNAPARTIALMETALAREA {wire:.4f} LAYER Metal2 ;")
            if gate := sum(h["GATE"] for h in hits):
                out += ["    ANTENNAMODEL OXIDE1 ;", f"      ANTENNAGATEAREA {gate:.4f} LAYER Metal2 ;"]
            if diff := sum(h["DIFF"] for h in hits):
                out.append(f"    ANTENNADIFFAREA {diff:.4f} LAYER Metal2 ;")
        for polygon in region.each():
            b = polygon.bbox()
            if not polygon.is_box():
                raise RuntimeError(f"pin {pin} is not a rectangle")
            out += ["    PORT", f"      LAYER {metal.capitalize()} ;",
                    f"        RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;", "    END"]
        out.append(f"  END {pin}")
        blocked[metal] -= region.sized(KEEPOFF)
    out.append("  OBS")
    for metal, region in blocked.items():
        # Metal that belongs to no pin but sits next to one stays covered.
        real = kdb.Region(top.begin_shapes_rec(layout.layer(*tech.layers[metal]))).merged()
        own = kdb.Region()
        for m, shapes in found.values():
            if m == metal:
                own += shapes
        region = (region + (real - own) - own).merged()
        out.append(f"    LAYER {metal.capitalize()} ;")
        for polygon in region.decompose_trapezoids_to_region(kdb.Polygon.TD_htrapezoids).each():
            b = polygon.bbox()
            out.append(f"      RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;")
    out += ["  END", f"END {name}", "", "END LIBRARY", ""]
    return "\n".join(out)
