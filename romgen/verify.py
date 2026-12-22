# SPDX-License-Identifier: Apache-2.0
"""Wrappers of the PDK KLayout DRC and LVS runners, and LVS with Magic and Netgen.

The exit code decides. The log is scanned for the verdict as well, so a run
that dies early or writes no report never counts as a pass.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TIMEOUT = 900  # s, a mismatch can keep the LVS comparison busy for very long
ATTEMPTS = 3
FAST = Path(__file__).resolve().parent / "fast.lvs"


@dataclass
class Result:
    ok: bool
    rules: list
    log: Path


def _run(cmd, run_dir: Path, log_name: str):
    run_dir.mkdir(parents=True, exist_ok=True)
    log = run_dir / log_name
    # Own process group: the runner starts KLayout through a shell.
    proc = subprocess.Popen([*map(str, cmd)], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        text, code = proc.communicate(timeout=TIMEOUT)[0], proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        text, code = proc.communicate()[0] + f"\n[ERROR] stopped after {TIMEOUT} s\n", 1
    log.write_text(text, encoding="utf-8")
    return code, text, log


def _run_retry(cmd, run_dir: Path, log_name: str, last=()):
    """Repeat a run that ended in a KLayout crash. A verdict is never repeated.

    KLayout 0.30.14 sporadically dies with signal 11 in multi-threaded DRC.
    The last attempt gets the extra arguments `last`.
    """
    for attempt in range(1, ATTEMPTS + 1):
        code, text, log = _run([*cmd, *(last if attempt == ATTEMPTS else ())], run_dir, log_name)
        if "Signal number: 11" not in text or attempt == ATTEMPTS:
            return code, text, log
        crash = log.with_suffix(f".crash{attempt}.log")
        log.replace(crash)
        print(f"[WARNING] KLayout crashed, attempt {attempt} of {ATTEMPTS}, see {crash}")


def drc(tech, gds: Path, top: str, run_dir: Path) -> Result:
    code, text, log = _run_retry(
        [sys.executable, tech.root / tech.drc_runner, f"--path={gds}", f"--topcell={top}",
         f"--run_dir={run_dir}", "--no_density"], Path(run_dir), "drc.log",
        last=["--density_thr=1"])  # threads of the maximum rules too, not only of the density rules
    found = re.search(r"Violated rules are : \{(.*?)\}", text)
    rules = re.findall(r"'([^']+)'", found.group(1)) if found else []
    return Result(code == 0 and "Check Passed" in text and not rules, rules, log)


def lvs(tech, gds: Path, cdl: Path, top: str, run_dir: Path) -> Result:
    """The deck of the PDK behind fast.lvs, which removes the parts that grow with the array width."""
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    deck = run_dir / "deck.lvs"
    deck.write_text(f"{FAST.read_text(encoding='utf-8')}\n# %include {tech.root / tech.lvs_deck}\n", encoding="utf-8")
    switches = {"input": Path(gds).resolve(), "schematic": Path(cdl).resolve(), "topcell": top, "run_mode": "deep",
                "disable_tap_extraction": "true", "report": run_dir / f"{top}.lvsdb", "log": run_dir / f"{top}.log",
                "target_netlist": run_dir / f"{top}_extracted.cir"}
    return _klayout_verdict(["klayout", "-b", "-r", deck, *(a for k, v in switches.items() for a in ("-rd", f"{k}={v}"))],
                            run_dir)


def lvs_stock(tech, gds: Path, cdl: Path, top: str, run_dir: Path) -> Result:
    """The unchanged LVS runner of the PDK. Takes hours on wide arrays."""
    return _klayout_verdict(
        [sys.executable, tech.root / tech.lvs_runner, f"--layout={gds}", f"--netlist={cdl}", f"--topcell={top}",
         f"--run_dir={run_dir}", "--run_mode=deep", "--disable_tap_extraction"], Path(run_dir))


def _klayout_verdict(cmd, run_dir: Path) -> Result:
    code, text, log = _run_retry(cmd, run_dir, "lvs.log")
    match = re.search(r"netlists match", text, re.I) and not re.search(r"don't match|do not match", text, re.I)
    return Result(code == 0 and bool(match), [], log)


def lvs_netgen(tech, gds: Path, cdl: Path, top: str, run_dir: Path) -> Result:
    """Extraction with Magic, comparison with Netgen, independent of the KLayout deck."""
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    report, log = run_dir / "netgen.out", run_dir / "lvs.log"
    report.unlink(missing_ok=True)
    tools = tech.root / "libs.tech"
    shutil.copyfile(cdl, run_dir / "source.spice")  # Netgen goes by the suffix
    # Flat, because the bit cells share nets with their neighbors.
    (run_dir / "extract.tcl").write_text(
        f"gds flatten true\ngds read {Path(gds).resolve()}\nload {top}\nflatten flat\nload flat\n"
        "extract do local\nextract no all\nextract all\next2spice lvs\next2spice cthresh infinite\n"
        "ext2spice -o layout.spice\nquit -noprompt\n", encoding="utf-8")
    text = ""
    for command in (["magic", "-dnull", "-noconsole", "-rcfile", tools / "magic" / f"{tech.root.name}.magicrc",
                     "extract.tcl"],
                    ["netgen", "-batch", "lvs", "layout.spice flat", f"source.spice {top}",
                     tools / "netgen" / f"{tech.root.name}_setup.tcl", report.name]):
        try:
            done = subprocess.run([str(c) for c in command], cwd=run_dir, stdin=subprocess.DEVNULL, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
            text, code = text + done.stdout, done.returncode
        except subprocess.TimeoutExpired:
            text, code = text + f"\n[ERROR] stopped after {TIMEOUT} s\n", 1
        if code:
            break
    log.write_text(text, encoding="utf-8")
    verdict = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
    ok = (code == 0 and "Final result: Circuits match uniquely.\n" in verdict
          and "Cell pin lists are equivalent." in verdict and "roperty errors" not in verdict)
    return Result(ok, [], log)


LVS = {"klayout": lvs, "klayout-stock": lvs_stock, "netgen": lvs_netgen}
