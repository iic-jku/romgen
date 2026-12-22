# SPDX-License-Identifier: Apache-2.0
import argparse
import subprocess
import sys
from pathlib import Path

from . import build, config, verify


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="romgen", description="Mask ROM generator for IHP SG13")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="build all views of a ROM")
    b.add_argument("config", type=Path)
    b.add_argument("-o", "--output", type=Path, help="default: <name> next to the configuration")
    b.add_argument("--no-signoff", action="store_true", help="skip DRC and LVS")
    b.add_argument("--lvs", choices=sorted(verify.LVS), default="klayout",
                   help="klayout-stock is the unchanged PDK runner, slow on wide arrays, default: klayout")
    b.add_argument("--keep", action="store_true", help="keep the work directory")
    args = parser.parse_args(argv)
    try:
        out = args.output or args.config.parent / config.load(args.config).name
        build.build(args.config, out, signoff=not args.no_signoff, keep=args.keep, lvs=args.lvs)
    except FileNotFoundError as err:
        print(f"[ERROR] {err.filename} not found, romgen needs the tools and PDKs of IIC-OSIC-TOOLS", file=sys.stderr)
        return 1
    except (config.ConfigError, RuntimeError, OSError, subprocess.SubprocessError) as err:
        print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
