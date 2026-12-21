# SPDX-License-Identifier: Apache-2.0
"""CDL for the leaf blocks. A 0-bit is a transistor with an open drain."""

from .layout.columns import SENSE_WN, SENSE_WP
from .layout.driver import WN, WP


def array_cdl(tech, bits, name="rom_array", drivers=False, mux=0) -> str:
    rows, cols = len(bits), len(bits[0])
    pins = [] if mux else [f"BL{c}" for c in range(cols)]
    pins += [f"{'IN' if drivers else 'WL'}{r}" for r in range(rows)] + ["VSS"]
    if drivers or mux:
        pins.append("VDD")
    if mux:
        pins += ["PCB", "PCS"] + [f"SEL{k}" for k in range(mux)] + [f"OUT{g}" for g in range(cols // mux)]
    out = [f".SUBCKT {name} " + " ".join(pins)]

    def mos(tag, drain, gate):
        out.append(f"M{tag} {drain} {gate} VSS VSS {tech.nmos} w=0.26u l=0.13u ng=1 m=1")

    for r, row in enumerate(bits):
        for c, bit in enumerate(row):
            mos(f"{r}_{c}", f"BL{c}" if bit else f"open_{r}_{c}", f"WL{r}")
    for d in range(4):  # two dummy rows at each end
        for c in range(cols):
            mos(f"d{d}_{c}", f"dopen_{d}_{c}", "VSS")
    for r in range(rows if drivers else 0):
        out.append(f"MN{r} WL{r} IN{r} VSS VSS {tech.nmos} w={WN:.2f}u l=0.13u ng=1 m=1")
        out.append(f"MP{r} WL{r} IN{r} VDD VDD {tech.pmos} w={WP:.2f}u l=0.13u ng=1 m=1")
    if mux:
        out += _columns(tech, cols, mux)
    out.append(".ENDS")
    return "\n".join(out) + "\n"


def _columns(tech, cols, mux) -> list[str]:
    out = []

    def mos(tag, model, d, g, s, width):
        bulk = "VDD" if model == tech.pmos else "VSS"
        out.append(f"M{tag} {d} {g} {s} {bulk} {model} w={width:.2f}u l=0.13u ng=1 m=1")

    for c in range(cols):
        for i in range(2):
            mos(f"PC{c}_{i}", tech.pmos, f"BL{c}", "PCB", "VDD", 0.26)
        mos(f"X{c}", tech.nmos, f"DL{c // mux}", f"SEL{c % mux}", f"BL{c}", 0.26)
    for g in range(cols // mux):
        mos(f"SN{g}", tech.nmos, f"OUT{g}", f"DL{g}", "VSS", SENSE_WN)
        mos(f"SP{g}", tech.pmos, f"OUT{g}", f"DL{g}", "VDD", SENSE_WP)
        mos(f"SC{g}", tech.pmos, f"DL{g}", "PCS", "VDD", SENSE_WP)
    return out
