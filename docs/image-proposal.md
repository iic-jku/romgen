# Proposal: add romgen to the IIC-OSIC-TOOLS image

`romgen` builds mask ROM macros for `ihp-sg13g2` and `ihp-sg13cmos5l` from a binary file, with all views for LibreLane. The SG13 PDKs ship SRAM macros but no ROM and no ROM generator.

## What it needs

- Pure Python package with the commands `romgen` and `romgen-check`. Dependencies: `klayout`, `numpy`, `PyYAML`, all in the image already.
- Tools it calls: OpenROAD, OpenSTA, Yosys, VACASK, Magic, KLayout, Icarus Verilog, and Netgen for an optional second LVS, all in the image already.
- No compiled parts, so there is nothing to build per architecture.

## Changes to the image

- One pinned `pip` install line in `install_eda.sh`. `romgen` is on PyPI since version 0.1.0.
- One line in the tool list of the README, section 3.
- One regression test: a build of a 64 x 8 ROM with DRC, LVS and content check, about 2 minutes. The files in `tests/ci/` can be used.

## Dependencies on image versions

Developed and tested with image `2026.12`. A newer KLayout, OpenROAD or PDK can change the result, so the regression test should run DRC and LVS and not only the generator.
