# Tiny Tapeout submission files

`tt_um_xgpu_tiny` is the small XGPU variant (1 core, 2 threads, 16 instruction words, 16 data
bytes, no divider) in the standard Tiny Tapeout pin interface.

- `info.yaml`, `docs/info.md`: project description and pinout.
- `src/tt_um_xgpu_tiny.v`: generated Verilog (`./tinytapeout/build.sh` regenerates it from `src/`).

To submit, create a project from the current Tiny Tapeout Verilog template, replace its
`info.yaml`, `src/` and `docs/` with these, push, and let the template's GitHub Actions harden it.
Set `tiles` in `info.yaml` to the smallest size the hardening run accepts.
The CI job `librelane-tiny` in `.github/workflows/openroad.yml` only estimates the fit with a
fixed-size die; the Tiny Tapeout hardening run is the authority.
