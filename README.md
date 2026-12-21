# romgen: mask ROM generator for IHP SG13

`romgen` turns a binary file into a mask ROM hard macro for the IHP SG13 process family, with the views that LibreLane and OpenROAD need: GDS, LEF, Liberty, Verilog, CDL and SPICE. The number of words and the word width are free parameters. A separate checker proves that every view holds the content of the input file.

Supported PDKs: `ihp-sg13g2` and `ihp-sg13cmos5l`. All tools come from the [IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) container.

**Alpha version.** Nothing has been proven in silicon. The timing is verified against transistor simulations of extracted layouts only.

## Quick start

`romgen` runs inside the IIC-OSIC-TOOLS container, which has the PDKs and the tools it calls (KLayout, Magic, Netgen, OpenROAD, OpenSTA, Yosys, VACASK, Icarus Verilog). The Python package alone cannot build a ROM. Start a container in your design directory (`docker` works the same way):

```bash
podman run -it --rm -v "$PWD":/foss/designs docker.io/hpretl/iic-osic-tools:2026.12 --skip bash -l
```

Inside the container, install the package in a virtual environment that sees the tools of the image:

```bash
python3 -m venv --system-site-packages ~/romgen
source ~/romgen/bin/activate
pip install --pre romgen
```

Describe the ROM in a file `boot_rom.yaml` next to the binary file:

```yaml
name: boot_rom
pdk: ihp-sg13g2        # or ihp-sg13cmos5l
content: boot.bin
words: 256             # 32 to 8192
bits: 8                # 1 to 64
```

Build it:

```bash
romgen build boot_rom.yaml -o boot_rom
```

The directory `boot_rom` then holds all views, a LibreLane `MACROS` entry, and `report.md` with size, timing and check results. The build runs DRC (density checks are left to the chip), LVS and the content checker, and exits with an error if one of them fails.

The [user guide](https://github.com/iic-jku/romgen/blob/main/docs/user-guide.md) covers all configuration keys, the ports, the connection to the chip supply, and the checker commands. [examples/reader](https://github.com/iic-jku/romgen/tree/main/examples/reader) is a complete LibreLane design for both PDKs.

## Sizes

| ROM | Rows x columns | Size | Area | Per bit | Clock to output | Minimum period |
|---|---|---|---|---|---|---|
| 256 x 8, `ihp-sg13g2` | 32 x 72 | 63.36 x 84.84 um | 5,375 um² | 2.62 um² | 3.83 ns | 6.26 ns |
| 1024 x 8, `ihp-sg13g2` | 64 x 144 | 103.20 x 96.60 um | 9,969 um² | 1.22 um² | 4.89 ns | 7.79 ns |
| 1000 x 32, `ihp-sg13cmos5l` | 126 x 264 | 173.28 x 136.08 um | 23,580 um² | 0.74 um² | 7.48 ns | 12.33 ns |
| 8192 x 16, `ihp-sg13g2` | 256 x 544 | 324.96 x 232.68 um | 75,612 um² | 0.58 um² | 9.66 ns | 14.88 ns |

Timing is at the slow corner (1.08 V, 125 °C), 0.1 ns input slew and 10 fF load.

## How it works

The bit cell is one minimum-length `sg13_lv_nmos` in a NOR array, 0.47 x 0.705 um. A contact from its drain to the bitline stores a 1, a missing contact stores a 0. Transistors and wiring are the same for every content of a given size, so new content changes the `Cont` mask only.

The macro has one synchronous read port with the pins `A_CLK`, `A_MEN`, `A_ADDR` and `A_DOUT`, and runs from the 1.2 V supply `VDD`. A replica bitline ends each read, so the result does not depend on the clock duty cycle. The array is drawn by `romgen`, the decoder and control are standard cells placed and routed by OpenROAD in the same macro.

The [design document](https://github.com/iic-jku/romgen/blob/main/docs/superpowers/specs/2026-12-21-sg13-rom-generator-design.md) holds the architecture, the rejected options, the measured results and the risks. The [bit map](https://github.com/iic-jku/romgen/blob/main/docs/bit-map.md) defines where each content bit sits in the layout.

## Content checker

`romgen_check` shares no layout or mapping code with the generator. It rebuilds the content from the contacts in the GDS, extracts the transistors from the GDS and evaluates the circuit for every address, does the same with the CDL and SPICE netlists, simulates the Verilog model, and compares everything with the binary file. It also checks LEF and Liberty against the layout, and can read the ROM back out of a finished chip GDS.

## Tests

The tests run the tools and rule decks of the container. From a checkout of the repository:

```bash
python3 -m pytest
```

A single part runs faster, for example `python3 -m pytest tests/test_array.py -k small`. KLayout uses several threads per run, so start only a few test processes at the same time. CI runs the generator tests and a complete build with DRC and LVS on both PDKs for every push.

`tools/verify_timing.py` compares the Liberty delays of a finished ROM with a transistor simulation of the whole extracted macro. `tools/mismatch.py` runs a Monte Carlo simulation of the self-timed read.

## Repository layout

| Path | Content |
|---|---|
| `romgen/` | Generator: configuration, layout, place and route, characterization, views |
| `romgen/pdk/` | One YAML file per PDK: layers, device names, runner paths |
| `romgen_check/` | Independent content checker |
| `tools/` | Timing verification and Monte Carlo simulation |
| `examples/` | LibreLane design with one ROM |
| `tests/` | DRC, LVS, content, mutation and timing tests on both PDKs |
| `docs/` | User guide, bit map, design document |

## License

Apache-2.0, see [LICENSE](https://github.com/iic-jku/romgen/blob/main/LICENSE).
