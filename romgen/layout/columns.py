# SPDX-License-Identifier: Apache-2.0
"""Column circuits below the array: precharge, column mux, sense inverter.

All y values count down from the lower edge of the array. Bitline c keeps its
Metal1 track down to its mux transistor. The track of the first column of each
group carries the data line DL from there on, and Metal2 collects the others.
"""

from dataclasses import dataclass

from .array import COL, PAIR, STITCH_X, STRAP, VSS_X, Array, column_x
from .draw import Cell
from .driver import WIDTH as DRIVER_WIDTH

PRE_Y = -1.44               # VDD strip of the precharge pair
MUX_Y = -3.32               # gate of mux row 0
MUX_ROW = 0.52
SENSE_WN, SENSE_WP = 0.55, 1.05
SENSE_X = 0.53              # left edge of the sense devices in a group


@dataclass
class ColumnInfo:
    """Absolute y of the lines a core has to reach, and the lower end."""
    pcb: float
    pcs: float
    sel: list
    vdd: tuple
    vss: float
    bottom: float
    straps: list
    outputs: list


def tap_stack(cell, x, y):
    """Metal1 to Metal3 on a strap tie, sized to clear the wordline stitch."""
    cell.box("metal1", x + 0.24, y - 0.145, x + 0.45, y + 0.145)
    cell.center("via1", x + 0.345, y, 0.19, 0.19)
    cell.box("metal2", x + 0.01, y - 0.16, x + 0.465, y + 0.16)
    cell.center("via2", x + 0.345, y, 0.19, 0.19)


def add_columns(array: Array, mux: int, strap_every: int, drivers=False) -> ColumnInfo:
    cols = array.cols
    if cols % mux or (strap_every % mux and mux % strap_every):
        raise ValueError("columns and strap spacing must fit the column mux")
    top, y0 = array.cell, -PAIR / 2
    straps = [column_x(c, strap_every) - STRAP for c in range(0, cols, strap_every)]
    straps.append(array.width - STRAP)
    # Whole nanometers avoid float residue off the grid.
    b = _Offset(top, y0)
    _precharge(b, array, straps, strap_every)
    _mux(b, array, straps, strap_every, mux)
    last = MUX_Y - (mux - 1) * MUX_ROW
    yn = last - 1.10
    bottom = _sense(b, array, straps, strap_every, mux, yn)
    # Vertical supply ties outside the columns.
    w = array.width
    b.box("metal1", w + 0.22, bottom, w + 0.52, PRE_Y - 0.60)
    b.box("metal1", -0.52, yn + 0.11, -0.22, -0.02)
    b.box("metal1", -0.52, -0.235, VSS_X, -0.02)
    b.pin("metal1", "VDD", w + 0.37, PRE_Y - 1.0)
    if drivers:  # wordline driver supply, joined to the precharge rail
        x = VSS_X - DRIVER_WIDTH
        b.box("metal1", x - 0.105, PRE_Y - 0.90, x + 0.105, PAIR)
        b.box("metal2", x - 0.145, PRE_Y - 0.90, 0, PRE_Y - 0.61)
        b.center("via1", x, PRE_Y - 0.755, 0.19, 0.19)
    top.box("digibnd", -1, y0 + bottom - 1.5, w + 1, y0 + 1)
    yp = yn - 1.39

    def absolute(y):
        return round(y + y0, 3)

    for x in straps:
        b.center("via2", x + VSS_X, PRE_Y - 0.755, 0.19, 0.19)
        b.center("via2", x + VSS_X, yn + 0.255, 0.19, 0.19)
    b.box("metal3", 0, PRE_Y - 1.00, w, PRE_Y - 0.51)
    b.box("metal3", 0, yn + 0.01, w, yn + 0.50)
    return ColumnInfo(
        pcb=absolute(PRE_Y + 0.215), pcs=absolute(yp - 0.67),
        sel=[absolute(MUX_Y - k * MUX_ROW) for k in range(mux)],
        vdd=(absolute(PRE_Y - 0.755), absolute(yp - 0.185)), vss=absolute(yn + 0.255),
        bottom=absolute(yp - 1.205), straps=straps,
        outputs=[round(column_x(c, strap_every) + SENSE_X + SENSE_WP - 0.145, 3) for c in range(0, cols, mux)])


class _Offset:
    def __init__(self, cell: Cell, dy: float):
        self.c, self.dy = cell, dy

    def box(self, layer, x0, y0, x1, y1):
        self.c.box(layer, x0, round(y0 + self.dy, 3), x1, round(y1 + self.dy, 3))

    def center(self, layer, x, y, w, h):
        self.box(layer, x - w / 2, y - h / 2, x + w / 2, y + h / 2)

    def pin(self, metal, name, x, y):
        self.c.pin(metal, name, x, round(y + self.dy, 3))


def _gate_stitch(b, x, y, metal=(-0.15, -0.15, 0.15, 0.15)):
    b.center("gatpoly", x, y, 0.30, 0.30)
    b.center("cont", x, y, 0.16, 0.16)
    left, low, right, high = metal
    b.box("metal1", x + left, y + low, x + right, y + high)


def _precharge(b, array, straps, every):
    w, y = array.width, PRE_Y
    b.box("nwell", -0.10, y - 1.18, w + 0.10, y + 0.91)
    b.box("psd", 0.06, y - 0.31, w - 0.06, y + 0.78)
    b.box("activ", straps[0] + VSS_X - 0.13, y - 0.08, straps[-1] + VSS_X + 0.13, y + 0.08)
    for c in range(array.cols):
        x = column_x(c, every) + COL / 2
        b.box("activ", x - 0.13, y - 0.60, x + 0.13, y + 0.60)
        for s in (1, -1):
            b.center("cont", x, y + s * 0.47, 0.16, 0.16)
    for i, sx in enumerate(straps):
        x = sx + VSS_X
        if i + 1 < len(straps):
            b.box("psd", sx + STRAP - 0.42, y - 0.78, straps[i + 1] + 0.20, y)
        b.center("activ", x, y, 0.26, 0.26)
        b.center("cont", x, y, 0.16, 0.16)
        b.box("activ", x - 0.13, y - 0.94, x + 0.13, y - 0.47)
        b.center("cont", x, y - 0.705, 0.16, 0.16)
        b.box("metal1", x - 0.105, y - 0.90, x + 0.105, y + 0.13)
        b.center("via1", x, y - 0.755, 0.19, 0.19)
        for s in (1, -1):
            lo, hi = sorted((y + s * 0.15, y + s * 0.28))
            left = 0.04 if i == 0 else 0
            right = STITCH_X if i + 1 == len(straps) else STRAP
            b.box("gatpoly", sx + left, lo, x - 0.20, hi)
            b.box("gatpoly", x + 0.20, lo, sx + right, hi)
            lo, hi = sorted((y + s * 0.20, y + s * 0.33))
            b.box("gatpoly", x - 0.33, lo, x + 0.33, hi)
            _gate_stitch(b, sx + STITCH_X, y + s * 0.30, (-0.12, -0.15, 0.15, 0.15))
        b.box("metal1", sx + STITCH_X - 0.12, y - 0.45, sx + STITCH_X + 0.15, y + 0.45)
        b.center("via1", sx + STITCH_X, y + 0.30, 0.19, 0.19)
        b.box("metal2", sx + STITCH_X - 0.15, y + 0.115, sx + STITCH_X + 0.15, y + 0.40)
        if i + 1 < len(straps):
            for s in (1, -1):
                lo, hi = sorted((y + s * 0.15, y + s * 0.28))
                b.box("gatpoly", sx + STRAP, lo, straps[i + 1], hi)
    b.box("metal2", 0, y + 0.115, w, y + 0.315)
    b.pin("metal2", "PCB", 0.1, y + 0.215)
    b.box("metal2", 0, y - 0.90, w + 0.52, y - 0.61)
    b.center("via1", w + 0.37, y - 0.755, 0.19, 0.19)


def _mux(b, array, straps, every, mux):
    for k in range(mux):
        g = MUX_Y - k * MUX_ROW
        b.box("gatpoly", STITCH_X - 0.15, g - 0.065, straps[-1] + STITCH_X, g + 0.065)
        for sx in straps:
            # Shifted left, the data line track next to it is 0.21 wide.
            _gate_stitch(b, sx + STITCH_X, g, (-0.18, -0.15, 0.12, 0.15))
        # Metal3 strap. Inside a wide group Metal2 is taken by the data line.
        for i, sx in enumerate(straps):
            if min(i * every, array.cols) % mux == 0:
                b.center("via1", sx + STITCH_X - 0.03, g, 0.19, 0.19)
                b.center("via2", sx + STITCH_X - 0.03, g, 0.19, 0.19)
                b.box("metal2", sx + 0.405, g - 0.15, sx + 0.885, g + 0.15)
        b.box("metal3", 0, g - 0.10, straps[-1] + STITCH_X + 0.12, g + 0.10)
        b.pin("metal3", f"SEL{k}", STITCH_X, g)
    for c in range(array.cols):
        k, first = c % mux, c - c % mux
        g, x = MUX_Y - k * MUX_ROW, column_x(c, every) + COL / 2
        x0 = column_x(first, every) + COL / 2
        b.center("activ", x, g, 0.26, 0.77)
        for s in (1, -1):
            b.center("cont", x, g + s * 0.255, 0.16, 0.16)
        b.box("metal1", x - 0.08, g + 0.12, x + 0.08, 0)
        if k:
            b.box("metal1", x - 0.105, g - 0.54, x + 0.105, g - 0.11)
            b.box("metal2", x0 - 0.10, g - 0.40, x + 0.10, g - 0.11)
            for v in (x0, x):
                b.center("via1", v, g - 0.255, 0.19, 0.19)


def _sense(b, array, straps, every, mux, yn):
    w, yp = array.width, yn - 1.39
    for group, first in enumerate(range(0, array.cols, mux)):
        gx = column_x(first, every)
        x0, xn, xp = gx + SENSE_X, gx + SENSE_X + SENSE_WN, gx + SENSE_X + SENSE_WP
        track = gx + COL / 2
        b.box("metal1", track - 0.105, yp - 0.87, track + 0.105, MUX_Y - 0.11)
        b.box("activ", x0, yn - 0.385, xn, yn + 0.385)
        b.box("activ", x0, yp - 0.895, xp, yp + 0.385)
        for y, right in ((yn, xn), (yp, xp)):
            _gate_stitch(b, track, y, (-0.105, -0.15, 0.105, 0.15))
            b.box("gatpoly", track, y - 0.065, right + 0.18, y + 0.065)
        for y, right in ((yn + 0.255, xn), (yn - 0.255, xn), (yp + 0.255, xp), (yp - 0.255, xp), (yp - 0.765, xp)):
            x = x0 + 0.13
            while x <= right - 0.13 + 1e-9:
                b.center("cont", round(x, 3), y, 0.16, 0.16)
                x += 0.34
        b.box("metal1", x0, yn + 0.15, xn, yn + 0.36)
        b.box("metal1", x0, yp - 0.36, xp, yp - 0.15)
        b.box("metal1", x0 + 0.05, yp + 0.125, x0 + 0.55, yn - 0.125)
        b.box("metal1", x0 + 0.05, yp + 0.125, xp, yp + 0.36)
        b.box("metal1", track - 0.105, yp - 0.87, xp, yp - 0.66)
        b.center("via1", x0 + 0.30, yn + 0.255, 0.19, 0.19)
        # VDD goes up to a Metal3 rail so that OUT can leave in Metal2.
        b.center("via1", x0 + 0.30, yp - 0.255, 0.19, 0.19)
        b.center("via2", x0 + 0.30, yp - 0.255, 0.19, 0.19)
        b.box("metal2", x0 + 0.06, yp - 0.405, x0 + 0.54, yp - 0.105)
        b.box("via1", xp - 0.24, yp + 0.145, xp - 0.05, yp + 0.335)
        b.box("metal2", xp - 0.245, yp - 1.205, xp - 0.045, yp + 0.40)
        b.pin("metal2", f"OUT{group}", xp - 0.145, yp - 1.10)
    # PCS gate crosses the whole block.
    b.box("gatpoly", STITCH_X, yp - 0.575, straps[-1] + STITCH_X, yp - 0.445)
    for sx in straps:
        # Narrow and tall, between the N-well tie and the data line track.
        _gate_stitch(b, sx + STITCH_X, yp - 0.51, (-0.12, -0.21, 0.13, 0.15))
        b.center("via1", sx + STITCH_X + 0.005, yp - 0.515, 0.19, 0.19)
        b.center("via2", sx + STITCH_X + 0.005, yp - 0.67, 0.19, 0.19)
        b.box("metal2", sx + 0.675, yp - 0.88, sx + 0.93, yp - 0.30)
        x = sx + VSS_X
        # Substrate tie on the VSS rail, N-well tie on the VDD rail.
        b.box("activ", x - 0.13, yn - 0.035, x + 0.13, yn + 0.435)
        b.box("psd", x - 0.18, yn - 0.15, x + 0.18, yn + 0.55)
        b.box("activ", x - 0.13, yp - 0.375, x + 0.13, yp + 0.14)
        for y, cont, low in ((yn + 0.255, yn + 0.255, -0.215), (yp - 0.255, yp - 0.24, -0.145)):
            b.center("cont", x, cont, 0.16, 0.16)
            b.box("metal1", x - 0.105, y + low, x + 0.105, y + low + 0.43)
        b.center("via1", x, yn + 0.255, 0.19, 0.19)
        tap_stack(b, sx, yp - 0.255)
    b.box("metal3", 0, yp - 0.77, straps[-1] + STITCH_X + 0.15, yp - 0.57)
    b.pin("metal3", "PCS", STITCH_X, yp - 0.67)
    b.box("nwell", -0.10, yp - 1.205, w + 0.10, yp + 0.695)
    for left, right in zip(straps, straps[1:]):
        b.box("psd", left + VSS_X + 0.17, yp - 1.075, right + VSS_X - 0.17, yp + 0.565)
    b.box("metal2", -0.52, yn + 0.11, w, yn + 0.40)
    b.box("metal3", 0, yp - 0.36, w + 0.52, yp - 0.01)
    b.box("metal2", w + 0.18, yp - 0.415, w + 0.64, yp - 0.095)
    b.center("via2", w + 0.37, yp - 0.255, 0.19, 0.19)
    b.center("via1", -0.37, yn + 0.255, 0.19, 0.19)
    b.center("via1", w + 0.37, yp - 0.255, 0.19, 0.19)
    return yp - 0.40
