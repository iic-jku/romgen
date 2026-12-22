# SPDX-License-Identifier: Apache-2.0
"""Build every view of one ROM macro."""

import hashlib
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import klayout.db as kdb

from . import assemble, config, netlist, plan as planning, tech as technology, verify
from .char import characterize as char
from .char.deck import CORNERS
from .layout.core import build_core
from .pnr import flow
from .views import lef, liberty, verilog

VERSION = "0.1.0"
MARKER = ".romgen"    # marks a work directory as one that a build may delete


class BuildError(RuntimeError):
    pass


def _say(text):
    print(f"[INFO] {text}", flush=True)


def layout_and_netlists(cfg, words, digest, out: Path, work: Path):
    """GDS, CDL and SPICE. Returns what the other views need."""
    tech = technology.load(cfg.pdk)
    p = planning.choose(cfg.words, cfg.bits, cfg.mux)
    bits = planning.array_bits(p, words)
    core_layout = kdb.Layout()
    core_layout.dbu = 0.001
    core = build_core(core_layout, tech, bits, p.mux, "rom_core")
    placed = flow.periphery_for(p, tech, core, cfg.name, work)
    layout = assemble.merge(tech, cfg.name, core, core_layout, placed, work)
    layout.cell(cfg.name).shapes(layout.layer(*tech.layers["text"])).insert(
        kdb.Text(f"romgen sha256 {digest}", 1000, 1000))
    options = kdb.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    for folder in ("gds", "cdl", "spice"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    layout.write(str(out / "gds" / f"{cfg.name}.gds"), options)
    core_cdl = netlist.array_cdl(tech, bits, f"{cfg.name}_core", drivers=True, mux=p.mux)
    head = f"* SPDX-License-Identifier: Apache-2.0\n* romgen, content sha256 {digest}\n"
    (out / "cdl" / f"{cfg.name}.cdl").write_text(
        head + assemble.cdl(tech, cfg.name, core_cdl, work), encoding="utf-8")
    (out / "spice" / f"{cfg.name}.spice").write_text(
        head + assemble.spice(tech, cfg.name, core_cdl, work), encoding="utf-8")
    return tech, p, placed, layout


def build(config_path, out: Path, signoff=True, check=True, corners=tuple(CORNERS), keep=False,
          lvs="klayout") -> dict:
    start = time.time()
    cfg = config.load(config_path)
    words = config.read_words(cfg)
    digest = config.digest(cfg, words)
    out = Path(out).resolve()  # the tools run in folders of their own
    work = out / "work"
    if work.exists():
        if not (work / MARKER).is_file():
            raise BuildError(f"{work} is not from romgen, choose another output directory or remove it")
        shutil.rmtree(work)
    work.mkdir(parents=True)
    (work / MARKER).touch()
    (out / "FAILED").write_text("The build did not finish or a check failed.\n", encoding="utf-8")
    manifest_path = out / "manifest.json"
    manifest_path.unlink(missing_ok=True)

    tech, p, placed, layout = layout_and_netlists(cfg, words, digest, out, work)
    _say(f"{cfg.name}: {p.words} x {p.bits}, {p.rows} rows, {p.cols} columns, mux {p.mux}, "
         f"{placed.width:.2f} x {placed.height:.2f} um")
    _, instances = assemble.netlist(cfg.name, work)
    wires = flow.wire_lengths(work)
    for folder in ("lef", "lib", "verilog", "librelane"):
        (out / folder).mkdir(exist_ok=True)
    (out / "lef" / f"{cfg.name}.lef").write_text(
        lef.write(cfg.name, tech, layout, instances, wires, digest), encoding="utf-8")

    ones = sum(w.bit_count() for w in words) / p.data_rows
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda c: char.characterize(p, tech, cfg.name, work, c, ones), corners))
    area = placed.width * placed.height
    for r in results:
        (out / "lib" / f"{cfg.name}_{r.corner}.lib").write_text(
            liberty.write(cfg.name, p, tech, r, area, digest), encoding="utf-8")
    _say("characterized " + ", ".join(r.corner for r in results))
    typ = next((r for r in results if r.corner.startswith("typ")), results[0])
    (out / "verilog" / f"{cfg.name}.v").write_text(
        verilog.model(cfg.name, p, words, digest, typ), encoding="utf-8")
    (out / "verilog" / f"{cfg.name}_bb.v").write_text(verilog.blackbox(cfg.name, p, digest), encoding="utf-8")
    (out / "librelane" / f"{cfg.name}.yaml").write_text(_librelane(cfg, results), encoding="utf-8")

    verdict = {}
    if signoff:
        gds, cdl = out / "gds" / f"{cfg.name}.gds", out / "cdl" / f"{cfg.name}.cdl"
        verify.TIMEOUT = max(verify.TIMEOUT, int(0.3 * p.rows * p.cols))
        verdict["drc"] = verify.drc(tech, gds, cfg.name, work / "drc").ok
        _say(f"DRC {'passed' if verdict['drc'] else 'FAILED'}")
        verdict["lvs"] = verify.LVS[lvs](tech, gds, cdl, cfg.name, work / "lvs").ok
        _say(f"LVS with {lvs} {'passed' if verdict['lvs'] else 'FAILED'}")
    manifest = _manifest(cfg, p, digest, placed, results, verdict, out)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if check:
        # A process of its own, so that nothing of the generator reaches the checker.
        done = subprocess.run([sys.executable, "-m", "romgen_check", "macro", str(Path(config_path).resolve()), str(out)],
                              cwd=Path(__file__).resolve().parent.parent, text=True, capture_output=True)
        print(done.stdout, end="")
        verdict["content"] = done.returncode == 0
        if done.returncode:
            print(done.stderr, end="")
        manifest["checks"] = verdict
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (out / "report.md").write_text(_report(cfg, p, placed, results, verdict, digest), encoding="utf-8")
    if not all(verdict.values()):
        raise BuildError(f"failed: {', '.join(k for k, ok in verdict.items() if not ok)}. See {work}")
    (out / "FAILED").unlink()
    if not keep:
        shutil.rmtree(work)
    _say(f"done in {time.time() - start:.0f} s, views in {out}")
    return manifest


def _manifest(cfg, p, digest, placed, results, verdict, out) -> dict:
    # By name: the output directory can hold views of an earlier build with another name.
    names = [f"{k}/{cfg.name}.{k}" for k in ("cdl", "gds", "lef", "spice")]
    names += [f"lib/{cfg.name}_{r.corner}.lib" for r in results]
    names += [f"librelane/{cfg.name}.yaml", f"verilog/{cfg.name}.v", f"verilog/{cfg.name}_bb.v"]
    return {
        "romgen": VERSION, "name": cfg.name, "pdk": cfg.pdk, "content_sha256": digest,
        "words": p.words, "bits": p.bits, "mux": p.mux, "rows": p.rows, "columns": p.cols,
        "width_um": placed.width, "height_um": placed.height,
        "timing_ns": {r.corner: {"clock_to_output": round(float(r.delay["rise"][1][1]), 4),
                                 "min_period": round(float(r.min_period), 4)} for r in results},
        "margins_ns": {r.corner: {k: round(float(v), 4) for k, v in r.checks.items()} for r in results},
        "checks": verdict,
        "files": {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in sorted(names)},
    }


def _librelane(cfg, results) -> str:
    libs = "\n".join(f"      \"*_{r.corner}\": [dir::{cfg.name}/lib/{cfg.name}_{r.corner}.lib]" for r in results)
    return f"""# LibreLane entries for this macro. Paths assume the build output in {cfg.name}/ next to the
# configuration. Set the instance name, the location and the supply nets of the chip (VPWR and
# VGND by default). The supply straps are vertical on Metal4, connect them with the PDN script
# described in the user guide of romgen.
MACROS:
  {cfg.name}:
    gds: [dir::{cfg.name}/gds/{cfg.name}.gds]
    lef: [dir::{cfg.name}/lef/{cfg.name}.lef]
    nl: [dir::{cfg.name}/verilog/{cfg.name}_bb.v]
    spice: [dir::{cfg.name}/spice/{cfg.name}.spice]
    lib:
{libs}
    instances:
      i_rom:
        location: [50, 50]
        orientation: N
# The contacts of the ROM use the 0.05 um enclosure that rule Cnt.c allows inside DigiBnd.
# The KLayout deck checks that. The Magic deck does not know the exception and reports them.
RUN_MAGIC_DRC: false
PDN_MACRO_CONNECTIONS:
  - "i_rom VPWR VGND VDD VSS"
"""


def _report(cfg, p, placed, results, verdict, digest) -> str:
    area = placed.width * placed.height
    rows = "\n".join(
        f"| `{r.corner}` | {r.delay['rise'][1][1]:.2f} | {r.min_period:.2f} | {r.energy:.2f} | {r.leakage:.0f} | "
        f"{r.checks['address_settles']:.2f} | {r.checks['latch_opens']:.2f} | {r.checks['hold']:.2f} |" for r in results)
    state = "\n".join(f"| {k} | {'passed' if ok else 'FAILED'} |" for k, ok in verdict.items()) or "| none | not run |"
    return f"""# {cfg.name}

{p.words} words of {p.bits} bits on `{cfg.pdk}`, content SHA-256 `{digest}`.

Size {placed.width:.2f} x {placed.height:.2f} um, {area:.0f} um², {area / p.words / p.bits:.2f} um² per bit. Array of {p.rows} rows and {p.cols} columns, column mux {p.mux}.

| Corner | Clock to output ns | Minimum period ns | Read energy pJ | Leakage nW | Address margin ns | Sense margin ns | Hold margin ns |
|---|---|---|---|---|---|---|---|
{rows}

Clock to output at 0.1 ns input slew and 10 fF load. The margins belong to the self-timed read inside the macro.

| Check | Result |
|---|---|
{state}
"""
