# Tiny Tapeout GF180MCU submission files (TTGF26e and other GF shuttles)

Same design as `tinytapeout/` (`tt_um_xgpu_tiny`: 1 core, 2 threads, 16 instruction words, 16 data
bytes, no divider), packaged for the GlobalFoundries GF180MCU shuttles.

- `info.yaml`, `docs/info.md`: project description and pinout.
- `src/tt_um_xgpu_tiny.v`: generated Verilog (`./tinytapeout/build.sh` regenerates both copies).

To submit, create a project from `TinyTapeout/ttgf-verilog-template`, copy these files in (keep the
template's own `info.yaml` fields if they differ from this one), push, and let its GitHub Actions
harden the design. Set `tiles` to the smallest size that passes. TTGF26e closes on 2026-12-07.
The CI `gf-*` jobs in `.github/workflows/openroad.yml` only estimate the fit with a fixed-size
GF180MCU die (assuming a tile of about 340 x 160 um); Tiny Tapeout's hardening run is the authority.
