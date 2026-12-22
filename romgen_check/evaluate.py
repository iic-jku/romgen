# SPDX-License-Identifier: Apache-2.0
"""Reads every address of a netlist, from the address pins to the output pins.

The periphery is evaluated in the state "wordline on": registers pass their
input, latches are open, delay cells are wires. The core is evaluated at
switch level.
"""

import re

import numpy as np

AND = lambda *v: np.logical_and.reduce(v)
OR = lambda *v: np.logical_or.reduce(v)


def _gate(kind, p):
    """Output pin and function of a standard cell, inputs from p."""
    base = re.sub(r"_\d+$", "", kind)
    if base in ("buf", "dlygate4sd1", "dlygate4sd2", "dlygate4sd3"):
        return "X", ["A"], lambda a: a
    if base == "inv":
        return "Y", ["A"], lambda a: ~a
    if base == "tiehi":
        return "L_HI", [], None
    if base == "tielo":
        return "L_LO", [], None
    if m := re.fullmatch(r"(and|or|nand|nor)(\d)(b?)", base):
        pins = list("ABCD"[:int(m[2])])
        if m[3]:  # one inverted input: A_N for nand and and, the last one for nor
            pins = [q + "_N" if q + "_N" in p else q for q in pins]
        inner = AND if "and" in m[1] else OR
        invert = m[1].startswith("n")

        def function(*v):
            v = [~x if q.endswith("_N") else x for q, x in zip(pins, v)]
            return ~inner(*v) if invert else inner(*v)
        return ("Y" if invert else "X"), pins, function
    if base == "xor2":
        return "X", ["A", "B"], lambda a, b: a ^ b
    if base == "xnor2":
        return "Y", ["A", "B"], lambda a, b: ~(a ^ b)
    if base == "mux2":
        return "X", ["A0", "A1", "S"], lambda a, b, s: np.where(s, b, a)
    if base == "a21oi":
        return "Y", ["A1", "A2", "B1"], lambda a, b, c: ~(a & b | c)
    if base == "a21o":
        return "X", ["A1", "A2", "B1"], lambda a, b, c: a & b | c
    if base == "o21ai":
        return "Y", ["A1", "A2", "B1"], lambda a, b, c: ~((a | b) & c)
    if base == "a22oi":
        return "Y", ["A1", "A2", "B1", "B2"], lambda a, b, c, d: ~(a & b | c & d)
    if base == "a221oi":
        return "Y", ["A1", "A2", "B1", "B2", "C1"], lambda a, b, c, d, e: ~(a & b | c & d | e)
    if base in ("dfrbpq", "dlhq"):
        return "Q", ["D"], lambda d: d
    if base == "dfrbp":
        return "Q", ["D"], lambda d: d
    if base.startswith(("fill", "decap", "antennanp")):
        return None, [], None
    raise ValueError(f"no function known for the cell {kind}")


def read_all(netlist, rom, prefix):
    """A_DOUT per address as a list of integers, plus a list of structural errors."""
    count = 2 ** rom.address_bits
    addresses = np.arange(count)
    ones, zeros = np.ones(count, bool), np.zeros(count, bool)
    value = {f"A_ADDR[{i}]": (addresses >> i & 1).astype(bool) for i in range(rom.address_bits)}
    value |= {"A_CLK": ones, "A_MEN": ones, "VDD": ones, "VSS": zeros}
    todo, errors, driven = [], [], set(value)
    for kind, pins in netlist.cells:
        kind = kind.removeprefix(prefix + "_")
        for supply in ("VDD", "VSS"):
            if pins.get(supply) != supply:
                errors.append(f"{supply} of a {kind} is on {pins.get(supply)}")
        output, inputs, function = _gate(kind, pins)
        if output is None:
            continue
        net = pins[output]
        if net in driven:
            errors.append(f"net {net} has two drivers")
        driven.add(net)
        if function is None:
            value[net] = ones if kind.startswith("tiehi") else zeros
        else:
            todo.append((net, [pins[q] for q in inputs], function))
    core = _Core(netlist.devices)
    todo.append((None, sorted(core.inputs), core))
    while todo:
        waiting = []
        for net, inputs, function in todo:
            if all(n in value for n in inputs):
                if net is None:
                    value |= function(value, errors)
                else:
                    value[net] = function(*(value[n] for n in inputs))
            else:
                waiting.append((net, inputs, function))
        if len(waiting) == len(todo):
            missing = sorted({n for _, inputs, _ in todo for n in inputs if n not in value})
            errors.append(f"undriven nets: {', '.join(missing[:5])}")
            return [None] * count, errors
        todo = waiting
    data = np.zeros(count, object)
    for bit in range(rom.bits):
        net = f"A_DOUT[{bit}]"
        if net not in value:
            errors.append(f"{net} is not driven")
            continue
        data += value[net].astype(object) * (1 << bit)
    constant = sum(all(rom.value(a) >> bit & 1 for a in range(count)) for bit in range(rom.bits))
    if core.replica_missing(constant):
        errors.append("the replica does not end every read")
    return [int(d) for d in data], errors


class _Core:
    """Wordline inverters, NOR array, column mux and sense inverters."""

    def __init__(self, devices):
        up, down, passes = {}, {}, []
        for kind, d, g, s in devices:
            if s in ("VDD", "VSS"):
                d, s = s, d
            if s in ("VDD", "VSS"):
                continue  # both ends on a supply: tied off
            if d == ("VDD" if kind == "p" else "VSS"):
                (up if kind == "p" else down).setdefault(s, set()).add(g)
            elif kind == "n":
                passes.append((d, g, s))
        self.inverters = {n: next(iter(g)) for n, g in down.items() if up.get(n) == g and len(g) == 1}
        self.passes = [(a, g, b) for a, g, b in passes]
        self.pull = {n: g - {"VSS"} for n, g in down.items() if n not in self.inverters}
        self.precharged = {n for n in up if n not in self.inverters}
        gates = set(self.inverters.values()) | {g for _, g, _ in self.passes} | {g for v in up.values() for g in v}
        internal = set(self.inverters) | self.precharged | {n for a, _, b in self.passes for n in (a, b)}
        self.inputs = {g for g in gates if g not in internal and g not in ("VDD", "VSS")}
        self.sense = {n: g for n, g in self.inverters.items() if g in self.precharged}
        self.inputs |= {g for n, g in self.inverters.items() if n not in self.sense}

    def __call__(self, value, errors):
        wordlines = [n for n in self.inverters if n not in self.sense]
        on = np.array([~value[self.inverters[n]] for n in wordlines]).T  # address x wordline
        if not (on.sum(axis=1) == 1).all():
            errors.append(f"address {int(np.nonzero(on.sum(axis=1) != 1)[0][0])} does not select exactly one row")
        index = {n: i for i, n in enumerate(wordlines)}
        # Net connected to each data line through the column mux, per address.
        low = {}
        for a, gate, b in self.passes:
            line, bitline = (a, b) if a in self.sense.values() else (b, a)
            if line not in self.sense.values():
                errors.append(f"pass transistor between {a} and {b} leads to no sense inverter")
                continue
            low.setdefault(line, []).append((gate, bitline))
        out = {}
        for net, line in self.sense.items():
            pulled = np.zeros(on.shape[0], bool)
            selected = np.zeros(on.shape[0], int)
            for gate, bitline in low.get(line, []):
                rows = [index[g] for g in self.pull.get(bitline, ()) if g in index]
                falls = on[:, rows].any(axis=1) if rows else np.zeros(on.shape[0], bool)
                selected += value[gate]
                pulled |= value[gate] & falls
            if not (selected == 1).all():
                errors.append(f"{net} does not see exactly one bitline for every address")
            out[net] = pulled
        self.outputs = out
        return out

    def replica_missing(self, constant):
        """constant is the number of data bits that are 1 at every address, like the replica."""
        return sum(bool(v.all()) for v in self.outputs.values()) <= constant
