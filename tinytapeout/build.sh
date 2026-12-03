#!/usr/bin/env bash
# Generate the Tiny Tapeout source file `tinytapeout/src/tt_um_xgpu_tiny.v` (and the identical copy in
# `tinytapeout-gf/src/` for the GF180MCU shuttles):
# every module the small variant needs, converted from SystemVerilog to Verilog-2005 with sv2v.
# Re-run this after changing anything in src/, then copy tinytapeout/ into your Tiny Tapeout
# project repository (see tinytapeout/README.md).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$(cd "${SCRIPT_DIR}/../src" && pwd)"
OUT_FILE="${SCRIPT_DIR}/src/tt_um_xgpu_tiny.v"
GF_OUT_FILE="${SCRIPT_DIR}/../tinytapeout-gf/src/tt_um_xgpu_tiny.v"

if ! command -v sv2v >/dev/null 2>&1; then
  echo "ERROR: sv2v not found in PATH." >&2
  exit 1
fi

mkdir -p "${SCRIPT_DIR}/src"
sv2v --top tt_um_xgpu_tiny \
  "${SRC_DIR}/tt_um_xgpu_tiny.sv" "${SRC_DIR}/xgpu_chip.sv" "${SRC_DIR}/spi_slave.sv" \
  "${SRC_DIR}/gpu.sv" "${SRC_DIR}/core.sv" "${SRC_DIR}/alu.sv" "${SRC_DIR}/controller.sv" \
  "${SRC_DIR}/dcr.sv" "${SRC_DIR}/decoder.sv" "${SRC_DIR}/dispatch.sv" "${SRC_DIR}/fetcher.sv" \
  "${SRC_DIR}/lsu.sv" "${SRC_DIR}/pc.sv" "${SRC_DIR}/registers.sv" "${SRC_DIR}/scheduler.sv" \
  -w "${OUT_FILE}"

grep -q "^module tt_um_xgpu_tiny" "${OUT_FILE}" || { echo "ERROR: top module missing in ${OUT_FILE}" >&2; exit 1; }
mkdir -p "$(dirname "${GF_OUT_FILE}")"
cp "${OUT_FILE}" "${GF_OUT_FILE}"
echo "[tinytapeout] Generated ${OUT_FILE} ($(wc -l < "${OUT_FILE}") lines, $(grep -c '^module ' "${OUT_FILE}") modules)"
