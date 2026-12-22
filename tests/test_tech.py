# SPDX-License-Identifier: Apache-2.0
from pathlib import Path

import pytest

from conftest import make_rom
from romgen import build, tech
from romgen.__main__ import main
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


def test_version_is_the_same_everywhere():
    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert f'\nversion = "{build.VERSION}"\n' in text


def test_missing_tool_is_an_error(tmp_path, monkeypatch, capsys):
    folder = make_rom(tmp_path / "a", "ihp-sg13g2")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main(["build", str(folder / "rom.yaml")]) == 1
    assert "[ERROR] yosys not found" in capsys.readouterr().err
