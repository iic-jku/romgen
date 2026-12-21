#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Builds the ROM, hardens the example chip around it with LibreLane, and reads
# the ROM back from the finished netlist and layout.
# Usage: run.sh <ihp-sg13g2|ihp-sg13cmos5l> <work directory>
set -euo pipefail

pdk=${1:?PDK}
work=${2:?work directory}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export PYTHONPATH="$here/../..${PYTHONPATH:+:$PYTHONPATH}"
scl=${pdk#ihp-}_stdcell

mkdir -p "$work"
cd "$work"
cp "$here"/{config.yaml,pdn_sg13g2.tcl,reader.v,reader_tb.v,rom.bin} .
cp "$here/rom_${pdk#ihp-}.yaml" rom.yaml

echo "[INFO] Building the ROM"
python3 -m romgen build rom.yaml -o build

echo "[INFO] Hardening the chip"
rm -rf runs/example
librelane --pdk-root "${PDK_ROOT:?}" --pdk "$pdk" --scl "$scl" --run-tag example --manual-pdk config.yaml

final=runs/example/final
echo "[INFO] Reading the ROM back from the gate-level netlist"
iverilog -g2012 -DFUNCTIONAL -DUSE_POWER_PINS -o reader_tb reader_tb.v "$final/pnl/reader.pnl.v" \
    build/verilog/example_rom.v "$PDK_ROOT/$pdk/libs.ref/$scl/verilog/$scl.v" \
    "$PDK_ROOT/$pdk/libs.ref/$scl/verilog/${scl%_stdcell}_udp.v"
vvp -n reader_tb
xxd -p -c1 rom.bin | cmp - read.hex

echo "[INFO] Reading the ROM back from the chip layout"
python3 -m romgen_check chip rom.yaml "$final/gds/reader.gds"
echo "[INFO] Example $pdk passed."
