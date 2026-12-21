# SPDX-License-Identifier: Apache-2.0
"""Thin drawing layer over klayout.db, in um on a 5 nm grid."""

import klayout.db as kdb

GRID = 5  # nm


def nm(um: float) -> int:
    value = round(um * 1000)
    if value % GRID or abs(um * 1000 - value) > 1e-3:
        raise ValueError(f"{um} um is off the {GRID} nm grid")
    return value


class Cell:
    def __init__(self, layout: kdb.Layout, tech, name: str):
        self.layout, self.tech = layout, tech
        self.cell = layout.create_cell(name)

    def _layer(self, name: str) -> int:
        return self.layout.layer(*self.tech.layers[name])

    def box(self, layer, x0, y0, x1, y1):
        self.cell.shapes(self._layer(layer)).insert(kdb.Box(nm(x0), nm(y0), nm(x1), nm(y1)))

    def center(self, layer, x, y, w, h):
        self.box(layer, x - w / 2, y - h / 2, x + w / 2, y + h / 2)

    def pin(self, metal, name, x, y, size=0.16):
        self.center(f"{metal}_pin", x, y, size, size)
        self.cell.shapes(self._layer(f"{metal}_label")).insert(kdb.Text(name, nm(x), nm(y)))

    def place(self, child: "Cell", x=0.0, y=0.0, flip=False, nx=1, ny=1, dx=0.0, dy=0.0):
        trans = kdb.Trans(kdb.Trans.M0 if flip else kdb.Trans.R0, nm(x), nm(y))
        self.cell.insert(kdb.CellInstArray(
            child.cell.cell_index(), trans, kdb.Vector(nm(dx), 0), kdb.Vector(0, nm(dy)), nx, ny))
