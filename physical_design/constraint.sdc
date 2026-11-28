# Timing and I/O constraints (SDC) for the XGPU tapeout top level (`xgpu_chip`)
# Target: SKY130 (sky130_fd_sc_hd)
#
# Pins (8 signals): clk, rst_n, spi_sck, spi_cs_n, spi_mosi, spi_miso, done, busy
#
# Rationale for the 25 MHz (40.0 ns) clock period:
#   src/alu.sv has a single-cycle combinational 8-bit divide (`rs / rt`) and multiply
#   (`rs * rt`) in every thread (8 ALUs). Pre-layout OpenSTA on the Yosys netlist shows a
#   ~10.9 ns critical path at tt_025C_1v80 and ~22.6 ns at ss_100C_1v60, so 25 ns left only
#   ~2.4 ns of slow-corner margin before routing parasitics and clock skew. 40 ns keeps a
#   comfortable margin for a first tapeout. Tighten it only after a clean signoff run, and
#   KEEP clk_period IN SYNC WITH CLOCK_PERIOD in config.json.
#   The SPI clock must stay below clk / 10 (see src/spi_slave.sv): 2.5 MHz at 25 MHz.
#
# Asynchronous host inputs (rst_n, spi_sck, spi_cs_n, spi_mosi) are not timed against clk.
# Each one goes straight into a multi-flop synchronizer in `xgpu_chip` / `spi_slave`,
# so the first synchronizer stage is intentionally unconstrained.

set clk_name   core_clk
set clk_port   clk
set clk_period 40.0
set clk_io_pct 0.20

# Primary clock definition
create_clock -name $clk_name -period $clk_period [get_ports $clk_port]

# Clock uncertainty (jitter + pre-CTS skew allowance) and transition
set_clock_uncertainty 0.25 [get_clocks $clk_name]
set_clock_transition  0.15 [get_clocks $clk_name]

# Asynchronous inputs: false path into the synchronizers
set async_inputs [get_ports {rst_n spi_sck spi_cs_n spi_mosi}]
set_false_path -from $async_inputs

# Output budgets (20% max delay, 4% min delay of the clock period).
# miso, done and busy are all driven directly from flip-flops in the clk domain.
set output_delay_max [expr {$clk_period * $clk_io_pct}]
set output_delay_min [expr {$clk_period * 0.04}]
set_output_delay -max $output_delay_max -clock $clk_name [all_outputs]
set_output_delay -min $output_delay_min -clock $clk_name [all_outputs]

# Design rule constraints (SKY130 HD standard defaults)
set_max_fanout 10 [current_design]
set_max_transition 0.75 [current_design]

# Output capacitive load (33.4 fF typical SKY130 digital load).
# NOTE: does not model package bondwire / pad capacitance.
set_load 0.0334 [all_outputs]

# Input driving cell (guarded so the SDC stays portable across OpenROAD / LibreLane)
if {[llength [get_lib_cells */sky130_fd_sc_hd__inv_2]] > 0} {
    set_driving_cell -lib_cell sky130_fd_sc_hd__inv_2 -pin Y $async_inputs
}
