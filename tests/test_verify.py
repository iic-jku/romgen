# SPDX-License-Identifier: Apache-2.0
from conftest import content, write

from romgen import verify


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
