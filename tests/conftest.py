# SPDX-License-Identifier: Apache-2.0
import random

import klayout.db as kdb
import pytest

from romgen import netlist, tech
from romgen.layout.array import build_array
from romgen.layout.columns import add_columns
from romgen.layout.driver import add_drivers


@pytest.fixture(params=tech.available())
def pdk(request):
    return tech.load(request.param)


def content(kind, rows, cols):
    rng = random.Random(7)
    return [[{"zero": 0, "one": 1}.get(kind, rng.getrandbits(1)) for _ in range(cols)]
            for _ in range(rows)]


def write(path, pdk, bits, strap_every=16, drivers=False, cdl_bits=None, mux=0):
    layout = kdb.Layout()
    layout.dbu = 0.001
    array = build_array(layout, pdk, bits, strap_every, wl_pins=not drivers, columns=bool(mux))
    if drivers:
        add_drivers(array.cell, len(bits))
    if mux:
        add_columns(array, mux, strap_every, drivers)
    gds, cdl = path / "a.gds", path / "a.cdl"
    layout.write(str(gds))
    cdl.write_text(netlist.array_cdl(pdk, cdl_bits or bits, drivers=drivers, mux=mux), encoding="utf-8")
    return gds, cdl


@pytest.fixture(scope="session", params=tech.available())
def macro(request, tmp_path_factory):
    """Configuration and output of a finished small build with an odd word count."""
    from romgen import build
    folder = tmp_path_factory.mktemp(request.param.replace("-", "_"))
    return make_rom(folder, request.param), build.build(folder / "rom.yaml", folder / "out", signoff=False)


def make_rom(folder, pdk, words=50, bits=5, seed=3, name="rom", stored=45):
    """Writes rom.yaml and rom.bin, returns the folder."""
    rng = random.Random(seed)
    size = (bits + 7) // 8
    folder.mkdir(exist_ok=True)
    (folder / "rom.bin").write_bytes(b"".join(rng.getrandbits(bits).to_bytes(size, "little") for _ in range(stored)))
    (folder / "rom.yaml").write_text(
        f"name: {name}\npdk: {pdk}\ncontent: rom.bin\nwords: {words}\nbits: {bits}\n", encoding="utf-8")
    return folder
