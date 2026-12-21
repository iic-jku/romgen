# SPDX-License-Identifier: Apache-2.0
"""Verilog, LEF and Liberty against the content, the layout and each other."""

import re
import subprocess
import tempfile
from pathlib import Path

import klayout.db as kdb

from .spec import LAYERS


def check_verilog(path, rom) -> list[str]:
    """Simulate the shipped model and read every address, also with A_MEN low."""
    count = 2 ** rom.address_bits
    bench = f"""`timescale 1ns/1ps
module bench;
  reg clk = 0, men = 1;
  reg [{rom.address_bits - 1}:0] a = 0;
  wire [{rom.bits - 1}:0] q;
  integer i;
  {rom.name} dut (.A_CLK(clk), .A_MEN(men), .A_ADDR(a), .A_DOUT(q));
  initial begin
    for (i = 0; i < {count}; i = i + 1) begin
      a = i; men = 1; #50 clk = 1; #50 clk = 0;
      $display("R %0d %b", i, q);
      a = ~a; men = 0; #50 clk = 1; #50 clk = 0;
      $display("H %0d %b", i, q);
    end
    $finish;
  end
endmodule
"""
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "bench.v").write_text(bench, encoding="utf-8")
        made = subprocess.run(["iverilog", "-g2012", "-gspecify", "-Wall", "-o", "sim", "bench.v", str(Path(path).resolve())],
                              cwd=folder, capture_output=True, text=True)
        if made.returncode:
            return [f"Icarus Verilog rejects the model: {made.stderr.strip()[:300]}"]
        text = subprocess.run(["vvp", "sim"], cwd=folder, capture_output=True, text=True, timeout=1800).stdout
    errors, seen = [], {"R": 0, "H": 0}
    for kind, address, bits in re.findall(r"^([RH]) (\d+) (\S+)$", text, re.M):
        seen[kind] += 1
        expected = f"{rom.value(int(address)):0{rom.bits}b}"
        if bits != expected:
            what = "address" if kind == "R" else "output not held after address"
            errors.append(f"{what} {address}: expected {expected}, found {bits}")
    if seen != {"R": count, "H": count}:
        errors.append(f"the simulation returned {seen} reads instead of {count}")
    return errors


def verilog_ports(path, rom) -> dict:
    text = path.read_text(encoding="utf-8")
    module = re.search(rf"module\s+{rom.name}\s*\((.*?)\);", text, re.S)
    if not module:
        return {}
    ports = {}
    for direction, high, name in re.findall(r"(input|output|inout)\s+(?:\[(\d+):0\]\s*)?(\w+)", module[1]):
        ports[name] = (direction, int(high) + 1 if high else 1)
    return ports


def lef_macro(path) -> dict:
    text = re.sub(r"#.*", "", path.read_text(encoding="utf-8"))
    macro = {"name": re.search(r"^MACRO (\S+)", text, re.M)[1], "pins": {}, "obs": []}
    macro["size"] = tuple(round(float(v) * 1000) for v in re.search(r"SIZE ([\d.]+) BY ([\d.]+)", text).groups())

    def boxes(body):
        found, layer = [], None
        for item in re.finditer(r"LAYER (\S+) ;|RECT ([\d.-]+) ([\d.-]+) ([\d.-]+) ([\d.-]+) ;", body):
            if item[1]:
                layer = item[1].lower()
            else:
                found.append((layer, kdb.Box(*(round(float(v) * 1000) for v in item.groups()[1:]))))
        return found
    for pin, body in re.findall(r"^  PIN (\S+)\n(.*?)^  END \1$", text, re.M | re.S):
        port = "".join(re.findall(r"PORT(.*?)\bEND\b", body, re.S))
        macro["pins"][pin] = (re.search(r"DIRECTION (\w+)", body)[1].lower(), boxes(port))
    macro["obs"] = boxes(re.search(r"^  OBS\n(.*?)^  END$", text, re.M | re.S)[1])
    return macro


def expected_ports(rom) -> dict:
    return {"A_CLK": ("input", 1), "A_MEN": ("input", 1), "A_ADDR": ("input", rom.address_bits),
            "A_DOUT": ("output", rom.bits), "VDD": ("inout", 1), "VSS": ("inout", 1)}


def _scalar(ports) -> set:
    single = {n for n in ports if n.startswith("A_CLK") or n.startswith("A_MEN") or n in ("VDD", "VSS")}
    out = {(n, ports[n][0]) for n in single}
    for name in set(ports) - single:
        out |= {(f"{name}[{i}]", ports[name][0]) for i in range(ports[name][1])}
    return out


def check_lef(path, layout, rom) -> list[str]:
    macro, errors = lef_macro(path), []
    top = layout.cell(rom.name)
    if macro["name"] != rom.name:
        errors.append(f"the macro is called {macro['name']}")
    box = kdb.Region(top.shapes(layout.layer(*LAYERS["boundary"]))).bbox()
    if (box.left, box.bottom) != (0, 0) or macro["size"] != (box.width(), box.height()):
        errors.append(f"size {macro['size']} differs from the layout boundary {box}")
    pins = {(n, d) for n, (d, _) in macro["pins"].items()}
    if pins != _scalar(expected_ports(rom)):
        errors.append(f"pins differ: {sorted(pins ^ _scalar(expected_ports(rom)))[:4]}")
    label_layers = {"metal1": (8, 25), "metal2": (10, 25), "metal3": (30, 25), "metal4": (50, 25)}
    covered = {metal: kdb.Region() for metal in label_layers}
    for metal, shape in macro["obs"]:
        covered[metal].insert(shape)
    metals = {m: kdb.Region(top.begin_shapes_rec(layout.layer(*LAYERS[m]))).merged() for m in label_layers}
    for name, (_, shapes) in macro["pins"].items():
        labeled = 0
        if not shapes:
            errors.append(f"pin {name} has no shape")
        for metal, shape in shapes:
            covered[metal].insert(shape)
            if not (kdb.Region(shape) - metals[metal]).is_empty():
                errors.append(f"pin {name} covers {metal} that is not drawn")
            texts = [s.text_string for s in top.shapes(layout.layer(*label_layers[metal])).each_touching(shape)
                     if s.is_text()]
            if set(texts) - {name}:
                errors.append(f"pin {name} sits on the label {texts}")
            labeled += bool(texts)
        if labeled != len(shapes):
            errors.append(f"pin {name}: {len(shapes) - labeled} shapes carry no label in the layout")
        for metal, shape in macro["obs"]:
            if any(metal == m and shape.overlaps(s) for m, s in shapes):
                errors.append(f"an obstruction covers pin {name}")
    for metal, region in metals.items():
        if not (region - covered[metal].merged()).is_empty():
            errors.append(f"{metal} is neither pin nor obstruction near {(region - covered[metal]).bbox()}")
    return errors


def _groups(text, name):
    """Bodies of all Liberty groups with this name, as (argument, body)."""
    found = []
    for m in re.finditer(rf"\b{name}\s*\(([^()]*)\)\s*\{{", text):
        depth, i = 1, m.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        found.append((m[1].strip().strip('"'), text[m.end():i - 1]))
    return found


def check_liberty(path, macro, rom, corner) -> list[str]:
    text, errors = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S), []
    cells = _groups(text, "cell")
    if [c for c, _ in cells] != [rom.name]:
        return [f"cells are {[c for c, _ in cells]}"]
    if corner not in _groups(text, "library")[0][0]:
        errors.append(f"the library name does not carry the corner {corner}")
    body = cells[0][1]
    area = float(re.search(r"\barea\s*:\s*([\d.]+)", body)[1])
    size = macro["size"][0] * macro["size"][1] / 1e6
    if abs(area - size) > 0.01:
        errors.append(f"area {area} differs from the LEF size {size:.3f}")
    widths = {n: int(re.search(r"bit_width\s*:\s*(\d+)", b)[1]) for n, b in _groups(text, "type")}
    ports = {}
    for name, b in _groups(body, "bus"):
        ports[name] = (re.search(r"direction\s*:\s*(\w+)", b)[1], widths[re.search(r"bus_type\s*:\s*(\w+)", b)[1]])
    for name, b in _groups(body, "pin"):
        ports[name] = (re.search(r"direction\s*:\s*(\w+)", b)[1], 1)
    for name, _ in _groups(body, "pg_pin"):
        ports[name] = ("inout", 1)
    if ports != expected_ports(rom):
        errors.append(f"pins differ: {ports}")
    if not re.search(r"timing_type\s*:\s*rising_edge", dict(_groups(body, "bus")).get("A_DOUT", "")):
        errors.append("A_DOUT has no clock-to-output arc")
    numbers = [float(v) for name in ("cell_rise", "cell_fall", "rise_transition", "fall_transition")
               for _, b in _groups(body, name) for v in re.findall(r"-?[\d.]+(?=[,\"])", b[b.index("values"):])]
    if not numbers or min(numbers) <= 0:
        errors.append("a delay or transition is missing or not positive")
    return errors
