# SPDX-License-Identifier: Apache-2.0
import pytest

from romgen import tech
from romgen.layout.draw import nm


def test_both_pdks_load():
    assert tech.available() == ["ihp-sg13cmos5l", "ihp-sg13g2"]


def test_runners_exist(pdk):
    assert (pdk.root / pdk.drc_runner).is_file()
    assert (pdk.root / pdk.lvs_runner).is_file()
    assert (pdk.root / pdk.lvs_deck).is_file()


def test_unknown_pdk():
    with pytest.raises(ValueError, match="unknown PDK"):
        tech.load("sky130A")


def test_off_grid_is_rejected():
    with pytest.raises(ValueError, match="grid"):
        nm(0.133)
