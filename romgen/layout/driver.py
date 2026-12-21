# SPDX-License-Identifier: Apache-2.0
"""Wordline driver: one inverter per row, two rows per 1.41 um pair.

Same topology as the bit pair with wide devices. The left end is a strap that
takes the input from Metal2 to poly and ties strip and N-well to VDD. The
right end abuts a strap of the bit array, which supplies the NMOS ground.
"""

from .array import (DRAIN_Y, PAIR, STITCH_X, STRAP, VSS_X, WL_HI, WL_LO, _span, row_y)
from .draw import Cell

P0, P1 = 1.065, 2.565       # PMOS width span, W = 1.5
N0, N1 = 3.19, 3.97         # NMOS width span, W = 0.78
WIDTH = 4.33                # leaves 0.18 between driver poly and wordline poly
WP, WN = P1 - P0, N1 - N0


def _tie_x():
    return VSS_X - 0.13, VSS_X + 0.13


def driver_pair(layout, tech) -> Cell:
    c = Cell(layout, tech, "rom_wldrv_pair")
    half = PAIR / 2
    c.box("nwell", -0.07, -half, P1 + 0.31, half)
    c.box("psd", 0.06, -0.31, P1 + 0.30, 0.31)
    c.box("psd", 0.54, -half, P1 + 0.30, half)
    c.box("activ", VSS_X - 0.13, -0.08, P1, 0.08)
    c.box("activ", N0, -0.08, WIDTH, 0.08)
    c.center("activ", VSS_X, 0, 0.26, 0.26)
    c.center("cont", VSS_X, 0, 0.16, 0.16)
    c.box("metal1", VSS_X - 0.08, -half, VSS_X + 0.08, half)
    for x0, x1 in ((P0, P1), (N0, N1)):
        c.box("activ", x0, -0.60, x1, 0.60)
    for s in (1, -1):
        lo, hi = _span(s * half, s * (half - 0.235))
        c.box("activ", _tie_x()[0], lo, _tie_x()[1], hi)
        lo, hi = _span(s * half, s * (half - 0.08))
        c.box("cont", VSS_X - 0.08, lo, VSS_X + 0.08, hi)
        # Input: Metal2, stitch, then one poly gate for both devices.
        lo, hi = _span(s * 0.115, s * 0.315)
        c.box("metal2", 0, lo, STITCH_X + 0.15, hi)
        lo, hi = _span(s * 0.115, s * 0.40)
        c.box("metal2", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
        lo, hi = _span(s * 0.15, s * 0.45)
        c.box("gatpoly", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
        c.box("metal1", STITCH_X - 0.15, lo, STITCH_X + 0.15, hi)
        c.center("cont", STITCH_X, s * 0.30, 0.16, 0.16)
        c.center("via1", STITCH_X, s * 0.30, 0.19, 0.19)
        lo, hi = _span(s * WL_LO, s * WL_HI)
        c.box("gatpoly", STITCH_X, lo, N1 + 0.18, hi)
        # Output: drains joined in Metal1, two vias to the wordline strap.
        lo, hi = _span(s * 0.39, s * 0.55)
        c.box("metal1", P0 + 0.10, lo, N1 - 0.05, hi)
        for x0, x1 in ((P0 + 0.10, P1), (N0, N1)):
            x = x0 + 0.13
            while x <= x1 - 0.13 + 1e-9:
                c.center("cont", round(x, 3), s * DRAIN_Y, 0.16, 0.16)
                x += 0.36
        for x in (3.42, 3.83):
            c.center("via1", x, s * DRAIN_Y, 0.19, 0.19)
        lo, hi = _span(s * 0.365, s * 0.575)
        c.box("metal1", 3.265, lo, 3.985, hi)
        lo, hi = _span(s * 0.115, s * 0.575)
        c.box("metal2", 3.265, lo, 3.985, hi)
        lo, hi = _span(s * 0.115, s * 0.315)
        c.box("metal2", 3.265, lo, WIDTH, hi)
    return c


def add_drivers(top: Cell, rows: int, pins=True):
    """Place drivers for all rows left of the array, with well and tie ends."""
    pair = driver_pair(top.layout, top.tech)
    x = -WIDTH
    top.place(pair, x, PAIR, ny=rows // 2, dy=PAIR)
    ends = ((row_y(0) - PAIR / 2, -1), (row_y(rows - 1) + PAIR / 2, 1))
    for edge, s in ends:
        lo, hi = _span(edge, edge + s * 0.235)
        top.box("activ", x + _tie_x()[0], lo, x + _tie_x()[1], hi)
        lo, hi = _span(edge, edge + s * 0.08)
        top.box("cont", x + VSS_X - 0.08, lo, x + VSS_X + 0.08, hi)
        lo, hi = _span(edge, edge + s * 0.13)
        top.box("metal1", x + VSS_X - 0.08, lo, x + VSS_X + 0.08, hi)
        lo, hi = _span(edge, edge + s * 0.545)
        top.box("nwell", x - 0.07, lo, x + P1 + 0.31, hi)
        lo, hi = _span(edge, edge + s * 0.075)
        top.box("psd", x + 0.54, lo, x + P1 + 0.30, hi)
    top.pin("metal1", "VDD", x + VSS_X, row_y(0))
    for r in range(rows if pins else 0):
        top.pin("metal2", f"IN{r}", x + 0.1, row_y(r) + (0.215 if r % 2 == 0 else -0.215))
    top.box("digibnd", x - 0.5, row_y(0) - PAIR - 2, 0, row_y(rows - 1) + PAIR + 2)
