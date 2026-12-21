#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Transistor simulation of a complete ROM extracted from its layout.

Magic extracts the GDS with all wire capacitances. VACASK then reads a list of
addresses with the minimum period and pulse width of the Liberty view. The
words have to be right and the delays have to match the Liberty tables.

usage: verify_timing.py <rom.yaml> <output directory of the build> [corner]
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from romgen import config, tech as technology  # noqa: E402
from romgen.char import vacask  # noqa: E402
from romgen.char.characterize import LOAD, LOADS, SLEW, SLEWS  # noqa: E402
from romgen.char.deck import CORNERS, _pwl  # noqa: E402

TOLERANCE = 0.05
READS = 12


def extract(tech, gds: Path, name: str, folder: Path) -> list[str]:
    """Flat list of transistors and capacitors."""
    (folder / "extract.tcl").write_text(
        f"gds flatten true\ngds read {gds}\nload {name}\nflatten flat\nload flat\nextract do local\nextract all\n"
        "ext2spice lvs\next2spice cthresh 0\next2spice -o flat.spice\nquit -noprompt\n", encoding="utf-8")
    rc = tech.root / "libs.tech" / "magic" / f"{tech.root.name}.magicrc"
    subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", rc, "extract.tcl"], cwd=folder, capture_output=True,
                   timeout=3600, check=True, stdin=subprocess.DEVNULL)
    text = re.sub(r"\n\+", " ", (folder / "flat.spice").read_text(encoding="utf-8"))
    names, out = {}, []

    def net(n):
        if n in ("VDD", "VSS") or re.fullmatch(r"A_\w+(\[\d+\])?", n):
            return n
        return names.setdefault(n, f"n{len(names)}")
    for line in text.splitlines():
        f = line.split()
        if line[:1] == "C":
            out.append(f"{f[0]} {net(f[1])} {net(f[2])} {f[3]}")
        elif line[:1] == "X":
            plain = [x for x in f[1:] if "=" not in x]
            out.append(f"{f[0]} {' '.join(map(net, plain[:-1]))} {plain[-1]} " + " ".join(x for x in f if "=" in x))
    # Nets without a source or drain, such as fill metal, need a DC path.
    fixed = {n for e in out if e[0] == "X" for i, n in enumerate(e.split()[1:5]) if i != 1}
    floating = {n for e in out for n in e.split()[1:3 if e[0] == "C" else 5]} - fixed
    out += [f"Rdc_{n} {n} VSS 1e12" for n in sorted(floating) if not n.startswith("A_")]
    return out


def liberty_value(text, group, row, column):
    body = text[text.index(f"{group} ("):]
    rows = re.findall(r'"([^"]+)"', body[body.index("values"):body.index(");", body.index("values"))])
    return float(rows[row].split(",")[column])


def main(config_path, output, corner="slow_1p08V_125C") -> int:
    cfg = config.load(config_path)
    words = config.read_words(cfg)
    tech, output = technology.load(cfg.pdk), Path(output).resolve()
    lib = (output / "lib" / f"{cfg.name}_{corner}.lib").read_text(encoding="utf-8")
    number = lambda key: float(re.search(rf"{key} : ([\d.]+)", lib)[1])
    period, high = number("min_period") * 1e-9, number("min_pulse_width_high") * 1e-9
    section, vdd, temp = CORNERS[corner]
    ramp = SLEW / 0.6 * 1e-9
    # Alternate between far apart addresses, so that all address bits toggle.
    top = len(words) - 1
    reads = [a for i in range(READS // 2) for a in (i * 5 % (top + 1), top - i * 3 % (top + 1))]
    # Late enough for a read that starts by itself at power-up.
    edges = [20e-9 + i * period for i in range(len(reads))]
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        elements = extract(tech, output / "gds" / f"{cfg.name}.gds", cfg.name, folder)
        print(f"[INFO] {sum(e[0] == 'X' for e in elements)} transistors, "
              f"{sum(e[0] == 'C' for e in elements)} capacitors")
        clock = [(0, 0)]
        for t in edges:
            clock += [(t - ramp / 2, 0), (t + ramp / 2, vdd), (t + high - ramp / 2, vdd), (t + high + ramp / 2, 0)]
        elements += [f"Vdd VDD 0 {vdd}", "Vss VSS 0 0", f"Vclk A_CLK 0 {_pwl(clock)}", f"Vmen A_MEN 0 {vdd}"]
        for i in range((len(words) - 1).bit_length()):
            points = [(0, (reads[0] >> i & 1) * vdd)]
            for t, old, new in zip(edges, reads, reads[1:]):
                if (old ^ new) >> i & 1:
                    middle = t + period / 2
                    points += [(middle, (old >> i & 1) * vdd), (middle + ramp, (new >> i & 1) * vdd)]
            elements.append(f"Vad{i} A_ADDR[{i}] 0 {_pwl(points)}")
        elements += [f"Cload{b} A_DOUT[{b}] VSS {LOAD}p" for b in range(cfg.bits)]
        w = vacask.run(tech, elements, section, temp, f"tran step=1e-11 stop={edges[-1] + period} maxstep=0.2e-9",
                       ["A_CLK", *(f"A_DOUT[{b}]" for b in range(cfg.bits))], folder / "run", timeout=36000)
    errors, delays = 0, {"rise": [], "fall": []}
    t = w["time"]
    for i, (edge, address) in enumerate(zip(edges, reads)):
        before = edge + period + 0.3e-9 if i + 1 < len(reads) else t[-1]
        for b in range(cfg.bits):
            y = w[f"A_DOUT_{b}"] / vdd
            expected = words[address] >> b & 1
            if abs(np.interp(before, t, y) - expected) > 0.1:
                print(f"[ERROR] address {address} bit {b}: expected {expected}, found {np.interp(before, t, y):.2f}")
                errors += 1
            m = (t > edge + 0.3e-9) & (t < before)
            s, v = t[m], y[m]
            for name, hit in (("rise", (v[:-1] < 0.5) & (v[1:] >= 0.5)), ("fall", (v[:-1] > 0.5) & (v[1:] <= 0.5))):
                for k in np.nonzero(hit)[0]:
                    delays[name].append((s[k] + (0.5 - v[k]) / (v[k + 1] - v[k]) * (s[k + 1] - s[k]) - edge) * 1e9)
    for name, values in delays.items():
        if not values:
            print(f"[WARNING] no {name} edge in the addresses read")
            continue
        table = liberty_value(lib, f"cell_{name}", SLEWS.index(SLEW), LOADS.index(LOAD))
        error = max(values) / table - 1
        print(f"[INFO] {name}: {min(values):.3f} to {max(values):.3f} ns, Liberty {table:.3f} ns, {error:+.1%}")
        errors += abs(error) > TOLERANCE
    print(f"[{'ERROR' if errors else 'INFO'}] {cfg.name} {corner}: {len(reads)} reads at {period * 1e9:.3f} ns, "
          f"{'FAILED' if errors else 'passed'}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
