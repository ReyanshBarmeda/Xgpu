# Timing and I/O constraints (SDC) for the GF180MCU Tiny Tapeout flow (`tt_um_xgpu_tiny`).
#
# 25 MHz (40 ns) system clock. KEEP clk_period IN SYNC WITH CLOCK_PERIOD in config.json.
# GF180MCU gates are several times slower than SKY130; if setup slack is negative in CI,
# raise both values together (the SPI clock must stay below clk / 10, see src/spi_slave.sv).
#
# rst_n, ui_in[0] (sck), ui_in[1] (cs_n) and ui_in[2] (mosi) are asynchronous host inputs that go
# straight into multi-flop synchronizers, so the first stage is intentionally not timed.
# The other inputs (ui_in[7:3], uio_in, ena) are unused and left unconstrained.

set clk_name   core_clk
set clk_port   clk
set clk_period 40.0
set clk_io_pct 0.20

create_clock -name $clk_name -period $clk_period [get_ports $clk_port]

set_clock_uncertainty 0.5 [get_clocks $clk_name]
set_clock_transition  0.3 [get_clocks $clk_name]

set_false_path -from [get_ports {rst_n ui_in[0] ui_in[1] ui_in[2]}]

set output_delay_max [expr {$clk_period * $clk_io_pct}]
set output_delay_min [expr {$clk_period * 0.04}]
set_output_delay -max $output_delay_max -clock $clk_name [all_outputs]
set_output_delay -min $output_delay_min -clock $clk_name [all_outputs]

set_max_fanout 10 [current_design]

set_load 0.05 [all_outputs]
