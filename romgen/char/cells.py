# SPDX-License-Identifier: Apache-2.0
"""Standard cells with their wiring capacitance.

The netlists of the library are schematics without any wiring. Magic extracts
the cells in use from the library layout.
"""

import re
import subprocess
import threading
from pathlib import Path

_LOCK = threading.Lock()  # the corners run in threads and share the extraction


def extract(tech, kinds, folder: Path) -> dict:
    """{cell: (pins, elements)} with the transistors and capacitors of each cell."""
    folder, kinds = Path(folder).resolve(), sorted(set(kinds))
    with _LOCK:
        _run_magic(tech, kinds, folder)
    return {k: _parse(folder / f"{k}.spice", k) for k in kinds}


def _run_magic(tech, kinds, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    todo = [k for k in kinds if not (folder / f"{k}.spice").is_file()]
    if todo:
        script = ["gds flatten true", f"gds read {tech.cells / 'gds' / f'{tech.stdcell}.gds'}"]
        for k in todo:
            script += [f"load {k}", "extract do local", "extract all", "ext2spice lvs", "ext2spice cthresh 0",
                       f"ext2spice -o {k}.spice {k}.ext"]
        (folder / "extract.tcl").write_text("\n".join([*script, "quit -noprompt", ""]), encoding="utf-8")
        rc = tech.root / "libs.tech" / "magic" / f"{tech.root.name}.magicrc"
        done = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", rc, "extract.tcl"], cwd=folder, text=True,
                              capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
        (folder / "extract.log").write_text(done.stdout + done.stderr, encoding="utf-8")


def _parse(path: Path, kind: str):
    if not path.is_file():
        raise RuntimeError(f"Magic did not extract {kind}, see {path.with_name('extract.log')}")
    text = re.sub(r"\n\+", " ", path.read_text(encoding="utf-8"))
    pins, elements = None, []
    net = lambda n: re.sub(r"\W", "_", n) if n[0].isalpha() else "n_" + re.sub(r"\W", "_", n)
    for line in text.splitlines():
        f = line.split()
        if line.lower().startswith(f".subckt {kind} "):
            pins = [net(p) for p in f[2:]]
        elif line[:1] == "C":
            elements.append(f"{f[0]} {net(f[1])} {net(f[2])} {f[3]}")
        elif line[:1] == "X":
            plain = [x for x in f[1:] if "=" not in x]
            elements.append(f"{f[0]} {' '.join(map(net, plain[:-1]))} {plain[-1]} "
                            + " ".join(x for x in f if "=" in x))
    if pins is None or not any(e[0] == "X" for e in elements):
        raise RuntimeError(f"{path} holds no transistors")
    return pins, elements
