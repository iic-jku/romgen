# SPDX-License-Identifier: Apache-2.0
"""PDK description loaded from pdk/<pdk>.yaml."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

TECH_DIR = Path(__file__).resolve().parent / "pdk"


@dataclass(frozen=True)
class Tech:
    name: str
    stdcell: str
    cell_prefix: str
    drc_runner: str
    lvs_runner: str
    lvs_deck: str
    nmos: str
    pmos: str
    layers: dict

    @property
    def root(self) -> Path:
        return Path(os.environ.get("PDK_ROOT", "/foss/pdks")) / self.name

    @property
    def cells(self) -> Path:
        return self.root / "libs.ref" / self.stdcell


def available() -> list[str]:
    return sorted(p.stem for p in TECH_DIR.glob("*.yaml"))


def load(pdk: str) -> Tech:
    path = TECH_DIR / f"{pdk}.yaml"
    if not path.is_file():
        raise ValueError(f"unknown PDK {pdk!r}, available: {', '.join(available())}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["layers"] = {k: tuple(v) for k, v in data["layers"].items()}
    return Tech(**data)
