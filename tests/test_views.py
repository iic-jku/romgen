# SPDX-License-Identifier: Apache-2.0
"""The views load without a warning in the tools that read them."""

import json
import re
import subprocess

import pytest

from romgen import tech


def quiet(command, cwd):
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=300)
    text = done.stdout + done.stderr
    assert done.returncode == 0 and not re.search(r"warning|error", text, re.I), text


def test_openroad_reads_lef_and_liberty(macro, tmp_path):
    folder, manifest = macro
    out, pdk = folder / "out", tech.load(manifest["pdk"])
    lef = pdk.cells / "lef" / f"{pdk.cell_prefix}_tech.lef"
    libs = "\n".join(f"read_liberty {f}" for f in sorted((out / "lib").glob("*.lib")))
    (tmp_path / "a.tcl").write_text(f"read_lef {lef}\nread_lef {out}/lef/rom.lef\n{libs}\nexit\n", encoding="utf-8")
    quiet(["openroad", "-exit", "-no_splash", "a.tcl"], tmp_path)


def test_sta_and_verilog_tools(macro, tmp_path):
    out = macro[0] / "out"
    (tmp_path / "a.tcl").write_text(
        f"read_liberty {out}/lib/rom_slow_1p08V_125C.lib\nread_verilog {out}/verilog/rom_bb.v\nexit\n", encoding="utf-8")
    quiet(["sta", "-exit", "-no_splash", "a.tcl"], tmp_path)
    quiet(["yosys", "-q", "-p", f"read_verilog {out}/verilog/rom_bb.v"], tmp_path)
    quiet(["iverilog", "-g2012", "-gspecify", "-Wall", "-o", "a", f"{out}/verilog/rom.v"], tmp_path)
    quiet(["verilator", "--lint-only", "--quiet", "--timing", "-Wno-SPECIFYIGN", f"{out}/verilog/rom.v"], tmp_path)


def test_timing_is_ordered(macro):
    timing = macro[1]["timing_ns"]
    slow, typ, fast = (timing[c] for c in ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C"))
    for key in ("clock_to_output", "min_period"):
        assert slow[key] > typ[key] > fast[key] > 0
    for margins in macro[1]["margins_ns"].values():
        assert min(margins.values()) > 0


def test_manifest_lists_every_view(macro):
    folder, manifest = macro
    assert json.loads((folder / "out" / "manifest.json").read_text(encoding="utf-8")) == manifest
    assert len(manifest["files"]) == 10 and all(manifest["checks"].values())
    assert not (folder / "out" / "FAILED").exists()


def test_build_is_reproducible(macro, tmp_path, monkeypatch):
    """Also with relative paths."""
    from romgen import build
    from conftest import make_rom
    folder, manifest = macro
    again = make_rom(tmp_path / "a", manifest["pdk"])
    (again / "out" / "gds").mkdir(parents=True)
    (again / "out" / "gds" / "older.gds").touch()  # views of another ROM are not part of the manifest
    monkeypatch.chdir(again)
    result = build.build("rom.yaml", "out", signoff=False, corners=("typ_1p20V_25C",), check=False)
    assert "gds/older.gds" not in result["files"]
    same = [f for f in result["files"] if not f.startswith("librelane")]
    assert {f: result["files"][f] for f in same} == {f: manifest["files"][f] for f in same}


@pytest.mark.parametrize("argument", ["", "words: 5"])
def test_command_line_reports_errors(tmp_path, argument, capsys):
    from romgen.__main__ import main
    (tmp_path / "a.yaml").write_text(argument, encoding="utf-8")
    assert main(["build", str(tmp_path / "a.yaml")]) == 1
    assert "[ERROR]" in capsys.readouterr().err


def test_wire_loads_reach_static_timing():
    """OpenSTA skips nets of an incomplete SPEF file without an error."""
    from romgen.pnr import flow
    good = "Found 0 unannotated drivers.\nFound 0 partially unannotated drivers.\n"
    assert flow.annotated(good)
    assert not flow.annotated(good.replace("Found 0 partially", "Found 3 partially"))
    assert not flow.annotated("")
