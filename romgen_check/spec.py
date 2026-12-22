# SPDX-License-Identifier: Apache-2.0
"""docs/bit-map.md and the input file, implemented apart from the generator.

Nothing in this package imports `romgen`.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

LAYERS = {"activ": (1, 0), "gatpoly": (5, 0), "cont": (6, 0), "metal1": (8, 0), "via1": (19, 0), "metal2": (10, 0),
          "via2": (29, 0), "metal3": (30, 0), "via3": (49, 0), "metal4": (50, 0), "psd": (14, 0), "nwell": (31, 0),
          "boundary": (189, 4)}
TEXT_LAYERS = {(8, 25), (10, 25), (30, 25), (50, 25), (63, 0)}
PREFIX = {"ihp-sg13g2": "sg13g2", "ihp-sg13cmos5l": "sg13cmos5l"}
CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")


@dataclass(frozen=True)
class Rom:
    name: str
    pdk: str
    words: int
    bits: int
    content: tuple      # one integer per word
    digest: str

    @property
    def address_bits(self):
        n = 0
        while 2 ** n < self.words:
            n += 1
        return n

    def value(self, address):
        return self.content[address] if address < self.words else 0


def load(config_path) -> Rom:
    path = Path(config_path)
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw = (path.parent / cfg["content"]).read_bytes()
    words, bits = cfg["words"], cfg["bits"]
    step = -(-bits // 8)
    little = cfg.get("byte_order", "little") == "little"
    # A file that does not fit is an error here too, the checks below would only see a part of it.
    if len(raw) > step * words or len(raw) % step:
        raise ValueError(f"{cfg['content']} has {len(raw)} bytes, the ROM holds {words} words of {step} bytes")
    content = []
    for address in range(words):
        chunk = raw[address * step:(address + 1) * step]
        if not chunk:
            content.append(cfg.get("fill", 0))
            continue
        value = 0
        for byte in reversed(chunk) if little else chunk:
            value = value * 256 + byte
        if value >= 2 ** bits:
            raise ValueError(f"word {address} is {value:#x}, wider than {bits} bits")
        content.append(value)
    # The hash covers the shape and the words as little-endian bytes.
    head = json.dumps({"bits": bits, "name": cfg["name"], "pdk": cfg["pdk"], "words": words})
    h = hashlib.sha256(head.encode() + b"\n")
    for value in content:
        h.update(bytes(value >> 8 * i & 255 for i in range(step)))
    return Rom(cfg["name"], cfg["pdk"], words, bits, tuple(content), h.hexdigest())


@dataclass(frozen=True)
class Map:
    """Physical position of every bit for a given column mux."""
    rom: Rom
    mux: int

    @property
    def data_rows(self):
        return -(-self.rom.words // self.mux)

    @property
    def rows(self):
        rows = self.data_rows
        if rows & (rows - 1):
            rows += 1
        return rows + rows % 2

    @property
    def columns(self):
        return (self.rom.bits + 1) * self.mux

    def stored(self, row, column):
        """Bit in the array as documented, replica group and unused rows included."""
        bit, select = divmod(column, self.mux)
        if bit == self.rom.bits:
            return 1
        address = row * self.mux + select
        return self.rom.value(address) >> bit & 1

    def contact(self, row, column):
        """Center of the drain contact in nm, in the frame of the core cell."""
        x = 960 * (column // 16 + 1) + 470 * column + 235
        strip = 1410 * (row // 2 + 1)
        return x, strip + (470 if row % 2 == 0 else -470)
