# SPDX-License-Identifier: Apache-2.0
"""Shape of the array and the map from address and bit to row and column.

See docs/bit-map.md. The checker implements the same document on its own.
"""

from dataclasses import dataclass

from .config import ConfigError
from .layout.array import COL, PAIR, STRAP
from .layout.columns import MUX_ROW
from .layout.driver import WIDTH as DRIVER_WIDTH

MUXES = (4, 8, 16, 32)
MAX_ROWS, MAX_COLS = 256, 512


@dataclass(frozen=True)
class Plan:
    words: int
    bits: int
    mux: int
    address_bits: int
    row_bits: int
    data_rows: int      # rows that hold words
    rows: int           # physical rows, even
    spare_row: int | None  # selected for addresses without a data row, reads 0

    @property
    def select_bits(self):
        return self.address_bits - self.row_bits

    @property
    def cols(self):     # the last group is the replica
        return (self.bits + 1) * self.mux


def shape(words: int, bits: int, mux: int) -> Plan:
    select_bits = mux.bit_length() - 1
    address_bits = (words - 1).bit_length()
    row_bits = address_bits - select_bits
    data_rows = -(-words // mux)
    if row_bits < 2:
        raise ConfigError(f"mux {mux} leaves fewer than 3 rows for {words} words")
    if data_rows > MAX_ROWS or bits * mux > MAX_COLS:
        raise ConfigError(f"{words} words of {bits} bits with mux {mux} need {data_rows} rows and {bits * mux} "
                          f"columns, the limits are {MAX_ROWS} and {MAX_COLS}")
    full = data_rows == 1 << row_bits
    rows = data_rows if full else data_rows + 1
    return Plan(words, bits, mux, address_bits, row_bits, data_rows, rows + rows % 2,
                None if full else data_rows)


def area(p: Plan) -> float:
    """Estimate for choosing the mux, in um^2."""
    strip = 40 * p.bits + 45 * p.address_bits + 700
    core_w = p.cols * COL + (p.cols / 16 + 1) * STRAP + DRIVER_WIDTH + 1.5
    core_h = (p.rows / 2 + 2) * PAIR + 7.5 + p.mux * MUX_ROW
    left = 9 * p.rows / 0.7 / core_h + 2
    return (core_w + left) * (core_h + strip / 0.7 / (core_w + left))


def choose(words: int, bits: int, mux: int | None = None) -> Plan:
    if mux is not None:
        if type(mux) is not int or mux not in MUXES:
            raise ConfigError(f"mux is {mux!r}, allowed is {', '.join(map(str, MUXES))}")
        return shape(words, bits, mux)
    plans = []
    for m in MUXES:
        try:
            plans.append(shape(words, bits, m))
        except ConfigError:
            pass
    if not plans:
        raise ConfigError(f"{words} words of {bits} bits do not fit into {MAX_ROWS} rows and {MAX_COLS} columns")
    return min(plans, key=area)


def array_bits(p: Plan, words: list[int]) -> list[list[int]]:
    """Drain contacts of the array, rows of columns, with the replica group."""
    grid = [[0] * (p.bits * p.mux) + [1] * p.mux for _ in range(p.rows)]
    for address, word in enumerate(words):
        row, select = divmod(address, p.mux)
        for bit in range(p.bits):
            grid[row][bit * p.mux + select] = word >> bit & 1
    return grid
