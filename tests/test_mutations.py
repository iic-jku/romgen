# SPDX-License-Identifier: Apache-2.0
"""Every kind of damage to a view must fail exactly the checks that look at it."""

import re
import shutil

import klayout.db as kdb
import numpy as np
import pytest

from conftest import make_rom
from romgen_check import __main__ as checker
from romgen_check import evaluate, layout as check_layout
from romgen_check import spec


@pytest.fixture
def copy(macro, tmp_path):
    folder, _ = macro
    shutil.copytree(folder, tmp_path / "m")
    return tmp_path / "m"


def failing(folder):
    out, bad = folder / "out", set()
    for name, function in checker._checks(spec.load(folder / "rom.yaml"), out):
        try:
            errors = function()
        except Exception as err:
            errors = [err]
        if errors:
            bad.add(name)
    return bad


def edit_text(path, pattern, new):
    text, count = re.subn(pattern, new, path.read_text(encoding="utf-8"), count=1, flags=re.S | re.M)
    assert count == 1, f"{pattern} not in {path}"
    path.write_text(text, encoding="utf-8")


def edit_gds(folder, change):
    path = folder / "out" / "gds" / "rom.gds"
    layout = kdb.Layout()
    layout.read(str(path))
    core = layout.cell("rom_core")
    core.flatten(-1, True)
    change(layout, core)
    layout.write(str(path))


def drain(folder, row, column):
    rom = spec.load(folder / "rom.yaml")
    gds = check_layout.read(folder / "out" / "gds" / "rom.gds")
    m = spec.Map(rom, check_layout.find_mux(gds, rom))
    return m.contact(row, column), m


def contact_at(layout, core, center):
    shapes = core.shapes(layout.layer(6, 0))
    return [s for s in shapes.each_touching(kdb.Box(center[0] - 1, center[1] - 1, center[0] + 1, center[1] + 1))]


GEOMETRY, READ = "GDS contacts and transistors", "GDS read of every address"


def test_clean_build_passes(copy):
    assert failing(copy) == set()
    assert checker.main(["macro", str(copy / "rom.yaml"), str(copy / "out")]) == 0


def find(folder, value):
    """A data cell with this stored value."""
    _, m = drain(folder, 0, 0)
    return next((r, c) for r in range(2, m.data_rows - 2) for c in range(m.columns - m.mux) if m.stored(r, c) == value)


def test_missing_contact(copy):
    center, _ = drain(copy, *find(copy, 1))

    def change(layout, core):
        for shape in contact_at(layout, core, center):
            shape.delete()
    edit_gds(copy, change)
    assert failing(copy) == {GEOMETRY, READ}
    assert checker.main(["macro", str(copy / "rom.yaml"), str(copy / "out")]) == 1


def test_extra_contact(copy):
    (x, y), _ = drain(copy, *find(copy, 0))
    edit_gds(copy, lambda layout, core: core.shapes(layout.layer(6, 0)).insert(kdb.Box(x - 80, y - 80, x + 80, y + 80)))
    assert failing(copy) == {GEOMETRY, READ}


def test_extra_contact_beside_the_grid(copy):
    """The chip check has the geometry only."""
    (x, y), _ = drain(copy, *find(copy, 0))
    edit_gds(copy, lambda layout, core: core.shapes(layout.layer(6, 0)).insert(kdb.Box(x - 70, y - 80, x + 90, y + 80)))
    assert GEOMETRY in failing(copy)
    assert checker.main(["chip", str(copy / "rom.yaml"), str(copy / "out" / "gds" / "rom.gds")]) == 1


def test_contact_off_grid(copy):
    center, _ = drain(copy, *find(copy, 1))

    def change(layout, core):
        for shape in contact_at(layout, core, center):
            shape.transform(kdb.Trans(20, 0))
    edit_gds(copy, change)
    assert GEOMETRY in failing(copy)


def test_missing_replica_contact(copy):
    _, m = drain(copy, 0, 0)
    center = m.contact(3, m.columns - 1)

    def change(layout, core):
        for shape in contact_at(layout, core, center):
            shape.delete()
    edit_gds(copy, change)
    assert GEOMETRY in failing(copy)


def test_swapped_address_labels_in_gds(copy):
    def change(layout, core):
        shapes = layout.cell("rom").shapes(layout.layer(10, 25))
        for shape in [s for s in shapes.each() if s.is_text()]:
            swap = {"A_ADDR[0]": "A_ADDR[3]", "A_ADDR[3]": "A_ADDR[0]"}
            if shape.text_string in swap:
                shape.text_string = swap[shape.text_string]
    edit_gds(copy, change)
    assert failing(copy) == {READ, "LEF against GDS"}


def test_cut_wordline_in_gds(copy):
    """Both vias between a wordline driver and its row. The geometry of the array stays right."""
    (_, y), _ = drain(copy, 2, 0)

    def change(layout, core):
        vias = [v for v in core.shapes(layout.layer(19, 0)).each_overlapping(kdb.Box(-1100, y - 100, 0, y + 100))]
        assert len(vias) == 2
        for via in vias:
            via.delete()
    edit_gds(copy, change)
    assert failing(copy) == {READ}


def test_replica_is_not_a_constant_data_bit():
    def core(outputs):
        found = object.__new__(evaluate._Core)
        found.outputs = {i: np.array(v) for i, v in enumerate(outputs)}
        return found
    assert not core([[1, 1], [1, 1]]).replica_missing(1)
    assert core([[1, 1], [1, 0]]).replica_missing(1)


@pytest.mark.parametrize("view, check", [("cdl", "CDL"), ("spice", "SPICE")])
def test_swapped_address_in_netlist(copy, view, check):
    path = copy / "out" / view / f"rom.{view}"
    text = path.read_text(encoding="utf-8")
    head, body = text.rsplit(".SUBCKT rom ", 1)
    ports, body = body.split("\n", 1)
    body = body.replace("A_ADDR[0]", "@").replace("A_ADDR[3]", "A_ADDR[0]").replace("@", "A_ADDR[3]")
    path.write_text(f"{head}.SUBCKT rom {ports}\n{body}", encoding="utf-8")
    assert failing(copy) == {f"{check} read of every address"}


def test_flipped_bit_in_verilog(copy):
    path = copy / "out" / "verilog" / "rom.v"
    digit = re.search(r"mem\[7\] = 5'h.(.);", path.read_text(encoding="utf-8"))[1]
    edit_text(path, r"(mem\[7\] = 5'h.).;", rf"\g<1>{int(digit, 16) ^ 1:x};")
    assert failing(copy) == {"Verilog read of every address"}


@pytest.mark.parametrize("pattern, new", [
    (r"SIZE [\d.]+", "SIZE 10.000"),
    (r"PIN A_MEN(.*?)END A_MEN", r"PIN A_MENX\1END A_MENX"),
    (r"(PIN A_CLK.*?RECT )([\d.]+)", r"\g<1>0.000"),
    (r"^    LAYER Metal3 ;.*?(?=^    LAYER)", ""),
    (r"(PIN A_ADDR\[1\]\n    DIRECTION )INPUT", r"\1OUTPUT"),
])
def test_wrong_lef(copy, pattern, new):
    edit_text(copy / "out" / "lef" / "rom.lef", pattern, new)
    bad = failing(copy)
    assert "LEF against GDS" in bad and all(b.startswith(("LEF", "Liberty")) for b in bad)


@pytest.mark.parametrize("pattern, new", [
    (r"bit_width : \d+", "bit_width : 9"),
    (r"area : [\d.]+", "area : 1.0"),
    (r"pin \(A_MEN\)", "pin (A_CSN)"),
    (r"timing_type : rising_edge", "timing_type : falling_edge"),
    (r"(cell_rise.*?values \( \\\n\s*\")[\d.]+", r"\g<1>-1.0"),
])
def test_wrong_liberty(copy, pattern, new):
    edit_text(copy / "out" / "lib" / "rom_typ_1p20V_25C.lib", pattern, new)
    assert failing(copy) == {"Liberty typ_1p20V_25C"}


def test_changed_input_file(copy):
    data = bytearray((copy / "rom.bin").read_bytes())
    data[10] ^= 1
    (copy / "rom.bin").write_bytes(bytes(data))
    bad = failing(copy)
    assert {"content hash in all views", GEOMETRY, READ, "CDL read of every address", "SPICE read of every address",
            "Verilog read of every address"} <= bad


def test_missing_view(copy):
    (copy / "out" / "lib" / "rom_slow_1p08V_125C.lib").unlink()
    assert failing(copy) == {"files"}


def test_chip_layout(copy):
    gds = copy / "out" / "gds" / "rom.gds"
    chip = kdb.Layout()
    chip.read(str(gds))
    top = chip.create_cell("chip")
    top.insert(kdb.DCellInstArray(chip.cell("rom").cell_index(), kdb.DTrans(1, True, 100, 50)))
    chip.write(str(copy / "chip.gds"))
    assert checker.main(["chip", str(copy / "rom.yaml"), str(copy / "chip.gds")]) == 0
    (copy / "rom.bin").write_bytes(bytes(45))
    assert checker.main(["chip", str(copy / "rom.yaml"), str(copy / "chip.gds")]) == 1


def test_new_content_changes_cont_only(macro, tmp_path):
    from romgen import build
    folder, _ = macro
    pdk = spec.load(folder / "rom.yaml").pdk
    other = make_rom(tmp_path / "n", pdk, seed=99)
    build.build(other / "rom.yaml", other / "out", signoff=False, corners=("typ_1p20V_25C",), check=False)
    old, new = folder / "out" / "gds" / "rom.gds", other / "out" / "gds" / "rom.gds"
    assert check_layout.compare_cont_only(old, new) == []
    assert checker.main(["cont-only", str(old), str(new)]) == 0
    layout = kdb.Layout()
    layout.read(str(new))
    layout.cell("rom").shapes(layout.layer(30, 0)).insert(kdb.Box(0, 0, 300, 300))
    layout.write(str(tmp_path / "x.gds"))
    assert len(check_layout.compare_cont_only(old, tmp_path / "x.gds")) == 1
