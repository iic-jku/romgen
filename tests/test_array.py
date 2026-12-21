# SPDX-License-Identifier: Apache-2.0
import klayout.db as kdb
import pytest
from conftest import content, write

from romgen import verify

TOP = "rom_array"


def signoff(tmp_path, pdk, gds, cdl):
    drc = verify.drc(pdk, gds, TOP, tmp_path / "drc")
    assert drc.ok, f"{drc.rules} {drc.log}"
    lvs = verify.lvs(pdk, gds, cdl, TOP, tmp_path / "lvs")
    assert lvs.ok, lvs.log


@pytest.mark.parametrize("kind", ["random", "zero", "one"])
def test_small_array(tmp_path, pdk, kind):
    signoff(tmp_path, pdk, *write(tmp_path, pdk, content(kind, 8, 12), 8))


def test_columns_not_divisible_by_strap_spacing(tmp_path, pdk):
    signoff(tmp_path, pdk, *write(tmp_path, pdk, content("random", 4, 5), 4))


@pytest.mark.parametrize("drivers", [False, True])
def test_64x64(tmp_path, pdk, drivers):
    signoff(tmp_path, pdk, *write(tmp_path, pdk, content("random", 64, 64), drivers=drivers))


def test_lvs_catches_one_wrong_bit(tmp_path, pdk):
    bits = content("random", 8, 12)
    wrong = [list(r) for r in bits]
    wrong[3][5] ^= 1
    gds, cdl = write(tmp_path, pdk, bits, 8, cdl_bits=wrong)
    assert not verify.lvs(pdk, gds, cdl, TOP, tmp_path / "lvs").ok


def test_drc_catches_a_violation(tmp_path, pdk):
    gds, _ = write(tmp_path, pdk, content("zero", 4, 4))
    layout = kdb.Layout()
    layout.read(str(gds))
    layout.top_cell().shapes(layout.layer(*pdk.layers["metal1"])).insert(kdb.Box(0, -5000, 100, -4000))
    layout.write(str(gds))
    drc = verify.drc(pdk, gds, TOP, tmp_path / "drc")
    assert not drc.ok and "M1.a" in drc.rules


def test_content_changes_cont_only(tmp_path, pdk):
    regions = []
    for kind in ("zero", "one"):
        path = tmp_path / kind
        path.mkdir()
        layout = kdb.Layout()
        layout.read(str(write(path, pdk, content(kind, 8, 12), 8)[0]))
        regions.append({(i.layer, i.datatype): kdb.Region(layout.top_cell().begin_shapes_rec(layout.layer(i))).merged()
                        for i in layout.layer_infos()})
    assert regions[0].keys() == regions[1].keys()
    assert {k for k in regions[0] if regions[0][k] ^ regions[1][k]} == {pdk.layers["cont"]}


def test_odd_rows_are_rejected(tmp_path, pdk):
    with pytest.raises(ValueError, match="even"):
        write(tmp_path, pdk, content("zero", 3, 4))
