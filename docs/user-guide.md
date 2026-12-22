# User guide

All commands run in the IIC-OSIC-TOOLS container. `romgen` needs its KLayout, Magic, OpenROAD, OpenSTA, Yosys, VACASK and Icarus Verilog, Netgen for `--lvs netgen`, and the PDKs below `$PDK_ROOT`.

## Configuration

```yaml
name: boot_rom         # macro name, a plain identifier
pdk: ihp-sg13g2        # or ihp-sg13cmos5l
content: boot.bin      # relative to this file
words: 1024            # 32 to 8192
bits: 32               # 1 to 64
byte_order: little     # or big, for words of more than one byte
fill: 0                # value of the words after the end of the file
mux: 16                # optional: 4, 8, 16 or 32 bitlines per output bit
```

- Each word takes `ceil(bits / 8)` bytes of the file. A file that is too long, ends inside a word, or sets bits above the word width is an error.
- A macro has at most 256 rows and 512 data columns, so 128 kbit. `romgen` picks the `mux` with the smallest estimated area if the key is missing. A larger `mux` makes the macro wider and lower.
- Unknown keys are errors.

## Build

```bash
romgen build boot_rom.yaml -o boot_rom
```

Without an installed package, use `python3 -m romgen` from the repository root.

| Option | Effect |
|---|---|
| `-o <directory>` | Output directory. Default: the macro name, next to the configuration |
| `--no-signoff` | Skip DRC and LVS. The content check always runs |
| `--lvs netgen` | LVS with Magic and Netgen instead of the KLayout deck |
| `--lvs klayout-stock` | LVS with the unchanged KLayout runner of the PDK, slow on wide arrays |
| `--keep` | Keep the directory `work` in the output directory, with all tool logs |

| Output | Content |
|---|---|
| `gds/`, `lef/`, `lib/` | Layout, abstract, and Liberty files for the three standard cell corners |
| `verilog/<name>.v`, `verilog/<name>_bb.v` | Simulation model with timing, and ports only |
| `cdl/`, `spice/` | Netlist for LVS and simulation |
| `librelane/<name>.yaml` | `MACROS` entry to copy into a LibreLane configuration |
| `report.md`, `manifest.json` | Size, timing, internal margins, check results, content hash |

A build that fails a check exits with code 1 and leaves a file `FAILED` in the output directory. Do not use the views of such a build.

The default LVS runs the KLayout deck of the PDK behind a short script, `romgen/fast.lvs`. It takes 11 s for 1000 words of 32 bits, where the unchanged runner takes 40 min, and about 70 s for 128 kbit, where the unchanged runner had no result after more than 3 hours. The script changes how the deck gets its result, not what it compares: extraction sees the source and drain only next to the gate, MOS types that the layout does not have are skipped, and the open drains of identical transistors are joined on both sides before the comparison. The areas and perimeters of source and drain in the extracted netlist (`AS`, `AD`, `PS`, `PD`) are therefore not the real ones. LVS does not compare them. `--lvs netgen` uses the Magic and Netgen files of the PDK, as an independent second check.

## Ports and timing

| Pin | Direction | Function |
|---|---|---|
| `A_CLK` | input | A rising edge starts a read |
| `A_MEN` | input | Read enable, sampled with the clock |
| `A_ADDR` | input | Address, sampled with the clock |
| `A_DOUT` | output | Data. Changes after the clock-to-output delay and holds until the next read |
| `VDD`, `VSS` | supply | 1.2 V |

- The read is self-timed. The falling clock edge has no function, only the minimum pulse widths apply.
- An address beyond the last word reads 0.
- `A_DOUT` is undefined until the first read, `x` in the Verilog model.
- The control has no reset. It can start one read by itself at power-up, which ends without a clock. Keep `A_MEN` low until the supply is up and one minimum period has passed.

## LibreLane

Copy the entries of `librelane/<name>.yaml` into the chip configuration and set the instance name, the location and the supply nets. [examples/reader](../examples/reader) is a complete design. `examples/reader/run.sh <pdk> <work directory>` builds the ROM, hardens the chip and reads the ROM back from the netlist and the layout.

- **Supply:** the macro has vertical `Metal4` straps `VDD` and `VSS`. On `ihp-sg13cmos5l` the default grid of LibreLane connects them. On `ihp-sg13g2` it does not, since the chip straps are vertical too. [pdn_sg13g2.tcl](../examples/reader/pdn_sg13g2.tcl) adds horizontal `Metal5` stripes over the ROM. Copy it, change the cell name, and set `PDN_CFG`.
- **Magic DRC:** set `RUN_MAGIC_DRC: false`. The bit cell uses the 0.05 um contact enclosure that the rule `Cnt.c` allows inside `DigiBnd`. The KLayout deck of the PDK checks this, the Magic deck does not know the exception and reports every such contact.
- **Density:** a ROM alone is below the minimum density of most layers, so the density check belongs on the filled chip. The fill script of the PDK corrects all layers except `Metal3` on the two example chips: they reach 32 % where rule `M3.j` asks for 35 %, with 14 % over the ROM. A larger chip dilutes the ROM. Otherwise add `Metal3` outside the ROM.

## Content checker

`romgen_check` is a separate package that shares no layout or mapping code with the generator. `romgen build` runs it. It also runs on its own, with exit code 1 on any mismatch:

```bash
romgen-check macro boot_rom.yaml boot_rom      # all views of a build against the binary file
romgen-check chip boot_rom.yaml chip.gds       # the ROM inside a finished chip layout
romgen-check cont-only old.gds new.gds         # a content update changes the Cont mask only
```

Run the `chip` check on the final GDS before tape-out. It finds a chip that was built with an old version of the ROM.

`cont-only` holds for two builds with the same name, PDK, words, bits and `mux`.

## Limits

- Nothing has been proven in silicon.
- The timing model has been verified against a simulation of the extracted layout, not against measured silicon. The assumptions are listed in the design document.
