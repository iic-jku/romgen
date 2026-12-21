# SPDX-License-Identifier: Apache-2.0
import conftest
import pytest
from conftest import content, write
from test_array import signoff

from romgen import verify


@pytest.mark.parametrize("mux", [4, 8, 16, 32])
def test_columns(tmp_path, pdk, mux):
    signoff(tmp_path, pdk, *write(tmp_path, pdk, content("random", 4, 32), mux=mux))


def test_all_leaf_blocks_64x64(tmp_path, pdk):
    signoff(tmp_path, pdk, *write(tmp_path, pdk, content("random", 64, 64), drivers=True, mux=8))


def test_mux_must_divide_columns(tmp_path, pdk):
    with pytest.raises(ValueError, match="mux"):
        write(tmp_path, pdk, content("zero", 4, 10), mux=4)


def test_lvs_catches_an_open_driver_supply(tmp_path, pdk, monkeypatch):
    real = conftest.add_columns
    monkeypatch.setattr(conftest, "add_columns", lambda a, m, s, drivers: real(a, m, s, False))
    gds, cdl = write(tmp_path, pdk, content("random", 8, 16), drivers=True, mux=4)
    assert not verify.lvs(pdk, gds, cdl, "rom_array", tmp_path / "lvs").ok
