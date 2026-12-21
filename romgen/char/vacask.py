# SPDX-License-Identifier: Apache-2.0
"""Runs a flat list of SPICE elements in VACASK."""

import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

OPTIONS = "reltol=1e-3"
# Ways to the operating point, tried in this order. A failed homotopy can leave
# a NaN that also stops the ones after it, so each runs in a process of its own.
OPERATING_POINT = ('op_homotopy=["src"]', "nr_contbypass=0", 'op_homotopy=["src"] nr_damping=0.7',
                   'op_homotopy=["gshunt"] nr_contbypass=0', 'op_homotopy=["gdev"] nr_contbypass=0')


def cell_pins(tech) -> dict:
    """Pin names of the standard cells in the order of the VACASK library."""
    text = (tech.cells / "vacask" / f"{tech.stdcell}.inc").read_text(encoding="utf-8")
    return {m[1]: [p.upper() for p in m[2].split()] for m in re.finditer(r"^subckt (\w+)\s*\(([^)]*)\)", text, re.M)}


def _subckt(name, pins, elements) -> str:
    return "\n".join([f"subckt x_{name} ({' '.join(pins)})", *map(_statement, elements), "ends"])


def _statement(line: str, cells=()) -> str:
    # Identifiers take no brackets.
    name, *f = re.sub(r"\[(\d+)\]", r"_\1", line).split()
    kind = name[0].upper()
    if kind == "R":
        return f"{name} ({f[0]} {f[1]}) resistor r={f[2]}"
    if kind == "C":
        return f"{name} ({f[0]} {f[1]}) capacitor c={f[2]}"
    if kind == "E":
        return f"{name} ({f[0]} {f[1]} {f[2]} {f[3]}) vcvs gain={f[4]}"
    if kind == "V":
        wave = re.search(r"PWL\((.*)\)", line)
        points = wave[1].split() if wave else ["0", f[2]]
        value = f'type="pwl" wave=[{", ".join(points)}]' if len(points) > 2 else f"dc={points[1]}"
        return f"{name} ({f[0]} {f[1]}) vsource {value}"
    if kind == "X":
        nets = [x for x in f if "=" not in x]
        model = f"x_{nets[-1]}" if nets[-1] in cells else nets[-1]
        return f"{name} ({' '.join(nets[:-1])}) {model} {' '.join(x for x in f if '=' in x)}"
    raise ValueError(f"element not known: {line}")


def run(tech, elements, section, temp, analysis, save, folder: Path, seed=None, timeout=1200,
        cells=None) -> dict:
    """Vectors by name. Currents of voltage sources are under i(name).

    cells replaces cells of the library, {name: (pins, elements)} in the pin order of the library.
    """
    cells = cells or {}
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    paths = [tech.root / "libs.tech" / "vacask" / "models", tech.cells / "vacask"]
    (folder / ".vacaskrc.toml").write_text(
        f'[Paths]\ninclude_path_prefix = [{", ".join(f"{chr(34)}{p}{chr(34)}" for p in paths)}]\n'
        f'module_path_prefix = ["{tech.root}/libs.tech/vacask/osdi"]\n', encoding="utf-8")
    saves = " ".join(s if s.startswith("i(") else f"v({re.sub(r'[\[](\d+)[\]]', r'_\1', s)})" for s in save)
    loop = ("", "") if seed is None else (f"  mc mc1 samples=1 seed={seed} lh=0\n", "  endmc\n")
    deck = f"""romgen {folder.name}
// SPDX-License-Identifier: Apache-2.0
ground 0
include "{tech.cell_prefix}_vacask_common.lib"
include "cornerMOSlv.lib" section={section}
include "{tech.stdcell}.inc"
load "resistor.osdi"
load "capacitor.osdi"
model resistor resistor
model capacitor capacitor
model vsource vsource
model vcvs vcvs
{chr(10).join(_subckt(k, *v) for k, v in cells.items())}
{chr(10).join(_statement(e, cells) for e in elements)}
control
  abort always
  options temp={temp} {OPTIONS} @OP@
  save {saves}
{loop[0]}  analysis run {analysis}
{loop[1]}endc
"""
    for way in OPERATING_POINT:
        (folder / "deck.sim").write_text(deck.replace("@OP@", way), encoding="utf-8")
        done = subprocess.run(["vacask", "deck.sim"], cwd=folder, capture_output=True, text=True, timeout=timeout)
        log = done.stdout + done.stderr
        (folder / "deck.log").write_text(log, encoding="utf-8")
        if "Operating point analysis failed" not in log:
            break
    raw = folder / ("run.raw" if seed is None else "mc1.1.run.raw")
    if done.returncode or not raw.exists() or re.search(r"abort|fail", log, re.I):
        raise RuntimeError(f"VACASK failed, see {folder / 'deck.log'}: {log.strip()[-500:]}")
    return read_raw(raw)


def read_raw(path: Path) -> dict:
    head, data = path.read_bytes().split(b"Binary:\n", 1)
    head = head.decode("utf-8")
    count = int(re.search(r"No\. Variables:\s*(\d+)", head)[1])
    names = [l.split()[1] for l in head.split("Variables:\n", 1)[1].splitlines()[:count]]
    table = np.frombuffer(data, dtype="<f8", count=len(data) // 8).reshape(-1, count)
    names = [re.sub(r"^(\w+):flow\(br\)$", r"i(\1)", n) for n in names]
    return dict(zip(names, table.T))
