`default_nettype none
`timescale 1ns/1ns

// TINY TAPEOUT TOP (small XGPU variant)
// > Wraps `xgpu_chip` in the standard Tiny Tapeout pin interface, with a configuration small
//   enough for a few Tiny Tapeout tiles instead of the full 2-core / 4-thread chip:
//     1 core, 2 threads per core, 1 data memory channel,
//     16 instruction words (16 bit) and 16 data bytes on chip, no hardware divider.
// > The SPI protocol is the one documented in xgpu_chip.sv.
// > DIV is not available in this variant: it returns 8'hFF (as does divide by zero).
//
// Pin map:
//   ui_in[0]  spi_sck      (SPI clock, must be slower than clk / 10)
//   ui_in[1]  spi_cs_n     (SPI chip select, active low)
//   ui_in[2]  spi_mosi
//   uo_out[0] spi_miso
//   uo_out[1] done         (kernel finished, stays high until soft reset)
//   uo_out[2] busy         (kernel running)
//   all other pins unused (outputs tied low, bidirectional pins left as inputs)
module tt_um_xgpu_tiny (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: input path
    output wire [7:0] uio_out,  // IOs: output path
    output wire [7:0] uio_oe,   // IOs: enable path (active high: 0 = input, 1 = output)
    input  wire       ena,      // Always 1 while the design is powered, so it can be ignored
    input  wire       clk,
    input  wire       rst_n
);
    wire spi_miso;
    wire done;
    wire busy;

    xgpu_chip #(
        .PROG_ADDR_BITS(4),
        .DATA_ADDR_BITS(4),
        .NUM_CORES(1),
        .THREADS_PER_BLOCK(2),
        .DATA_CHANNELS(1),
        .ENABLE_DIV(0)
    ) chip_instance (
        .clk(clk),
        .rst_n(rst_n),
        .spi_sck(ui_in[0]),
        .spi_cs_n(ui_in[1]),
        .spi_mosi(ui_in[2]),
        .spi_miso(spi_miso),
        .done(done),
        .busy(busy)
    );

    assign uo_out = {5'b0, busy, done, spi_miso};
    assign uio_out = 8'b0;
    assign uio_oe = 8'b0;

    // Unused inputs (keeps lint quiet)
    wire _unused = &{ena, ui_in[7:3], uio_in, 1'b0};
endmodule
