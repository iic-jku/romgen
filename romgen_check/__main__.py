# SPDX-License-Identifier: Apache-2.0
"""Command line of the content checker."""

import argparse
import re
import sys
from pathlib import Path

from . import evaluate, layout, netlist, spec, views

SHOWN = 20


def _content(data, rom):
    errors = []
    for address, found in enumerate(data):
        expected = rom.value(address)
        if found is None:
            errors.append(f"address {address}: not readable")
        elif found != expected:
            bits = [b for b in range(rom.bits) if (found ^ expected) >> b & 1]
            errors.append(f"address {address} bit {', '.join(map(str, bits))}: expected {expected:#x}, found {found:#x}")
    return errors


def _electrical(net, rom, prefix):
    data, errors = evaluate.read_all(net, rom, prefix)
    return errors + _content(data, rom)


def _digest(path, rom):
    if path.suffix == ".gds":
        text = " ".join(s.text_string for l in [layout.read(path)]
                        for s in l.cell(rom.name).shapes(l.layer(63, 0)).each() if s.is_text())
    else:
        text = path.read_text(encoding="utf-8")
    found = re.search(r"sha256 ([0-9a-f]{64})", text)
    if not found:
        return [f"{path.name} carries no content hash"]
    return [] if found[1] == rom.digest else [f"{path.name} was built from other content: {found[1][:16]}..."]


def _checks(rom, out: Path):
    """(name, function) in the order of the report."""
    prefix, name = spec.PREFIX[rom.pdk], rom.name
    files = {k: out / k / f"{name}.{e}" for k, e in (("gds", "gds"), ("lef", "lef"), ("cdl", "cdl"),
                                                     ("spice", "spice"), ("verilog", "v"))}
    blackbox = out / "verilog" / f"{name}_bb.v"
    libs = {c: out / "lib" / f"{name}_{c}.lib" for c in spec.CORNERS}
    everything = [*files.values(), blackbox, *libs.values()]
    missing = [str(f) for f in everything if not f.is_file()]
    if missing:
        yield "files", lambda: [f"missing: {m}" for m in missing]
        return
    gds = layout.read(files["gds"])
    ports = views.expected_ports(rom)
    yield "content hash in all views", lambda: [e for f in everything for e in _digest(f, rom)]
    yield "GDS contacts and transistors", lambda: layout.check_bits(gds, rom, layout.find_mux(gds, rom))
    yield "GDS read of every address", lambda: _electrical(netlist.from_gds(gds, rom, prefix), rom, prefix)
    yield "CDL read of every address", lambda: _electrical(netlist.from_spice(files["cdl"], rom), rom, prefix)
    yield "SPICE read of every address", lambda: _electrical(netlist.from_spice(files["spice"], rom), rom, prefix)
    yield "Verilog read of every address", lambda: views.check_verilog(files["verilog"], rom)
    yield "Verilog ports", lambda: [f"{f.name}: {views.verilog_ports(f, rom)}" for f in (files["verilog"], blackbox)
                                    if views.verilog_ports(f, rom) != ports]
    yield "LEF against GDS", lambda: views.check_lef(files["lef"], gds, rom)
    for corner, lib in libs.items():
        yield f"Liberty {corner}", lambda lib=lib, corner=corner: views.check_liberty(
            lib, views.lef_macro(files["lef"]), rom, corner)


def _run(checks) -> int:
    failed = 0
    for name, function in checks:
        try:
            errors = function()
        except Exception as err:  # a check that cannot run has not passed
            errors = [f"check stopped: {type(err).__name__}: {err}"]
        failed += bool(errors)
        print(f"[{'ERROR' if errors else 'INFO'}] {name}: {f'{len(errors)} errors' if errors else 'ok'}", flush=True)
        for e in errors[:SHOWN]:
            print(f"    {e}")
        if len(errors) > SHOWN:
            print(f"    and {len(errors) - SHOWN} more")
    return 1 if failed else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="romgen_check", description="Proves that ROM views hold the content")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("macro", help="check all views of a build against the binary file")
    m.add_argument("config", type=Path)
    m.add_argument("output", type=Path)
    c = sub.add_parser("chip", help="check the ROM inside a finished chip layout")
    c.add_argument("config", type=Path)
    c.add_argument("gds", type=Path)
    d = sub.add_parser("cont-only", help="check that two layouts differ in Cont only")
    d.add_argument("old", type=Path)
    d.add_argument("new", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "macro":
            rom = spec.load(args.config)
            return _run(_checks(rom, args.output))
        if args.command == "chip":
            rom = spec.load(args.config)
            gds = layout.read(args.gds)
            return _run([("GDS contacts and transistors",
                          lambda: layout.check_bits(gds, rom, layout.find_mux(gds, rom)))])
        return _run([("only Cont differs", lambda: layout.compare_cont_only(args.old, args.new))])
    except (OSError, ValueError, KeyError) as err:
        print(f"[ERROR] {type(err).__name__}: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
