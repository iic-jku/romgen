# SPDX-License-Identifier: Apache-2.0
import dataclasses
from pathlib import Path

import pytest

from romgen import build, config, plan
from romgen.__main__ import main
from romgen_check import spec


def load(folder, data=b"\x01\x02", **keys):
    values = {"name": "rom", "pdk": "ihp-sg13g2", "content": "a.bin", "words": 32, "bits": 8} | keys
    (folder / "a.bin").write_bytes(data)
    path = folder / "a.yaml"
    path.write_text("\n".join(f"{k}: {v}" for k, v in values.items() if v is not None), encoding="utf-8")
    return path


@pytest.mark.parametrize("keys", [
    {"words": 31}, {"words": 8193}, {"words": "many"}, {"words": "true"}, {"bits": 0}, {"bits": 65},
    {"name": "1rom"}, {"name": "a-b"}, {"pdk": "sky130A"}, {"byte_order": "middle"}, {"fill": 256}, {"fill": -1},
    {"name": None}, {"name": "true"}, {"depth": 3}, {"content": "missing.bin"},
])
def test_rejects_wrong_configuration(tmp_path, keys):
    with pytest.raises(config.ConfigError):
        config.read_words(config.load(load(tmp_path, **keys)))


@pytest.mark.parametrize("data, bits", [(bytes(33), 8), (bytes(3), 9), (b"\x20", 5)])
def test_never_cuts_data(tmp_path, data, bits):
    with pytest.raises(config.ConfigError):
        config.read_words(config.load(load(tmp_path, data, bits=bits)))
    with pytest.raises(ValueError):  # the checker alone must not pass a file that does not fit
        spec.load(load(tmp_path, data, bits=bits))


@pytest.mark.parametrize("order", ["little", "big"])
@pytest.mark.parametrize("bits", [1, 8, 12, 64])
def test_checker_reads_the_same_words(tmp_path, order, bits):
    size = (bits + 7) // 8
    data = b"".join((a * 0x9E3779B97F4A7C15 % (1 << bits)).to_bytes(size, order) for a in range(20))
    path = load(tmp_path, data, bits=bits, byte_order=order, fill=1)
    cfg = config.load(path)
    words = config.read_words(cfg)
    rom = spec.load(path)
    assert words == list(rom.content) and len(words) == 32 and words[31] == 1
    assert rom.digest == config.digest(cfg, words)


def test_digest_depends_on_content_and_shape(tmp_path):
    cfg = config.load(load(tmp_path))
    words = config.read_words(cfg)
    other = config.digest(cfg, [words[0] ^ 1, *words[1:]])
    assert len({config.digest(cfg, words), other, config.digest(dataclasses.replace(cfg, bits=9), words)}) == 3


@pytest.mark.parametrize("words, bits", [(32, 1), (33, 7), (100, 5), (1000, 32), (4097, 3), (8192, 16), (2048, 64)])
@pytest.mark.parametrize("mux", [None, *plan.MUXES])
def test_generator_and_checker_share_the_bit_map(words, bits, mux):
    content = [(a * 0x9E3779B97F4A7C15 + a) % (1 << bits) for a in range(words)]
    try:
        p = plan.choose(words, bits, mux)
    except config.ConfigError:
        assert mux is not None
        return
    m = spec.Map(spec.Rom("rom", "ihp-sg13g2", words, bits, tuple(content), ""), p.mux)
    array = plan.array_bits(p, content)
    assert (m.rows, m.columns) == (p.rows, p.cols) == (len(array), len(array[0]))
    assert all(array[r][c] == m.stored(r, c) for r in range(p.rows) for c in range(p.cols))


def test_configuration_is_utf8(tmp_path):
    path = load(tmp_path)
    path.write_bytes(path.read_bytes() + b"\n# \xe4\n")
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_version_is_the_same_everywhere():
    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert f'\nversion = "{build.VERSION}"\n' in text


def test_foreign_work_directory_stays(tmp_path):
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "notes.txt").touch()
    with pytest.raises(build.BuildError, match="is not from romgen"):
        build.build(load(tmp_path), tmp_path)
    assert (tmp_path / "work" / "notes.txt").is_file()


def test_missing_tool_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main(["build", str(load(tmp_path))]) == 1
    assert "[ERROR] yosys not found" in capsys.readouterr().err


def test_too_large_is_refused():
    with pytest.raises(config.ConfigError):
        plan.choose(8192, 64)
    with pytest.raises(config.ConfigError):
        plan.choose(64, 8, 5)
    with pytest.raises(config.ConfigError):
        plan.choose(64, 8, 4.0)
