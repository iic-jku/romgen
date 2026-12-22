# SPDX-License-Identifier: Apache-2.0
"""Build configuration and ROM content."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import tech

WORDS = (32, 8192)
BITS = (1, 64)
KEYS = {"name", "pdk", "content", "words", "bits", "byte_order", "fill", "mux"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    name: str
    pdk: str
    content: Path
    words: int
    bits: int
    byte_order: str = "little"
    fill: int = 0
    mux: int | None = None


def load(path) -> Config:
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        raise ConfigError(f"cannot read {path}: {err}") from err
    if not isinstance(data, dict):
        raise ConfigError(f"{path} is not a mapping")
    if unknown := set(data) - KEYS:
        raise ConfigError(f"unknown keys: {', '.join(sorted(map(str, unknown)))}")
    if missing := {"name", "pdk", "content", "words", "bits"} - set(data):
        raise ConfigError(f"missing keys: {', '.join(sorted(missing))}")
    data["content"] = path.parent / str(data["content"])
    cfg = Config(**data)
    validate(cfg)
    return cfg


def validate(cfg: Config):
    if type(cfg.name) is not str or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", cfg.name):
        raise ConfigError(f"name {cfg.name!r} is not a plain identifier")
    if cfg.pdk not in tech.available():
        raise ConfigError(f"unknown PDK {cfg.pdk!r}, available: {', '.join(tech.available())}")
    for key, (low, high) in (("words", WORDS), ("bits", BITS)):
        value = getattr(cfg, key)
        if type(value) is not int or not low <= value <= high:
            raise ConfigError(f"{key} is {value!r}, allowed is {low} to {high}")
    if cfg.byte_order not in ("little", "big"):
        raise ConfigError(f"byte_order is {cfg.byte_order!r}, allowed is little or big")
    if type(cfg.fill) is not int or not 0 <= cfg.fill < 1 << cfg.bits:
        raise ConfigError(f"fill {cfg.fill!r} does not fit into {cfg.bits} bits")


def read_words(cfg: Config) -> list[int]:
    """One integer per word. Data is never cut silently."""
    size = (cfg.bits + 7) // 8
    try:
        data = cfg.content.read_bytes()
    except OSError as err:
        raise ConfigError(f"cannot read {cfg.content}: {err}") from err
    if len(data) > size * cfg.words:
        raise ConfigError(f"{cfg.content} has {len(data)} bytes, the ROM holds {size * cfg.words}")
    if len(data) % size:
        raise ConfigError(f"{cfg.content} has {len(data)} bytes, not a multiple of {size} bytes per word")
    words = [int.from_bytes(data[i:i + size], cfg.byte_order) for i in range(0, len(data), size)]
    for address, word in enumerate(words):
        if word >> cfg.bits:
            raise ConfigError(f"word {address} is {word:#x}, wider than {cfg.bits} bits")
    return words + [cfg.fill] * (cfg.words - len(words))


def digest(cfg: Config, words: list[int]) -> str:
    """SHA-256 over the logical content and the shape of the ROM."""
    head = json.dumps({"name": cfg.name, "pdk": cfg.pdk, "words": cfg.words, "bits": cfg.bits}, sort_keys=True)
    size = (cfg.bits + 7) // 8
    return hashlib.sha256(head.encode() + b"\n" + b"".join(w.to_bytes(size, "little") for w in words)).hexdigest()
