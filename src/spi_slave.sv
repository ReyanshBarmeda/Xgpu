`default_nettype none
`timescale 1ns/1ns

// SPI SLAVE (MODE 0, MSB FIRST)
// > Byte-oriented SPI slave that lives entirely in the system clock domain.
// > sck / cs_n / mosi are treated as asynchronous inputs: each is passed through a
//   3-flop synchronizer and edges are detected with the system clock. No second clock is created.
// > Constraint: the SPI clock must be slower than the system clock. Use f_sck <= f_clk / 10
//   so the byte-complete pulse (about 3 clk cycles after the 8th rising edge) always lands
//   before the next falling edge of sck.
// > MISO is driven low whenever cs_n is high (no tri-state, single slave per bus).
//
// Byte interface:
// > rx_valid pulses for one clk cycle when a full byte has been received; rx_byte holds it.
// > To answer, the user pulses tx_load with tx_byte. That byte is shifted out during the NEXT
//   byte of the frame. If tx_load is not pulsed, zeros are shifted out.
module spi_slave (
    input wire clk,
    input wire reset,           // Synchronous, active high

    // Raw SPI pins (asynchronous to clk)
    input wire sck,
    input wire cs_n,
    input wire mosi,
    output reg miso,

    // Byte interface (clk domain)
    output wire cs_active,      // High while a frame is in progress
    output reg rx_valid,
    output reg [7:0] rx_byte,
    input wire tx_load,
    input wire [7:0] tx_byte
);
    // Synchronizers: [0] = first stage (may be metastable), [1] = safe, [2] = previous value
    reg [2:0] sck_sync;
    reg [2:0] cs_sync;
    reg [1:0] mosi_sync;

    wire sck_rise = (sck_sync[2:1] == 2'b01);
    wire sck_fall = (sck_sync[2:1] == 2'b10);
    wire selected = ~cs_sync[1];
    wire mosi_s = mosi_sync[1];

    assign cs_active = selected;

    reg [2:0] bit_count;
    reg [6:0] rx_shift;
    reg [7:0] tx_shift;

    always @(posedge clk) begin
        if (reset) begin
            sck_sync <= 3'b000;
            cs_sync <= 3'b111;
            mosi_sync <= 2'b00;
            bit_count <= 3'd0;
            rx_shift <= 7'd0;
            tx_shift <= 8'd0;
            rx_valid <= 1'b0;
            rx_byte <= 8'd0;
            miso <= 1'b0;
        end else begin
            sck_sync <= {sck_sync[1:0], sck};
            cs_sync <= {cs_sync[1:0], cs_n};
            mosi_sync <= {mosi_sync[0], mosi};

            rx_valid <= 1'b0;

            if (!selected) begin
                // Idle: hold the shifter in its start state
                bit_count <= 3'd0;
                tx_shift <= 8'd0;
                miso <= 1'b0;
            end else begin
                // Sample MOSI on the rising edge of sck (mode 0)
                if (sck_rise) begin
                    rx_shift <= {rx_shift[5:0], mosi_s};
                    bit_count <= bit_count + 3'd1;
                    if (bit_count == 3'd7) begin
                        rx_byte <= {rx_shift, mosi_s};
                        rx_valid <= 1'b1;
                    end
                end

                // Update MISO on the falling edge of sck (mode 0); a pending load wins
                if (tx_load) begin
                    tx_shift <= tx_byte;
                end else if (sck_fall) begin
                    miso <= tx_shift[7];
                    tx_shift <= {tx_shift[6:0], 1'b0};
                end
            end
        end
    end
endmodule
