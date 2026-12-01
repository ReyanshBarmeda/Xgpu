.PHONY: test compile lint synth

export LIBPYTHON_LOC=$(shell cocotb-config --libpython)

# Simulation top level per test module. Tests default to the bare `gpu` core; the SPI
# tests drive the tapeout top `xgpu_chip` through its pins.
TOP_chip_spi = xgpu_chip
TOP_tt_tiny = tt_um_xgpu_tiny

test_%: compile
	iverilog -Wall -g2012 -s $(or $(TOP_$*),gpu) -o build/sim_$*.vvp build/gpu.v
	MODULE=test.test_$* PYTHONPATH=. vvp -M $$(cocotb-config --prefix)/cocotb/libs -m libcocotbvpi_icarus build/sim_$*.vvp

# Convert every src/*.sv file with the same script the CI uses (one flattened Verilog-2005 file)
compile:
	mkdir -p build
	./physical_design/prepare_rtl.sh
	echo '`timescale 1ns/1ns' > build/gpu.v
	cat physical_design/build/gpu_sv2v.v >> build/gpu.v

compile_%:
	mkdir -p build
	sv2v -w build/$*.v src/$*.sv

# Generic Yosys synthesis + `check -assert` (undriven nets, loops, multiple drivers)
synth: compile
	mkdir -p physical_design/reports
	yosys -s physical_design/synth.ys

# TODO: Get gtkwave visualizaiton

show_%: %.vcd %.gtkw
	gtkwave $^
