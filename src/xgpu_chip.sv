`default_nettype none
`timescale 1ns/1ns

// XGPU CHIP TOP (TAPEOUT TOP LEVEL)
// > Wraps the unmodified `gpu` core into a self-contained, pin-limited chip.
// > The bare `gpu` module needs 183 signal pins (external program + data memory buses),
//   which does not fit any open shuttle. This top puts both memories on-chip and exposes
//   a 4-wire SPI host port plus two status outputs: 8 signal pins in total.
// > Memories are flip-flop arrays (no SRAM macros, no hard IP). Depth is a parameter; the
//   defaults hold 64 instructions and 64 data bytes, enough for the bundled matadd / matmul kernels.
//   Addresses at or above the depth read as zero and writes to them are dropped.
//
// SPI host protocol (mode 0, MSB first, one command per chip-select frame):
//   0x01 addr {hi lo}*      Write program memory words, address auto-increments
//   0x02 addr {byte}*       Write data memory bytes, address auto-increments
//   0x03 addr {x}*          Read data memory: the byte for each following byte slot is returned
//   0x04 count              Write the device control register (thread count)
//   0x05 value              value[0] = 1 starts the kernel, 0 stops driving start
//   0x07 {x}                Read status: {6'b0, busy, done}
//   0x08                    Soft reset the GPU core (clears done and the thread count)
// Memory and thread-count writes are ignored while a kernel is running (busy = 1).
// Typical sequence: reset -> write program -> write data -> write count -> start -> poll status
// until done -> read data -> soft reset before the next kernel.
module xgpu_chip #(
    parameter PROG_ADDR_BITS = 6,   // Program memory depth = 2**PROG_ADDR_BITS instructions (<= 8)
    parameter DATA_ADDR_BITS = 6,   // Data memory depth = 2**DATA_ADDR_BITS bytes (<= 8)
    parameter NUM_CORES = 2,        // Compute cores
    parameter THREADS_PER_BLOCK = 4, // Threads per core (>= 2)
    parameter DATA_CHANNELS = 4,    // Concurrent data memory channels (<= NUM_CORES * THREADS_PER_BLOCK)
    parameter ENABLE_DIV = 1        // 0 removes the combinational dividers (DIV returns 8'hFF)
) (
    input wire clk,
    input wire rst_n,               // Asynchronous, active low (synchronized internally)

    input wire spi_sck,
    input wire spi_cs_n,
    input wire spi_mosi,
    output wire spi_miso,

    output wire done,               // Kernel finished (stays high until soft reset)
    output wire busy                // Kernel started and not finished
);
    localparam PROG_DEPTH = 1 << PROG_ADDR_BITS;
    localparam DATA_DEPTH = 1 << DATA_ADDR_BITS;

    localparam OP_WR_PROG    = 8'h01,
        OP_WR_DATA    = 8'h02,
        OP_RD_DATA    = 8'h03,
        OP_WR_THREADS = 8'h04,
        OP_START      = 8'h05,
        OP_STATUS     = 8'h07,
        OP_RESET      = 8'h08;

    // ------------------------------------------------------------------
    // Reset
    // ------------------------------------------------------------------
    reg [1:0] rst_sync;             // Active-low reset, two-flop synchronizer
    reg [1:0] soft_reset_sr;        // Soft reset pulse stretched to two cycles

    always @(posedge clk) begin
        rst_sync <= {rst_sync[0], rst_n};
    end

    wire host_reset = ~rst_sync[1];
    wire gpu_reset = host_reset | (|soft_reset_sr);

    // ------------------------------------------------------------------
    // SPI byte engine
    // ------------------------------------------------------------------
    wire spi_active;
    wire rx_valid;
    wire [7:0] rx_byte;
    reg tx_load;
    reg [7:0] tx_byte;

    spi_slave spi_instance (
        .clk(clk),
        .reset(host_reset),
        .sck(spi_sck),
        .cs_n(spi_cs_n),
        .mosi(spi_mosi),
        .miso(spi_miso),
        .cs_active(spi_active),
        .rx_valid(rx_valid),
        .rx_byte(rx_byte),
        .tx_load(tx_load),
        .tx_byte(tx_byte)
    );

    // ------------------------------------------------------------------
    // GPU core
    // ------------------------------------------------------------------
    wire gpu_done;
    reg start_q;
    reg dcr_we;
    reg [7:0] dcr_data;

    wire [0:0] program_mem_read_valid;
    wire [7:0] program_mem_read_address [0:0];
    wire [0:0] program_mem_read_ready;
    wire [15:0] program_mem_read_data [0:0];

    wire [DATA_CHANNELS-1:0] data_mem_read_valid;
    wire [7:0] data_mem_read_address [DATA_CHANNELS-1:0];
    wire [DATA_CHANNELS-1:0] data_mem_read_ready;
    wire [7:0] data_mem_read_data [DATA_CHANNELS-1:0];
    wire [DATA_CHANNELS-1:0] data_mem_write_valid;
    wire [7:0] data_mem_write_address [DATA_CHANNELS-1:0];
    wire [7:0] data_mem_write_data [DATA_CHANNELS-1:0];
    wire [DATA_CHANNELS-1:0] data_mem_write_ready;

    gpu #(
        .DATA_MEM_ADDR_BITS(8),
        .DATA_MEM_DATA_BITS(8),
        .DATA_MEM_NUM_CHANNELS(DATA_CHANNELS),
        .PROGRAM_MEM_ADDR_BITS(8),
        .PROGRAM_MEM_DATA_BITS(16),
        .PROGRAM_MEM_NUM_CHANNELS(1),
        .NUM_CORES(NUM_CORES),
        .THREADS_PER_BLOCK(THREADS_PER_BLOCK),
        .ENABLE_DIV(ENABLE_DIV)
    ) gpu_instance (
        .clk(clk),
        .reset(gpu_reset),
        .start(start_q),
        .done(gpu_done),
        .device_control_write_enable(dcr_we),
        .device_control_data(dcr_data),
        .program_mem_read_valid(program_mem_read_valid),
        .program_mem_read_address(program_mem_read_address),
        .program_mem_read_ready(program_mem_read_ready),
        .program_mem_read_data(program_mem_read_data),
        .data_mem_read_valid(data_mem_read_valid),
        .data_mem_read_address(data_mem_read_address),
        .data_mem_read_ready(data_mem_read_ready),
        .data_mem_read_data(data_mem_read_data),
        .data_mem_write_valid(data_mem_write_valid),
        .data_mem_write_address(data_mem_write_address),
        .data_mem_write_data(data_mem_write_data),
        .data_mem_write_ready(data_mem_write_ready)
    );

    assign done = gpu_done;
    assign busy = start_q & ~gpu_done;

    // ------------------------------------------------------------------
    // On-chip memories (flip-flop arrays)
    // ------------------------------------------------------------------
    reg [15:0] prog_mem [PROG_DEPTH-1:0];
    reg [7:0] data_mem [DATA_DEPTH-1:0];

    // Host write requests (one-cycle pulses from the protocol engine)
    reg hp_we;
    reg [7:0] hp_addr;
    reg [15:0] hp_data;
    reg hd_we;
    reg [7:0] hd_addr;
    reg [7:0] hd_data;
    reg [7:0] host_addr;

    // Program memory read: combinational, ready follows valid
    wire [7:0] prog_read_address = program_mem_read_address[0];
    assign program_mem_read_ready[0] = program_mem_read_valid[0];
    assign program_mem_read_data[0] = (prog_read_address < PROG_DEPTH)
        ? prog_mem[prog_read_address[PROG_ADDR_BITS-1:0]]
        : 16'd0;

    // Data memory: flatten the per-channel arrays into packed vectors for the single write process
    wire [DATA_CHANNELS*8-1:0] wr_address_flat;
    wire [DATA_CHANNELS*8-1:0] wr_data_flat;

    genvar c;
    generate
        for (c = 0; c < DATA_CHANNELS; c = c + 1) begin : data_channels
            wire [7:0] read_address = data_mem_read_address[c];
            assign data_mem_read_ready[c] = data_mem_read_valid[c];
            assign data_mem_read_data[c] = (read_address < DATA_DEPTH)
                ? data_mem[read_address[DATA_ADDR_BITS-1:0]]
                : 8'd0;

            assign data_mem_write_ready[c] = data_mem_write_valid[c];
            assign wr_address_flat[c*8 +: 8] = data_mem_write_address[c];
            assign wr_data_flat[c*8 +: 8] = data_mem_write_data[c];
        end
    endgenerate

    // Host read port for SPI reads
    wire [7:0] host_read_data = (host_addr < DATA_DEPTH)
        ? data_mem[host_addr[DATA_ADDR_BITS-1:0]]
        : 8'd0;

    integer w;
    always @(posedge clk) begin
        // Host writes first; GPU channel writes below take priority (they never overlap in practice
        // because host writes are only accepted while the kernel is not running)
        if (hp_we && (hp_addr < PROG_DEPTH)) begin
            prog_mem[hp_addr[PROG_ADDR_BITS-1:0]] <= hp_data;
        end
        if (hd_we && (hd_addr < DATA_DEPTH)) begin
            data_mem[hd_addr[DATA_ADDR_BITS-1:0]] <= hd_data;
        end
        for (w = 0; w < DATA_CHANNELS; w = w + 1) begin
            if (data_mem_write_valid[w] && (wr_address_flat[w*8 +: 8] < DATA_DEPTH)) begin
                data_mem[wr_address_flat[w*8 +: DATA_ADDR_BITS]] <= wr_data_flat[w*8 +: 8];
            end
        end
    end

    // ------------------------------------------------------------------
    // SPI command engine
    // ------------------------------------------------------------------
    reg [7:0] opcode;
    reg [1:0] byte_index;           // 0 = opcode, 1 = first argument, 2 = payload
    reg [7:0] hi_byte;
    reg half;                       // Program writes: high byte received, waiting for low byte
    reg read_pending;               // Data read: fetch the next byte on the following cycle

    wire writes_allowed = ~busy;

    always @(posedge clk) begin
        if (host_reset) begin
            opcode <= 8'd0;
            byte_index <= 2'd0;
            host_addr <= 8'd0;
            hi_byte <= 8'd0;
            half <= 1'b0;
            read_pending <= 1'b0;
            tx_byte <= 8'd0;
            tx_load <= 1'b0;
            start_q <= 1'b0;
            dcr_we <= 1'b0;
            dcr_data <= 8'd0;
            hp_we <= 1'b0;
            hp_addr <= 8'd0;
            hp_data <= 16'd0;
            hd_we <= 1'b0;
            hd_addr <= 8'd0;
            hd_data <= 8'd0;
            soft_reset_sr <= 2'b00;
        end else begin
            // One-cycle pulses default low
            tx_load <= 1'b0;
            dcr_we <= 1'b0;
            hp_we <= 1'b0;
            hd_we <= 1'b0;
            soft_reset_sr <= {soft_reset_sr[0], 1'b0};

            // Chip select released: the next frame starts with an opcode
            if (!spi_active) begin
                byte_index <= 2'd0;
                half <= 1'b0;
                read_pending <= 1'b0;
            end

            // Second cycle of a read: host_addr is stable, fetch and queue the byte
            if (read_pending) begin
                tx_byte <= host_read_data;
                tx_load <= 1'b1;
                host_addr <= host_addr + 8'd1;
                read_pending <= 1'b0;
            end

            if (rx_valid) begin
                if (byte_index == 2'd0) begin
                    opcode <= rx_byte;
                    byte_index <= 2'd1;
                    half <= 1'b0;
                    if (rx_byte == OP_STATUS) begin
                        tx_byte <= {6'b0, busy, gpu_done};
                        tx_load <= 1'b1;
                    end else if (rx_byte == OP_RESET) begin
                        soft_reset_sr <= 2'b11;
                        start_q <= 1'b0;
                    end
                end else begin
                    byte_index <= 2'd2;
                    case (opcode)
                        OP_WR_PROG: begin
                            if (byte_index == 2'd1) begin
                                host_addr <= rx_byte;
                            end else if (!half) begin
                                hi_byte <= rx_byte;
                                half <= 1'b1;
                            end else begin
                                hp_we <= writes_allowed;
                                hp_addr <= host_addr;
                                hp_data <= {hi_byte, rx_byte};
                                host_addr <= host_addr + 8'd1;
                                half <= 1'b0;
                            end
                        end
                        OP_WR_DATA: begin
                            if (byte_index == 2'd1) begin
                                host_addr <= rx_byte;
                            end else begin
                                hd_we <= writes_allowed;
                                hd_addr <= host_addr;
                                hd_data <= rx_byte;
                                host_addr <= host_addr + 8'd1;
                            end
                        end
                        OP_RD_DATA: begin
                            if (byte_index == 2'd1) begin
                                host_addr <= rx_byte;
                            end
                            read_pending <= 1'b1;
                        end
                        OP_WR_THREADS: begin
                            if (byte_index == 2'd1) begin
                                dcr_we <= writes_allowed;
                                dcr_data <= rx_byte;
                            end
                        end
                        OP_START: begin
                            if (byte_index == 2'd1) begin
                                start_q <= rx_byte[0];
                            end
                        end
                        default: begin
                        end
                    endcase
                end
            end
        end
    end
endmodule
