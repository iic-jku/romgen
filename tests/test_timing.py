# SPDX-License-Identifier: Apache-2.0
import re
import subprocess
import sys
from pathlib import Path

import pytest

from romgen import periphery, plan, tech
from romgen.char import cells, vacask

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("corner", ["slow_1p08V_125C", "fast_1p32V_m40C"])
def test_liberty_matches_the_extracted_macro(macro, corner):
    """All wiring from the layout, every read at the minimum period, delays within 5 %."""
    folder = macro[0]
    done = subprocess.run([sys.executable, ROOT / "tools" / "verify_timing.py", folder / "rom.yaml", folder / "out",
                           corner], capture_output=True, text=True, timeout=1200)
    assert done.returncode == 0, done.stdout + done.stderr


def test_cells_carry_their_wiring(tmp_path, pdk):
    kinds = [f"{pdk.cell_prefix}_{k}" for k in ("nand3_1", "dlhq_1")]
    library = vacask.cell_pins(pdk)
    for kind, (pins, elements) in cells.extract(pdk, kinds, tmp_path).items():
        assert sorted(p.upper() for p in pins) == sorted(library[kind])
        femto = [float(e.split()[3].rstrip("f")) for e in elements if e[0] == "C"]
        assert sum(femto) > 1


def test_next_way_to_the_operating_point(tmp_path, monkeypatch):
    pdk = tech.load("ihp-sg13g2")
    real, tried = subprocess.run, []

    def fail_once(command, **kwargs):
        done = real(command, **kwargs)
        tried.append(re.search(r"reltol=\S+ (.*)", (kwargs["cwd"] / "deck.sim").read_text(encoding="utf-8"))[1])
        if len(tried) == 1:
            done.stdout += "Operating point analysis failed."
        return done
    monkeypatch.setattr(subprocess, "run", fail_once)
    found = vacask.run(pdk, ["V1 a 0 1.0", "R1 a b 1000", "R2 b 0 1000"], "mos_tt", 25, "op", ["b"], tmp_path / "x")
    assert abs(found["b"][0] - 0.5) < 1e-6
    assert tuple(tried) == vacask.OPERATING_POINT[:2]


def test_simulator_failure_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="VACASK failed"):
        vacask.run(tech.load("ihp-sg13g2"), ["Xa a b c d no_such_cell"], "mos_tt", 25, "op", ["a"], tmp_path / "x")


@pytest.mark.parametrize("bits", [1, 16, 17, 33, 64])
def test_latch_enables_are_split(bits):
    """64 latches on one gate only reached 0.48 V."""
    text = periphery.verilog(plan.choose(64, bits), tech.load("ihp-sg13g2"), "rom")
    gates = re.findall(r"u_lat\d+ \(.*?\.GATE\((lat_en\[\d+\])\)", text)
    assert len(gates) == bits
    assert max(gates.count(g) for g in gates) <= periphery.LATCHES
    drivers = re.findall(r"\.X\((lat_en\[\d+\])\)", text)
    assert sorted(drivers) == sorted(set(gates))
