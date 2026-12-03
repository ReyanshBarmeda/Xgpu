# XGPU Physical Design (SKY130 / Yosys / OpenROAD / LibreLane)

This directory holds the RTL-to-GDSII flow for the XGPU **tapeout top**, `xgpu_chip` ([`src/xgpu_chip.sv`](../src/xgpu_chip.sv)), targeting the open-source **SKY130** (`sky130A` / `sky130_fd_sc_hd`) PDK. The flow runs in CI ([`.github/workflows/openroad.yml`](../.github/workflows/openroad.yml)) with [LibreLane](https://github.com/librelane/librelane) `3.0.17`.

> **Status:** the CI LibreLane run completes all 80 stages and produces `final/gds/xgpu_chip.gds`. In that run Magic DRC, KLayout DRC and LVS are clean, setup slack is about +13 ns and hold slack about +0.07 ns (`timing__setup__ws`, `timing__hold__ws`). The remaining work is choosing a shuttle and its precheck, see [Before You Submit](#before-you-submit). The `openroad.yml` job fails on any blocking signoff metric, so a green run is the gate.

## Why a separate chip top

The bare `gpu` module needs 183 signal pins (external program and data memory buses), which fits no shuttle. `xgpu_chip` wraps the unmodified `gpu` core with:

- on-chip program memory (64 x 16-bit) and data memory (64 x 8-bit), built from flip-flops (no SRAM macros, no hard IP; depth is a parameter, up to 256 entries each),
- a 4-wire SPI host port (`spi_sck`, `spi_cs_n`, `spi_mosi`, `spi_miso`), plus `clk`, `rst_n` and two status outputs `done` and `busy`: **8 signal pins**.

### SPI host protocol (mode 0, MSB first, one command per chip-select frame)

| Opcode | Command | Notes |
| :--- | :--- | :--- |
| `0x01 addr {hi lo}*` | Write program memory | 16-bit words, address auto-increments |
| `0x02 addr {byte}*` | Write data memory | address auto-increments |
| `0x03 addr {x}*` | Read data memory | the byte for each following slot is returned on MISO |
| `0x04 count` | Write device control register | thread count |
| `0x05 value` | Start | `value[0] = 1` starts the kernel |
| `0x07 {x}` | Read status | `{6'b0, busy, done}` |
| `0x08` | Soft reset | clears `done` and the thread count, program memory is kept |

Memory and thread-count writes are ignored while `busy` is high. The SPI clock must be slower than `clk / 10` (2.5 MHz at the 25 MHz system clock). Typical sequence: reset, write program, write data, write thread count, start, poll status until `done`, read data, soft reset before the next kernel. [`test/test_chip_spi.py`](../test/test_chip_spi.py) exercises all of this.

## Tiny Tapeout variant (`tt_um_xgpu_tiny`)

The full chip is about 0.26 mm² of cells, far above a few Tiny Tapeout tiles (one tile is about 160 x 100 µm). [`src/tt_um_xgpu_tiny.sv`](../src/tt_um_xgpu_tiny.sv) wraps the same `xgpu_chip` in the standard Tiny Tapeout pins with a much smaller configuration: 1 core, 2 threads per core, 1 data memory channel, 16 instruction words, 16 data bytes and no divider (`DIV` returns `0xFF`). Synthesized it is about 50,000-60,000 µm² of cells (roughly 4x smaller than the full chip). The SPI protocol is unchanged.

- `physical_design/tt/config.json` and `constraint.sdc`: LibreLane config with a fixed die area; CI generates the 3x2, 4x2 and 6x2 die variants from it (`tiny-*` entries of the `librelane-sky130` job). Measured in CI: **4x2 (640 x 200 µm) and 6x2 complete place and route with Magic DRC, KLayout DRC and LVS clean and no blocking violations; 3x2 (480 x 200 µm) fails global routing.** At 4x2 the cells (without fill) use about two thirds of the core area. This is an estimate: Tiny Tapeout uses its own power grid and pin template, so its hardening run is the authority.
- **GF180MCU (Tiny Tapeout GF shuttles such as TTGF26e):** `physical_design/tt_gf/` has the matching config and SDC, and `tinytapeout-gf/` the submission files. CI estimates (`gf-*` jobs, assuming a GF tile of about 340 x 160 µm, which I could not confirm from Tiny Tapeout's docs) completed place and route with Magic DRC and LVS clean and no blocking violations at 3x2, 4x2 and 6x2. Cells take about 232,000 µm² after place and route (about 4.3 tiles of area). At 3x2 the core is 81% used with +4.8 ns setup slack at 25 MHz; at 4x2 it is 61% used with +6.0 ns, so `tinytapeout-gf/info.yaml` asks for `4x2`.
- `tinytapeout/`: `info.yaml`, `docs/info.md` and the generated `src/tt_um_xgpu_tiny.v` to copy into a Tiny Tapeout project (see `tinytapeout/README.md`).
- Tests: `make test_tt_tiny` (6 cocotb tests through the TT pins).

## Files in `physical_design/`

| File | Purpose |
| :--- | :--- |
| `prepare_rtl.sh` | Converts every `src/*.sv` module into one Verilog-2005 file (`physical_design/build/gpu_sv2v.v`) with `sv2v`. It contains both `gpu` (simulated by the original tests) and `xgpu_chip` (the tapeout top). |
| `config.json` | LibreLane `Classic` flow configuration (`DESIGN_NAME = xgpu_chip`, `sky130A` / `sky130_fd_sc_hd`). DRC and LVS errors are fatal. |
| `constraint.sdc` | 25 MHz (40 ns) clock, asynchronous SPI/reset inputs as false paths into their synchronizers, output delays, max fanout/transition, load. |
| `pin_order.cfg` | Pin placement for the 8 signal pins (`IO_PIN_ORDER_CFG`). |
| `synth.ys` | Standalone Yosys synthesis with `check -assert`, producing `reports/synth_stat.txt`. |
| `config.mk` | Optional OpenROAD-flow-scripts configuration (not used by CI). |

## Timing

The 40 ns clock is deliberate. Pre-layout OpenSTA on the Yosys-mapped netlist (ideal wires, no clock tree) gave, with a 25 ns clock: critical path about 10.9 ns at `tt_025C_1v80` and about 22.6 ns at `ss_100C_1v60`, i.e. only about 2.4 ns of slow-corner margin before routing parasitics and clock skew. 40 ns leaves about 17 ns. To go faster, lower `CLOCK_PERIOD` in `config.json` and `clk_period` in `constraint.sdc` together, and only after a clean signoff run. The 8 single-cycle `rs / rt` dividers in `alu.sv` dominate the critical path.

## Reproduce locally

```bash
# 1. RTL conversion, simulation and synthesis check (needs sv2v, iverilog, cocotb 1.9.2, yosys)
make test_matadd
make test_matmul
make test_chip_spi
make synth

# 2. Full flow (needs Docker)
python3 -m pip install "librelane==3.0.17"
./physical_design/prepare_rtl.sh
librelane --dockerized --pdk sky130A physical_design/config.json
```

On a runner or terminal with no TTY, put `--docker-no-tty` before `--dockerized` (the CI does).

## CI

- **`simulation.yml`**: sv2v, Icarus Verilog and cocotb. Runs `test_matadd` (1 test), `test_matmul` (1 test) on the `gpu` core and `test_chip_spi` (8 tests) on `xgpu_chip`. Each step fails if a test fails or the expected number of tests did not run.
- **`openroad.yml`**: Yosys synthesis job (no PDK), then the LibreLane job: installs the PDK revision that `librelane==3.0.17` expects, runs the flow in Docker, **fails if no GDSII is produced**, then fails on any blocking signoff metric (DRC, LVS, setup/hold, antenna) via `.github/scripts/signoff_summary.py`. The GDSII, netlist and metrics are uploaded as the `xgpu-sky130-tapeout-outputs` artifact; logs are uploaded even on failure.

## RTL fixes made for tapeout

- `scheduler.sv`: blocks with a thread count that is not a multiple of 4 hung forever, because the next PC was taken from the last thread even when it was disabled. It now uses the last active thread.
- `alu.sv`: `CMP` compared unsigned values, so the "negative" flag could never mean "less than" and `BRn` only worked as "not equal". It now does a signed compare in `{n, z, p}` order. Division by zero now returns `0xFF` instead of an arbitrary value.
- `gpu.sv`: the unused write side of the read-only program memory controller is tied off (undriven inputs fail `check -assert`).
- Trailing commas in port and parameter lists (`core.sv`, `dcr.sv`, `fetcher.sv`, `gpu.sv`, `scheduler.sv`) removed.

## Before You Submit

1. **Confirm a green `openroad.yml` run** and read the signoff summary on the run page. The die is about 0.88 x 0.89 mm and the flow inserts about 27,000 antenna diodes; check these against your shuttle's area limit.
2. **Pick a shuttle that fits.** Cell area after synthesis is about 0.26 mm² (about 21,400 cells), far too big for Tiny Tapeout tiles. Check the current user-area, pin-count and I/O-voltage rules of the shuttle you choose, and run its precheck on the final GDSII. Shuttle wrappers (for example a Caravel-style harness) add their own pin mapping and constraints that this repo does not include.
3. **I/O pads and ESD:** `xgpu_chip` exposes plain logic pins. If your shuttle expects pad cells or a padframe, they must be added around this top.
4. **Silicon-level risks not covered by simulation:** the SPI inputs are asynchronous and use 2-3 flop synchronizers (no multi-corner metastability analysis); reset is synchronized internally. Review these before committing to a run.
5. **GDDR5 is out of scope.** A SKY130 digital flow cannot produce a GDDR5 PHY, and the current `controller.sv` is a simple valid/ready arbiter, not a DRAM controller.

## Legacy GDS files (`gds/0/gpu.gds`, `gds/1/gpu.gds`)

These come with no DRC/LVS logs, timing reports, PDK version record or flow configuration. Treat them as **unverified historical artifacts**, not fabrication-ready layouts.
