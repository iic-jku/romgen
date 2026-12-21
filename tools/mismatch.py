#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Monte Carlo simulation of the self-timed read.

Device mismatch applies to the array, the wordline drivers, the column mux and
the sense inverters. The standard cells have no mismatch model in this setup.

usage: mismatch.py <rom.yaml> <output directory of a build with --keep> [runs] [corner]
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from romgen import config, plan as planning, tech as technology  # noqa: E402
from romgen.char import deck  # noqa: E402

LIMIT = 6  # standard deviations


def main(config_path, output, runs=100, corner="slow_1p08V_125C") -> int:
    cfg = config.load(config_path)
    plan, tech = planning.choose(cfg.words, cfg.bits, cfg.mux), technology.load(cfg.pdk)
    work = Path(output).resolve() / "work"

    def margins(seed):
        case = deck.Case(reads="A", period=15e-9, step=1e-11, mismatch=seed)
        w = deck.simulate(plan, tech, cfg.name, work, corner, case, f"mismatch_{corner}_{seed}")
        start = w.info["edges"][0]
        data, closes = w.cross("out", 0.5, True, start), w.cross("le", 0.5, False, start)
        if data is None or closes is None:
            raise RuntimeError(f"run {seed} did not finish the read")
        return closes - data, w.cross("out", 0.5, False, closes) - closes
    with ThreadPoolExecutor(6) as pool:
        table = np.array(list(pool.map(margins, range(1, int(runs) + 1)))) * 1e9
    failed = 0
    for name, values in zip(("data before latch closes", "data after latch closes"), table.T):
        mean, sd = values.mean(), values.std(ddof=1)
        failed += mean / sd < LIMIT
        print(f"[INFO] {name}: mean {mean:.3f} ns, sd {sd:.3f} ns, min {values.min():.3f} ns, {mean / sd:.1f} sigma")
    print(f"[{'ERROR' if failed else 'INFO'}] {cfg.name} {corner}: {runs} runs, {'FAILED' if failed else 'passed'}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
