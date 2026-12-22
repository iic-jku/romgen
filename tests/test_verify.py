# SPDX-License-Identifier: Apache-2.0
import klayout.db as kdb
import pytest
from conftest import content, write

from romgen import verify
from romgen.layout.array import column_x, row_y


def test_timeout_is_a_failure(tmp_path, pdk, monkeypatch):
    monkeypatch.setattr(verify, "TIMEOUT", 0.2)
    gds, cdl = write(tmp_path, pdk, content("random", 4, 4))
    result = verify.lvs(pdk, gds, cdl, "rom_array", tmp_path / "lvs")
    assert not result.ok and "stopped after" in result.log.read_text(encoding="utf-8")


def fake_runs(monkeypatch, texts):
    calls = []

    def run(cmd, run_dir, log_name):
        run_dir.mkdir(parents=True, exist_ok=True)
        code, text = texts[len(calls)]
        calls.append(cmd)
        log = run_dir / log_name
        log.write_text(text, encoding="utf-8")
        return code, text, log

    monkeypatch.setattr(verify, "_run", run)
    return calls


def test_crash_is_repeated(tmp_path, pdk, monkeypatch):
    calls = fake_runs(monkeypatch, [(1, "ERROR: Signal number: 11"), (0, "Check Passed")])
    assert verify.drc(pdk, "a.gds", "t", tmp_path).ok
    assert len(calls) == 2 and (tmp_path / "drc.crash1.log").is_file()


def test_violation_is_not_repeated(tmp_path, pdk, monkeypatch):
    calls = fake_runs(monkeypatch, [(1, "Violated rules are : {'M1.b'}")])
    result = verify.drc(pdk, "a.gds", "t", tmp_path)
    assert not result.ok and result.rules == ["M1.b"] and len(calls) == 1


def test_repeated_crash_is_a_failure(tmp_path, pdk, monkeypatch):
    calls = fake_runs(monkeypatch, [(1, "ERROR: Signal number: 11")] * 3)
    assert not verify.drc(pdk, "a.gds", "t", tmp_path).ok and len(calls) == 3
    assert ["--density_thr=1" in c for c in calls] == [False, False, True]  # the crash needs several threads


def test_netgen_lvs(tmp_path, pdk):
    """Matches, and finds one wrong bit."""
    bits = content("random", 8, 16)
    gds, cdl = write(tmp_path, pdk, bits)
    assert verify.lvs_netgen(pdk, gds, cdl, "rom_array", tmp_path / "good").ok
    bits[2][3] ^= 1
    (tmp_path / "b").mkdir()
    _, wrong = write(tmp_path / "b", pdk, bits)
    assert not verify.lvs_netgen(pdk, gds, wrong, "rom_array", tmp_path / "bad").ok
    assert not verify.lvs_netgen(pdk, tmp_path / "none.gds", cdl, "rom_array", tmp_path / "none").ok


def box(gds, pdk, layer, x0, y0, x1, y1, erase=False):
    layout = kdb.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    top.flatten(True)
    shapes = top.shapes(layout.layer(*pdk.layers[layer]))
    region, change = kdb.Region(shapes).merged(), kdb.Region(kdb.DBox(x0, y0, x1, y1).to_itype(layout.dbu))
    shapes.clear()
    shapes.insert(region - change if erase else region + change)
    layout.write(str(gds))


def wrong_layout(kind, gds, pdk, bits):
    """One defect at column 5, row 0. Strap spacing 8."""
    x, y = column_x(5, 8), row_y(0)
    if kind == "wider transistor":
        box(gds, pdk, "activ", x + 0.105, y, x + 0.385, y + 0.6)
    elif kind == "longer gate":
        box(gds, pdk, "gatpoly", x, y + 0.15, x + 0.47, y + 0.30)
    elif kind == "cut ground strip":
        for edge in (x, x + 0.47):  # isolates the source of one column
            box(gds, pdk, "activ", edge - 0.05, y - 0.08, edge + 0.05, y + 0.08, erase=True)
    elif kind == "open drains shorted":
        assert not bits[0][5] and not bits[0][6]
        box(gds, pdk, "activ", x + 0.105, y + 0.45, x + 0.47 + 0.365, y + 0.60)
    elif kind == "missing transistor":
        box(gds, pdk, "activ", x + 0.05, y + 0.1, x + 0.42, y + 0.62, erase=True)


@pytest.mark.parametrize("kind", ["none", "wider transistor", "longer gate", "cut ground strip",
                                  "open drains shorted", "missing transistor"])
def test_fast_lvs_agrees_with_the_stock_deck(tmp_path, pdk, kind):
    bits = content("random", 8, 12)
    bits[0][5] = bits[0][6] = 0
    gds, cdl = write(tmp_path, pdk, bits, 8)
    wrong_layout(kind, gds, pdk, bits)
    for name in ("klayout", "klayout-stock"):
        result = verify.LVS[name](pdk, gds, cdl, "rom_array", tmp_path / name)
        text = result.log.read_text(encoding="utf-8")
        assert result.ok == (kind == "none"), (name, result.log)
        assert ("Netlists match." in text) != ("Netlists don't match" in text), result.log  # a verdict, not a crash


@pytest.mark.parametrize("change", [("sg13_lv_nmos", "sg13_hv_nmos"), ("w=0.26u", "w=0.27u")])
def test_fast_lvs_compares_type_and_width(tmp_path, pdk, change):
    gds, cdl = write(tmp_path, pdk, content("random", 4, 8), 8)
    text = cdl.read_text(encoding="utf-8")
    assert change[0] in text
    cdl.write_text(text.replace(*change, 1), encoding="utf-8")
    result = verify.lvs(pdk, gds, cdl, "rom_array", tmp_path / "lvs")
    assert not result.ok and "Netlists don't match" in result.log.read_text(encoding="utf-8")
