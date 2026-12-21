# SPDX-License-Identifier: Apache-2.0
"""Contact-programmed NOR array.

The bit pair holds two rows mirrored at a shared Activ ground strip (y = 0).
Row 2p is the upper row of pair p, row 2p+1 the lower one.
"""

from dataclasses import dataclass

import klayout.db as kdb

from .draw import Cell

COL = 0.47          # column pitch
PAIR = 1.41         # height of a row pair
STRAP = 0.96        # width of a strap column
WL_LO, WL_HI = 0.15, 0.28          # poly wordline, distance from the strip
DRAIN_Y = 0.47                     # center of the drain contact
VSS_X, STITCH_X = 0.37, 0.78       # strap: ground line, wordline stitch


@dataclass
class Cells:
    pair: Cell
    contact: Cell
    strap: Cell
    strap_dummy: Cell


def leaf_cells(layout: kdb.Layout, tech) -> Cells:
    pair = Cell(layout, tech, "rom_pair")
    pair.box("activ", 0, -0.08, COL, 0.08)
    pair.box("activ", 0.105, -0.60, 0.365, 0.60)
    pair.box("metal1", 0.155, -PAIR / 2, 0.315, PAIR / 2)
    _wordlines(pair, COL)

    contact = Cell(layout, tech, "rom_contact")
    contact.center("cont", 0, 0, 0.16, 0.16)

    strap = _strap(layout, tech, "rom_strap")
    dummy = _strap(layout, tech, "rom_strap_dummy")
    for s in (1, -1):  # dummy wordlines are tied to the ground line
        y0, y1 = sorted((s * 0.15, s * 0.45))
        dummy.box("metal1", VSS_X, y0, STITCH_X, y1)
    return Cells(pair, contact, strap, dummy)


def _wordlines(cell: Cell, width: float, poly=True):
    for s in (1, -1):
        if poly:
            y0, y1 = sorted((s * WL_LO, s * WL_HI))
            cell.box("gatpoly", 0, y0, width, y1)
        y0, y1 = sorted((s * 0.115, s * 0.315))
        cell.box("metal2", 0, y0, width, y1)


def _strap(layout, tech, name) -> Cell:
    c = Cell(layout, tech, name)
    c.box("activ", 0, -0.08, STRAP, 0.08)
    _wordlines(c, STRAP, poly=False)
    # Ground line: strip contact at y = 0, half of a substrate tie at each end.
    c.box("metal1", VSS_X - 0.08, -PAIR / 2, VSS_X + 0.08, PAIR / 2)
    c.center("cont", VSS_X, 0, 0.16, 0.16)
    c.center("activ", VSS_X, 0, 0.26, 0.26)
    for s in (1, -1):
        edge = s * PAIR / 2
        lo, hi = _span(edge, edge - s * 0.235)
        c.box("activ", VSS_X - 0.13, lo, VSS_X + 0.13, hi)
        # The wordline steps out by 0.05 to clear the ground contact.
        lo, hi = _span(s * WL_LO, s * WL_HI)
        c.box("gatpoly", 0, lo, VSS_X - 0.20, hi)
        c.box("gatpoly", VSS_X + 0.20, lo, STRAP, hi)
        lo, hi = _span(s * (WL_LO + 0.05), s * (WL_HI + 0.05))
        c.box("gatpoly", VSS_X - 0.33, lo, VSS_X + 0.33, hi)
        lo, hi = _span(edge, edge - s * 0.35)
        c.box("psd", VSS_X - 0.18, lo, VSS_X + 0.18, hi)
        lo, hi = _span(edge, edge - s * 0.08)
        c.box("cont", VSS_X - 0.08, lo, VSS_X + 0.08, hi)
        # Wordline stitch: poly, Metal1 and Metal2 grow away from the strip.
        lo, hi = _span(s * 0.15, s * 0.45)
        c.box("gatpoly", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
        c.box("metal1", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
        c.center("cont", STITCH_X, s * 0.30, 0.16, 0.16)
        c.center("via1", STITCH_X, s * 0.30, 0.19, 0.19)
        lo, hi = _span(s * 0.115, s * 0.40)
        c.box("metal2", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
    return c


def _span(a, b):
    return (min(a, b), max(a, b))


@dataclass
class Array:
    cell: Cell
    width: float
    height: float
    rows: int
    cols: int


def column_x(col: int, strap_every: int) -> float:
    """Left edge of a bit column."""
    return STRAP * (col // strap_every + 1) + COL * col


def row_y(row: int) -> float:
    """Ground strip of the pair that holds a row. Pair 0 is the lower dummy."""
    return PAIR * (row // 2 + 1)


def build_array(layout, tech, bits, strap_every=16, name="rom_array", wl_pins=True, columns=False) -> Array:
    rows, cols = len(bits), len(bits[0])
    if rows % 2:
        raise ValueError("the array needs an even number of rows")
    if any(len(r) != cols for r in bits):
        raise ValueError("all rows need the same number of columns")
    lc = leaf_cells(layout, tech)
    top = Cell(layout, tech, name)
    pairs = rows // 2 + 2
    straps = [STRAP * i + COL * min(i * strap_every, cols)
              for i in range((cols + strap_every - 1) // strap_every + 1)]
    for x in straps:
        top.place(lc.strap, x, PAIR, ny=pairs - 2, dy=PAIR)
        top.place(lc.strap_dummy, x, 0)
        top.place(lc.strap_dummy, x, PAIR * (pairs - 1))
    for first in range(0, cols, strap_every):
        n = min(strap_every, cols - first)
        top.place(lc.pair, column_x(first, strap_every), 0, nx=n, ny=pairs, dx=COL, dy=PAIR)
    for r, row in enumerate(bits):
        s = 1 if r % 2 == 0 else -1
        for c, bit in enumerate(row):
            if bit:
                top.place(lc.contact, column_x(c, strap_every) + COL / 2, row_y(r) + s * DRAIN_Y)
    if not any(map(any, bits)):  # an unplaced cell would be a second top cell
        layout.delete_cell(lc.contact.cell.cell_index())
    width = straps[-1] + STRAP
    y0, y1 = -PAIR / 2, PAIR * pairs - PAIR / 2
    for c in range(0 if columns else cols):
        top.pin("metal1", f"BL{c}", column_x(c, strap_every) + COL / 2, y0 + 0.08)
    for r in range(rows if wl_pins else 0):
        top.pin("metal2", f"WL{r}", 0.1, row_y(r) + (0.215 if r % 2 == 0 else -0.215))
    # Ground rail and the outer half of the substrate ties at both ends.
    for edge, s in ((y0, -1), (y1, 1)):
        for x in straps:
            lo, hi = _span(edge, edge + s * 0.235)
            top.box("activ", x + VSS_X - 0.13, lo, x + VSS_X + 0.13, hi)
            lo, hi = _span(edge, edge + s * 0.35)
            top.box("psd", x + VSS_X - 0.18, lo, x + VSS_X + 0.18, hi)
            lo, hi = _span(edge, edge + s * 0.08)
            top.box("cont", x + VSS_X - 0.08, lo, x + VSS_X + 0.08, hi)
            if columns and s < 0:  # bitlines leave here, so no ground rail
                top.box("metal1", x + VSS_X - 0.08, edge - 0.235, x + VSS_X + 0.08, edge)
                continue
            lo, hi = _span(edge, edge + s * 0.60)
            top.box("metal1", x + VSS_X - 0.08, lo, x + VSS_X + 0.08, hi)
        if columns and s < 0:
            continue
        lo, hi = _span(edge + s * 0.33, edge + s * 0.60)
        top.box("metal1", 0, lo, width, hi)
    top.pin("metal1", "VSS", 0.2, y1 + 0.45)
    top.box("digibnd", -0.5, y0 - 1, width + 0.5, y1 + 1)
    return Array(top, width, y1 - y0, rows, cols)
