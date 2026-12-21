# SPDX-License-Identifier: Apache-2.0
"""Hand-drawn core: bit array, wordline drivers and column circuits.

The last column group stores 1 in every bit. Its output is the replica that
ends the read. Inputs sit at the left edge (rows and PCB in Metal2,
SEL and PCS in Metal3), outputs in Metal2 at the bottom edge. Supplies are horizontal Metal3 stripes, Metal4 stays free.
"""

from dataclasses import dataclass

import klayout.db as kdb

from .array import COL, PAIR, build_array, column_x, row_y
from .columns import add_columns, tap_stack
from .driver import WIDTH as DRIVER_WIDTH
from .driver import add_drivers

STRAP_EVERY = 16
STRIPE_PAIRS = 8            # Metal3 stripe of each supply every 8 row pairs
LEFT = -DRIVER_WIDTH - 0.90


@dataclass
class Pin:
    name: str
    direction: str
    layer: str
    box: tuple


@dataclass
class Core:
    name: str
    box: tuple
    pins: list


def build_core(layout: kdb.Layout, tech, bits, mux: int, name: str) -> Core:
    rows = len(bits)
    array = build_array(layout, tech, bits, STRAP_EVERY, name, wl_pins=False, columns=True)
    top = array.cell
    add_drivers(top, rows, pins=False)
    info = add_columns(array, mux, STRAP_EVERY, drivers=True)
    y_top = row_y(rows - 1) + PAIR * 1.5
    x0, y0 = LEFT, round(info.bottom - 0.35, 3)
    x1, y1 = round(array.width + 0.90, 3), round(y_top + 0.90, 3)
    pins = []

    def left_pin(net, y, x_from, layer="metal2"):
        box = (x0, round(y - 0.10, 3), x_from, round(y + 0.10, 3))
        top.box(layer, *box)
        _pin(top, pins, net, "INPUT", layer, (x0, box[1], x0 + 0.60, box[3]))

    for r in range(rows):
        left_pin(f"IN{r}", row_y(r) + (0.215 if r % 2 == 0 else -0.215), -DRIVER_WIDTH)
    left_pin("PCB", info.pcb, 0.0)
    for k, y in enumerate(info.sel):
        left_pin(f"SEL{k}", y, 0.0, "metal3")
    left_pin("PCS", info.pcs, 0.0, "metal3")
    for g in range(array.cols // mux):
        x = info.outputs[g]
        top.box("metal2", x - 0.10, y0, x + 0.10, info.bottom)
        _pin(top, pins, f"OUT{g}", "OUTPUT", "metal2", (round(x - 0.10, 3), y0, round(x + 0.10, 3), y0 + 0.60))

    # Supply stripes on the ties between row pairs, VSS and VDD in turn.
    pairs = rows // 2 + 2
    for p in range(pairs + 1):
        y = round(PAIR * p - PAIR / 2, 3)
        if p in (1, pairs) or (p % STRIPE_PAIRS == 1 and p < pairs):
            for x in info.straps:
                tap_stack(top, x, y)
            _stripe(top, pins, "VSS", -0.30, y, array.width + 0.60)
        if p % STRIPE_PAIRS == 5 and 1 <= p <= pairs - 1 or (p == pairs - 1 and pairs < 7):
            tap_stack(top, -DRIVER_WIDTH, y)
            _stripe(top, pins, "VDD", -DRIVER_WIDTH, y, array.width + 0.60)
    for net, ys in (("VDD", info.vdd), ("VSS", (info.vss,))):
        for y in ys:
            half = 0.175 if y == info.vdd[1] else 0.245
            _stripe(top, pins, net, 0, y, array.width, half, draw=False)
    # Names of the inner lines, so that LVS does not have to guess symmetric nets.
    for c in range(array.cols):
        _label(top, "metal1", f"BL{c}", column_x(c, STRAP_EVERY) + COL / 2, 0)
    for r in range(rows):
        _label(top, "metal2", f"WL{r}", 0.10, row_y(r) + (0.215 if r % 2 == 0 else -0.215))
    top.box("boundary", x0, y0, x1, y1)
    top.box("digibnd", x0, y0, x1, y1)
    return Core(name, (x0, y0, x1, y1), pins)


def _stripe(top, pins, net, x0, y, x1, half=0.245, draw=True):
    box = (round(x0, 3), round(y - half, 3), round(x1, 3), round(y + half, 3))
    if draw:
        top.box("metal3", *box)
    _pin(top, pins, net, "INOUT", "metal3", box)


def _pin(top, pins, net, direction, layer, box):
    top.box(f"{layer}_pin", *box)
    _label(top, layer, net, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    pins.append(Pin(net, direction, layer, box))


def _label(top, layer, net, x, y):
    top.cell.shapes(top._layer(f"{layer}_label")).insert(kdb.Text(net, round(x * 200) * 5, round(y * 200) * 5))
