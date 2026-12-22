# SG13 mask ROM generator: design and implementation plan

Status: approved and implemented 2026-12-21, with the `Cont`-only cell and Python as the language. Measured results are in [Results](#results). Sections before it describe the plan, with deviations noted.

## Goal

`romgen` turns a binary file into a mask ROM hard macro for the IHP SG13 family (`ihp-sg13g2` and `ihp-sg13cmos5l`), with every view that LibreLane and OpenROAD need. The number of words and the bit width are free parameters. Small area comes first, speed second. A separate checker proves that all views hold the content of the input file.

Generator and checker are written in Python, with layouts drawn through `klayout.db`. Everything runs inside IIC-OSIC-TOOLS without extra packages. The numbers below were taken in image `2026.12` (LibreLane 3.1.0.dev8, KLayout 0.30.14).

Not in version 1: more than one read port, multiple banks, error correction, redundancy, a 3.3 V variant, content encryption, routing over the array.

## Existing projects

No open ROM generator for SG13 was found. The closest candidates:

| Project | What it offers | Why it is not the base |
|---|---|---|
| [OpenRAM ROM compiler](https://github.com/VLSIDA/OpenRAM) (BSD-3) | NAND ROM from `.bin` or hex, GDS, LEF, SPICE, Verilog. Configurations for sky130 and gf180mcu | No SG13 technology and no Liberty for ROMs. A series stack is slower |
| [openram-ihp-port](https://github.com/bhagwat-rahul/openram-ihp-port) | One SG13G2 SRAM bit cell and some schematics | Has no ROM and no OpenRAM technology files yet |
| [openram-rom-libgen](https://github.com/EUB-RN/openram-rom-libgen) (BSD-3) | Liberty from ngspice for OpenRAM ROMs on sky130 | Tied to the OpenRAM netlist, but the measurement method is worth following |
| [Ankhdjet](https://github.com/mpai17/ankhdjet) (Apache-2.0) | Via-programmed NOR array on sky130 with LibreLane integration | Stores ternary weights for neural networks, 2.21 um² per cell, custom cells for sky130 only |
| [tt09-rom-test](https://github.com/smunaut/tt09-rom-test) (Apache-2.0) | Generated sky130 ROM macros, about 0.49 um² per bit for the 32 kbit core | Contains the finished layouts. The generator itself was not found |

Decision: write a new generator. Porting OpenRAM would need a full SG13 technology plus new ROM cells, and would still lack Liberty. Reused as ideas, not code: the characterization method of `openram-rom-libgen` and the bit-for-bit mask audit of Ankhdjet.

## ROM cell

### Options

| Cell | Area per bit | Content sits in | Verdict |
|---|---|---|---|
| **A. NOR, own drain per bit, drain contact present or absent** | **0.331 um²** (0.47 x 0.705) | `Cont` only | **Chosen**: new content changes one mask |
| B. NOR, transistor present or absent, shared drain | 0.226 um² (0.47 x 0.48) | `Activ` and `Cont` | Smallest, but new content changes two masks |
| C. NOR, each node contacted to bitline or ground | about 0.41 um² (estimate) | `Cont` only | Larger than A, and a bit depends on two contacts |
| D. NAND with metal shorts | about 0.26 um² or more (estimate) | `Metal1` | Slow series stack, content not in `Cont` |
| Standard-cell logic, random content | 1.2 to 2.1 um², before placement density | logic | Only sensible for very small ROMs |

The `SRAM` marker layer would allow a tighter contact enclosure. It is not used, since the rule manual lists that section as "Work in progress".

### Cell A

- One minimum-length `sg13_lv_nmos` (L 0.13 um, W 0.26 um) per bit, always present. A drain contact to the bitline means 1, no contact means 0.
- `Activ`, `GatPoly` and all metal layers are the same for every content of a given size. Only `Cont` changes, so a content update needs one new mask.
- Two neighboring rows share a horizontal `Activ` ground strip. Drains of the next two rows sit back to back, separated by 0.21 um, because each bit needs its own contact.
- `GatPoly` wordlines run horizontally, strapped in `Metal2`. Bitlines run vertically in `Metal1`.
- A strap column about every 16 bits connects the ground strip, stitches `Metal2` to the poly wordline and ties the substrate. The spacing is set by the voltage drop in the ground strip. The ties are also required by the 20 um latch-up rule `LU.b`.
- The cell uses the 0.05 um contact enclosure that the rule manual allows inside `DigiBnd`.

Trial result: 32 x 32 arrays with random, all-0 and all-1 content pass the PDK KLayout DRC on both PDKs (density checks off). A comparison of the all-0 and all-1 layouts shows a difference in `Cont` and in none of the other drawn array layers. The trial covers the bit array with wordlines and bitlines plus a substrate tie at both ends, not the strap columns, wordline stitches, periphery or LVS.

### Expected macro size

These are estimates from the cell size plus assumed periphery (25 um for the row side, 35 um for the column side, 1.5 um per strap column). Milestone 2 replaces them with real numbers.

| Words x bits | ROM estimate | Random content in standard cells at 70 % density | PDK SRAM macro |
|---|---|---|---|
| 256 x 8 | 3 400 um² | 6 300 um² | 17 500 um² |
| 1024 x 8 | 7 600 um² | 18 800 um² | 49 400 um² |
| 1024 x 32 | 21 200 um² | 57 400 um² | 140 200 um² |
| 4096 x 16 | 36 500 um² | not run | 257 600 um² |

Regular content synthesizes much smaller than random content, so it can be worth comparing both. The build report does not do this.

## Macro architecture

```
              precharge
 +---------+--------------------+
 | row     |                    |
 | decoder |  bit array with    |  replica
 | and WL  |  strap columns     |  column
 | drivers |                    |
 +---------+--------------------+
 | control |  column mux 4 to 32|
 | and     |  sense inverter    |
 | timing  |  output latch      |
 +---------+--------------------+
   A_CLK A_MEN A_ADDR    A_DOUT
```

- **Read**: a rising `A_CLK` with `A_MEN` high captures the address, ends precharge and raises one wordline. A contacted transistor pulls its bitline low.
- **Self timing**: a replica bitline with worst-case load ends the read, latches the output and restarts precharge. `A_DOUT` holds until the next read. The result does not depend on clock duty cycle, and bitlines never float for long at low clock rates.
- **Sensing**: full swing into a skewed inverter. No analog sense amplifier and no reference.
- **Interface**: pin names follow the PDK SRAM macros (`A_CLK`, `A_MEN`, `A_ADDR`, `A_DOUT`), one-cycle read, supply `VDD` and `VSS` at 1.2 V.
- **Custom leaf cells**: bit cell, strap, array edge, wordline driver, precharge, column mux and sense. They must match the array pitch. Predecoder, control and output latches use `sg13g2_stdcell` or `sg13cmos5l_stdcell`.

Bitline simulation with extracted wiring (0.14 fF per cell, Magic) and drain junctions from the layout: the bitline falls to 30 % of VDD 0.9 ns after the wordline with 128 rows and 1.7 ns with 256 rows, at 1.08 V, 125 °C, slow. Wordline slope, ground strip resistance and the column mux are not included yet. A bitline that must stay high loses about 90 mV in 20 ns with 256 rows at 1.32 V, 125 °C, fast, which the self-timed read keeps well inside its margin.

### Supported range

- 32 to 8192 words, any count. Unused addresses in the last rows read as 0.
- 1 to 64 bits, any width.
- At most 256 rows and 512 columns, so 128 kbit per macro. The column mux is 4, 8, 16 or 32, and 8192 words need 32. The tool rejects larger requests and picks the column mux with the smallest area, or takes `mux` from the user. The planned aspect ratio option was not built, since `mux` sets the shape.

## Input

```yaml
name: boot_rom
pdk: ihp-sg13g2        # or ihp-sg13cmos5l
content: boot.bin
words: 1024
bits: 32
byte_order: little
fill: 0                # words after the end of the file
```

Each word takes `ceil(bits / 8)` bytes. A file that is too long, or that sets bits above the word width, is an error. Data is never cut silently.

## Outputs

| View | Made by | Used by |
|---|---|---|
| `gds/<name>.gds` | KLayout Python API | stream-out, DRC, LVS |
| `lef/<name>.lef` | written from the finished GDS | floorplan, placement, routing |
| `lib/<name>_<corner>.lib` | VACASK simulation, OpenSTA for setup and hold | synthesis and STA |
| `verilog/<name>.v` | content and timing | RTL and gate-level simulation |
| `verilog/<name>_bb.v` | ports only | synthesis, lint |
| `cdl/<name>.cdl`, `spice/<name>.spice` | same netlist model as the layout | LVS, simulation |
| `librelane/<name>.yaml` | template | ready `MACROS` entry and PDN connection |
| `manifest.json`, `report.md` | build step | content hash, versions, area, timing, check results |

- **LEF**: signal pins on `Metal2` at the bottom edge and supply straps on `Metal4`, as in the PDK SRAM macros. Both PDKs have these layers. Obstructions come from the real metal, read through the hierarchy, and leave room for the parent supply grid to land.
- **Liberty corners**: `slow_1p08V_125C`, `typ_1p20V_25C`, `fast_1p32V_m40C`, the same as the standard cells. Contents: clock-to-output, setup, hold, minimum pulse width, minimum period, pin capacitance, read energy and leakage.
- **Characterization**: VACASK simulates the routed periphery cell by cell, the simulated columns with extracted array capacitances and worst-case content, and lumped loads for the rest. Timing does not depend on the stored data. The standard cells are extracted from the library layout with Magic, since the netlists of the library contain no wiring. Simulation of the whole extracted macro validates this, see [Timing accuracy](#timing-accuracy).

## Content checker

`romgen_check` is its own package. It does not import the generator's layout or bit-mapping code, so one mapping bug cannot hide in both. The physical bit map is a written specification that both sides implement.

| Check | Method |
|---|---|
| `.bin` vs GDS, geometry | Read the drain contacts from the GDS, rebuild every bit, compare all of them. Also check that every bit has its transistor |
| Content update | Compare the new GDS with the previous one and fail if any mask layer other than `Cont` differs. Text labels such as the content hash are exempt |
| `.bin` vs GDS, electrical | Extract the transistor netlist from the GDS, then evaluate decoder and column mux for every address up to the output pin. This finds swapped address or data lines |
| `.bin` vs Verilog | Simulate the shipped file with Icarus Verilog, read every address, compare |
| `.bin` vs CDL | Rebuild the bits from the netlist, plus LVS of CDL against GDS |
| LEF vs GDS | Size, pin shapes and layers, obstructions covering all metal. A LEF holds no bit data |
| Liberty vs LEF and Verilog | Cell name, area, pins, bus widths and directions |
| All views | The SHA-256 of content and configuration is written in each file and must match the freshly hashed `.bin` |

- The hash finds stale files. It never replaces the real comparison, since a wrong layout can carry a right label.
- `romgen-check chip <config> chip.gds` repeats the GDS comparison on the ROM inside the final chip layout.
- `romgen-check cont-only old.gds new.gds` runs the content update check on its own.
- Any mismatch gives a nonzero exit code and lists address, bit, expected and found value. `romgen build` runs the checker and marks the output as failed if it does not pass.

## Repository layout

```
romgen/          cli, config, plan, assembly, layout/, pnr/, char/, views/
romgen/pdk/      one YAML file per PDK (layers, device names, runner paths)
romgen_check/    independent checker
tools/           timing verification, Monte Carlo simulation
tests/           unit, leaf cell, mutation, view and timing tests
examples/        a LibreLane design with one ROM
docs/            bit map specification, user guide
```

## Results

### Leaf cells

| Block | Size | Notes |
|---|---|---|
| Bit cell | 0.47 x 0.705 um | 0.331 um² |
| Strap column | 0.96 um wide | assumed 1.5 um before |
| 64 x 64 array with straps and dummy rows | 34.9 x 47.9 um | 0.41 um² per bit |
| Wordline driver | 4.33 um wide | NMOS 0.78 um, PMOS 1.50 um, decoder not included |
| Precharge, mux 8 and sense inverter | 10.7 um high | control and output latch not included |
| Bitline wiring | 0.14 fF per cell | gates and junctions come from the device model |
| Wordline wiring | 0.17 fF per cell | same |

### Complete macros

Random content, timing at the slow corner (1.08 V, 125 °C), 0.1 ns input slew and 10 fF load. Every ROM passes DRC (density checks off) and the content check on all views. LVS passes with the KLayout deck for all of them.

| ROM | Rows x columns | Size | Area | Per bit | Clock to output | Minimum period |
|---|---|---|---|---|---|---|
| 32 x 1, `ihp-sg13g2` | 8 x 8 | 25.92 x 81.06 um | 2,101 um² | 65.66 um² | 2.88 ns | 5.10 ns |
| 200 x 5, `ihp-sg13cmos5l` | 26 x 48 | 48.96 x 88.20 um | 4,318 um² | 4.32 um² | 4.10 ns | 7.26 ns |
| 256 x 8, `ihp-sg13g2` | 32 x 72 | 63.36 x 84.84 um | 5,375 um² | 2.62 um² | 3.83 ns | 6.26 ns |
| 33 x 64, `ihp-sg13cmos5l` | 10 x 260 | 159.84 x 67.20 um | 10,741 um² | 5.09 um² | 4.56 ns | 7.01 ns |
| 1025 x 3, `ihp-sg13g2` | 66 x 64 | 63.36 x 120.54 um | 7,637 um² | 2.48 um² | 5.49 ns | 9.63 ns |
| 512 x 8, `ihp-sg13g2`, `mux: 4` | 128 x 36 | 53.28 x 165.48 um | 8,817 um² | 2.15 um² | 5.32 ns | 8.84 ns |
| 1024 x 8, `ihp-sg13g2` | 64 x 144 | 103.20 x 96.60 um | 9,969 um² | 1.22 um² | 4.89 ns | 7.79 ns |
| 1000 x 32, `ihp-sg13cmos5l` | 126 x 264 | 173.28 x 136.08 um | 23,580 um² | 0.74 um² | 7.48 ns | 12.33 ns |
| 8192 x 16, `ihp-sg13g2` | 256 x 544 | 324.96 x 232.68 um | 75,612 um² | 0.58 um² | 9.66 ns | 14.88 ns |

- LVS of the 8192 x 16 ROM (148 263 transistors) passes with the KLayout deck behind `romgen/fast.lvs` in 70 s, and with Magic and Netgen in about one minute. The unchanged KLayout runner had no result after more than 3 hours.
- For the seven sizes with a result of the unchanged runner, `fast.lvs` extracts the same number of transistors with the same W and L in every cell. Tests insert layout defects and check that both report a mismatch.
- The area estimate that selects `mux` picked the smallest real layout for all five sizes tried (64, 256, 512 and 1024 words of 8 bits, 1024 words of 32 bits).
- The LibreLane example passes on both PDKs with no DRC, LVS, antenna, power grid, slew, capacitance, setup or hold violation. Setup slack is 5.5 ns at a 10 ns clock, hold slack 0.11 ns. The gate-level simulation and the chip GDS both return the content of the input file.

### Timing accuracy

`tools/verify_timing.py` extracts the finished GDS with Magic including all wire capacitances, simulates 12 reads of the complete macro in VACASK at the minimum period and pulse width of the Liberty file, and compares data and delays.

| ROM | Slow corner | Fast corner |
|---|---|---|
| `ihp-sg13g2` 32 x 1 | +0.6 % | +0.5 % |
| `ihp-sg13g2` 256 x 8 | +1.5 % | +1.5 % |
| `ihp-sg13cmos5l` 200 x 5 | +3.4 % | +2.8 % |

The numbers are the largest delay of the extracted macro relative to the Liberty table. All data was correct. A first version with the schematic netlists of the standard cells was 12 to 17 % too fast, and its minimum period gave wrong data.

### Mismatch

`tools/mismatch.py`, 24 runs per corner. The value is the mean margin of the data before the output latch closes, in standard deviations. The hold margin after it is above 150 in all cases.

| ROM | Slow | Typical | Fast |
|---|---|---|---|
| `ihp-sg13g2` 256 x 8 | 35.6 | 44.2 | 54.3 |
| `ihp-sg13cmos5l` 1000 x 32 | 18.5 | 22.5 | 26.9 |
| `ihp-sg13g2` 8192 x 16 | 10.9 | 12.9 | 15.0 |

### Assumptions

- Salicided `Activ` has no resistance value in the process specification. The ground strips use 15 ohm per square, twice the 7 ohm of salicided poly.
- The mismatch simulation covers the array, wordline drivers, column mux and sense inverters. Standard cells have no mismatch model in this setup.
- Wiring of the routed periphery counts with 0.20 fF and 0.50 ohm per um.
- `Cnt.c` allows 0.05 um contact enclosure inside `DigiBnd`. The KLayout deck implements this, the Magic deck does not.

### Tool notes

- KLayout 0.30.14 sporadically crashes (signal 11) or hangs in multi-threaded DRC, so DRC runs with one thread. The check wrapper repeats a crashed run up to twice and logs it. A run with a verdict is never repeated.
- The unchanged KLayout LVS takes 40 min for 1000 x 32, because a ground strip is one diffusion shape with many transistors and KLayout copies the full shape into the terminals of each one. Every later MOS extraction step reads all copies, also for device types the ROM does not have. The open drains of the 0-bits are interchangeable, which makes the comparison slow as well. `romgen/fast.lvs` avoids all three and needs 11 s.
- VACASK finds the operating point of the latches with one of several homotopies, depending on the ROM. The runner tries them in a fixed order.
- Only the minimum density rules fail on a ROM alone. The densities of the array are 34 % `Activ`, 16 % `GatPoly`, 27 % `Metal1`, 24 % `Metal2`, 15 % `Metal3` and 11 % `Metal4` (256 x 8), so no maximum is near. The fill script of the PDK corrects the minimums on the example chips except `M3.j`, where 32 % is reached and 35 % needed. `Metal3` fill inside the macro is not built.

## Milestones

Each milestone ends with a gate, and the next one starts only when it passes.

1. **Leaf cells.** Bit cell, strap, edge, wordline driver, precharge, mux and sense. Gate: DRC and LVS clean on both PDKs, as single cells and as a 64 x 64 array with straps. Extracted bitline and wordline capacitance replace the assumptions above.
2. **Circuit.** Decoder, replica timing, latch. Gate: correct reads in the circuit simulation at all three corners and with mismatch, for the smallest and largest array, with a stated timing margin.
3. **Macro assembly.** Floorplan, GDS, CDL and Verilog for any legal size. Gate: DRC and LVS clean for a matrix of sizes, including odd word counts, 1-bit width and the maximum.
4. **Checker.** Written against the bit map specification. Gate: passes on the matrix. Mutation tests flip one bit in each content view, change a non-`Cont` layer in an update, swap two address lines, or swap in an old LEF, and every one must be caught.
5. **LEF and Liberty.** Gate: OpenROAD and OpenSTA read them without warnings. Liberty delays agree with full-macro simulation within 5 % at the table points tested.
6. **LibreLane example.** A small design that reads the whole ROM. Gate: full flow on both PDKs with clean DRC, LVS, antenna, supply connection and timing, then a gate-level simulation that reads back the `.bin`.
7. **Release.** CI in the IIC-OSIC-TOOLS container, user guide, and a proposal to add the tool to the image.

### Status on 2026-12-22

| Milestone | Status |
|---|---|
| 1. Leaf cells | Done |
| 2. Circuit | Done, margins in the mismatch section |
| 3. Macro assembly | Done, DRC and LVS pass for all sizes tried, up to 8192 x 16 |
| 4. Checker | Done |
| 5. LEF and Liberty | Done, Liberty within 3.4 % of the extracted macro for the three sizes tested |
| 6. LibreLane example | Done on both PDKs |
| 7. Release | Done, [`romgen`](https://pypi.org/project/romgen/) is on PyPI since `v0.1.0`. The image proposal is [iic-jku/IIC-OSIC-TOOLS#562](https://github.com/iic-jku/IIC-OSIC-TOOLS/pull/562) |

## Risks

| Risk | Handling |
|---|---|
| LVS on a large array is slow or reports the open drains of 0-bits | Hierarchical LVS in deep mode with `romgen/fast.lvs`, tested up to 8192 x 16. The CDL contains the 0-bit transistors with an open drain |
| Replica timing too tight across mismatch | Monte Carlo in milestone 2, margin set by dummy load on the replica column |
| Ground strip voltage drop when many bits of a row are 1 | All-ones content is the worst case in simulation, strap spacing is a parameter |
| No silicon proof | State it in the documentation and place a test macro with a readout counter on the next test chip |
