"""End-to-end tests of the tapeout top (`xgpu_chip`) driven only through its SPI host port.

The DUT has no memory buses: program and data live on chip, and the testbench acts as an
SPI master (mode 0, MSB first). Build with `-s xgpu_chip` (see `make test_chip_spi`).
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

from .helpers.logger import logger

OP_WR_PROG = 0x01
OP_WR_DATA = 0x02
OP_RD_DATA = 0x03
OP_WR_THREADS = 0x04
OP_START = 0x05
OP_STATUS = 0x07
OP_RESET = 0x08

SCK_HALF_PERIOD = 8  # clk cycles; sck = clk / 16, inside the f_clk / 10 limit of spi_slave

# Same kernels as test_matadd.py / test_matmul.py
MATADD_PROGRAM = [
    0b0101000011011110,  # MUL R0, %blockIdx, %blockDim
    0b0011000000001111,  # ADD R0, R0, %threadIdx         ; i = blockIdx * blockDim + threadIdx
    0b1001000100000000,  # CONST R1, #0                   ; baseA
    0b1001001000001000,  # CONST R2, #8                   ; baseB
    0b1001001100010000,  # CONST R3, #16                  ; baseC
    0b0011010000010000,  # ADD R4, R1, R0                 ; addr(A[i])
    0b0111010001000000,  # LDR R4, R4
    0b0011010100100000,  # ADD R5, R2, R0                 ; addr(B[i])
    0b0111010101010000,  # LDR R5, R5
    0b0011011001000101,  # ADD R6, R4, R5                 ; C[i] = A[i] + B[i]
    0b0011011100110000,  # ADD R7, R3, R0                 ; addr(C[i])
    0b1000000001110110,  # STR R7, R6
    0b1111000000000000,  # RET
]

MATMUL_PROGRAM = [
    0b0101000011011110,  # MUL R0, %blockIdx, %blockDim
    0b0011000000001111,  # ADD R0, R0, %threadIdx         ; i = blockIdx * blockDim + threadIdx
    0b1001000100000001,  # CONST R1, #1                   ; increment
    0b1001001000000010,  # CONST R2, #2                   ; N
    0b1001001100000000,  # CONST R3, #0                   ; baseA
    0b1001010000000100,  # CONST R4, #4                   ; baseB
    0b1001010100001000,  # CONST R5, #8                   ; baseC
    0b0110011000000010,  # DIV R6, R0, R2                 ; row = i // N
    0b0101011101100010,  # MUL R7, R6, R2
    0b0100011100000111,  # SUB R7, R0, R7                 ; col = i % N
    0b1001100000000000,  # CONST R8, #0                   ; acc = 0
    0b1001100100000000,  # CONST R9, #0                   ; k = 0
    0b0101101001100010,  # LOOP: MUL R10, R6, R2
    0b0011101010101001,  #   ADD R10, R10, R9
    0b0011101010100011,  #   ADD R10, R10, R3
    0b0111101010100000,  #   LDR R10, R10
    0b0101101110010010,  #   MUL R11, R9, R2
    0b0011101110110111,  #   ADD R11, R11, R7
    0b0011101110110100,  #   ADD R11, R11, R4
    0b0111101110110000,  #   LDR R11, R11
    0b0101110010101011,  #   MUL R12, R10, R11
    0b0011100010001100,  #   ADD R8, R8, R12
    0b0011100110010001,  #   ADD R9, R9, R1
    0b0010000010010010,  #   CMP R9, R2
    0b0001100000001100,  #   BRn LOOP
    0b0011100101010000,  # ADD R9, R5, R0                 ; addr(C[i])
    0b1000000010011000,  # STR R9, R8
    0b1111000000000000,  # RET
]


class SpiHost:
    """Bit-banged SPI master (mode 0) that talks to the chip pins."""

    def __init__(self, dut):
        self.dut = dut

    async def reset_pins(self):
        self.dut.spi_cs_n.value = 1
        self.dut.spi_sck.value = 0
        self.dut.spi_mosi.value = 0

    async def frame(self, tx):
        """Send one chip-select frame and return the bytes read back on MISO."""
        dut = self.dut
        rx = []
        dut.spi_cs_n.value = 0
        await ClockCycles(dut.clk, 6)
        for byte in tx:
            value = 0
            for bit in range(7, -1, -1):
                dut.spi_mosi.value = (byte >> bit) & 1
                await ClockCycles(dut.clk, SCK_HALF_PERIOD)
                dut.spi_sck.value = 1
                value = (value << 1) | int(dut.spi_miso.value)
                await ClockCycles(dut.clk, SCK_HALF_PERIOD)
                dut.spi_sck.value = 0
            rx.append(value)
        await ClockCycles(dut.clk, 6)
        dut.spi_cs_n.value = 1
        await ClockCycles(dut.clk, 6)
        return rx

    async def write_program(self, words, address=0):
        payload = []
        for word in words:
            payload += [(word >> 8) & 0xFF, word & 0xFF]
        await self.frame([OP_WR_PROG, address] + payload)

    async def write_data(self, values, address=0):
        await self.frame([OP_WR_DATA, address] + list(values))

    async def read_data(self, address, count):
        rx = await self.frame([OP_RD_DATA, address] + [0x00] * count)
        return rx[2:2 + count]

    async def set_threads(self, count):
        await self.frame([OP_WR_THREADS, count])

    async def start(self, enable=1):
        await self.frame([OP_START, enable])

    async def soft_reset(self):
        await self.frame([OP_RESET])

    async def status(self):
        rx = await self.frame([OP_STATUS, 0x00])
        return rx[1]


async def bring_up(dut):
    cocotb.start_soon(Clock(dut.clk, 20, units="ns").start())
    host = SpiHost(dut)
    await host.reset_pins()
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 8)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    return host


async def run_kernel(dut, host, timeout_polls=200):
    await host.start(1)
    for poll in range(timeout_polls):
        status = await host.status()
        if status & 0b01:
            assert int(dut.done.value) == 1, "done pin must match the status register"
            assert int(dut.busy.value) == 0, "busy must drop once the kernel is done"
            logger.info(f"Kernel finished after {poll + 1} status poll(s)")
            return
    raise AssertionError("kernel did not finish before timeout")


@cocotb.test()
async def test_chip_reset_state(dut):
    host = await bring_up(dut)
    assert await host.status() == 0b00, "done and busy must be low after reset"
    assert int(dut.done.value) == 0
    assert int(dut.busy.value) == 0
    assert int(dut.spi_miso.value) == 0, "MISO must idle low when not selected"


@cocotb.test()
async def test_chip_data_memory_roundtrip(dut):
    host = await bring_up(dut)
    values = [0xA5, 0x00, 0xFF, 0x12, 0x34, 0x56, 0x78, 0x9A]
    await host.write_data(values, address=10)
    assert await host.read_data(10, len(values)) == values, "burst write/read must round-trip"
    assert await host.read_data(12, 3) == values[2:5], "read must start at the requested address"
    assert await host.read_data(200, 2) == [0, 0], "addresses beyond the memory depth read as zero"


@cocotb.test()
async def test_chip_matadd_over_spi(dut):
    host = await bring_up(dut)
    a = [0, 1, 2, 3, 4, 5, 6, 7]
    b = [10, 11, 12, 13, 14, 15, 16, 17]
    await host.write_program(MATADD_PROGRAM)
    await host.write_data(a + b)
    await host.set_threads(8)
    await run_kernel(dut, host)
    result = await host.read_data(16, 8)
    assert result == [x + y for x, y in zip(a, b)], f"matadd mismatch: {result}"


@cocotb.test()
async def test_chip_matmul_over_spi(dut):
    host = await bring_up(dut)
    a = [1, 2, 3, 4]
    b = [1, 2, 3, 4]
    await host.write_program(MATMUL_PROGRAM)
    await host.write_data(a + b)
    await host.set_threads(4)
    await run_kernel(dut, host)
    result = await host.read_data(8, 4)
    expected = [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
    ]
    assert result == expected, f"matmul mismatch: {result} != {expected}"


@cocotb.test()
async def test_chip_soft_reset_and_rerun(dut):
    host = await bring_up(dut)
    await host.write_program(MATADD_PROGRAM)
    await host.write_data([1, 2, 3, 4, 5, 6, 7, 8] + [1] * 8)
    await host.set_threads(8)
    await run_kernel(dut, host)
    assert await host.read_data(16, 8) == [2, 3, 4, 5, 6, 7, 8, 9]

    await host.soft_reset()
    assert await host.status() == 0b00, "soft reset must clear done"

    # Program memory survives a soft reset; load new inputs and run the same kernel again
    await host.write_data([10, 20, 30, 40, 50, 60, 70, 80] + [5] * 8)
    await host.set_threads(8)
    await run_kernel(dut, host)
    assert await host.read_data(16, 8) == [15, 25, 35, 45, 55, 65, 75, 85]


@cocotb.test()
async def test_chip_busy_blocks_host_writes(dut):
    host = await bring_up(dut)
    a = [1, 2, 3, 4]
    b = [1, 2, 3, 4]
    await host.write_program(MATMUL_PROGRAM)  # long kernel: still running after one more SPI frame
    await host.write_data(a + b)
    await host.set_threads(4)
    await host.start(1)

    # Overwrite matrix A[0] while the kernel runs; the write must be dropped.
    await host.write_data([0xEE], address=0)
    assert int(dut.busy.value) == 1, "kernel finished before the write frame did; test needs a longer kernel"

    for _ in range(200):
        if (await host.status()) & 0b01:
            break
    else:
        raise AssertionError("kernel did not finish")

    assert await host.read_data(0, 1) == [a[0]], "write while busy must be ignored"
    result = await host.read_data(8, 4)
    expected = [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
    ]
    assert result == expected, f"results corrupted by a write while busy: {result}"


# CMP / branch semantics: n = rs < rt, z = rs == rt, p = rs > rt
CMP_PROGRAM = [
    0b1001000100000011,  # CONST R1, #3
    0b1001001000000101,  # CONST R2, #5
    0b1001001100010100,  # CONST R3, #20                  ; result address
    0b0010000000100001,  # CMP R2, R1                     ; 5 > 3, so p is set and n is clear
    0b0001100000000111,  # BRn #7                         ; must NOT branch
    0b1001010000000001,  # CONST R4, #1                   ; reached when BRn is correctly not taken
    0b0001001000001000,  # BRp #8                         ; must branch over the next instruction
    0b1001010000001001,  # CONST R4, #9                   ; reached only if BRn wrongly branched
    0b1000000000110100,  # STR R3, R4
    0b1111000000000000,  # RET
]


@cocotb.test()
async def test_chip_cmp_branch_semantics(dut):
    host = await bring_up(dut)
    await host.write_program(CMP_PROGRAM)
    await host.write_data([0] * 24)
    await host.set_threads(1)
    await run_kernel(dut, host)
    assert await host.read_data(20, 1) == [1], "BRn must not branch and BRp must branch when rs > rt"


@cocotb.test()
async def test_chip_partial_block_thread_counts(dut):
    """Thread counts that are not a multiple of THREADS_PER_BLOCK (4) must not hang."""
    host = await bring_up(dut)
    await host.write_program(MATADD_PROGRAM)
    for threads in (1, 2, 3, 5, 7):
        a = [(7 * i + 3) & 0xFF for i in range(8)]
        b = [(11 * i + 1) & 0xFF for i in range(8)]
        await host.soft_reset()
        await host.write_data(a + b + [0] * 8)
        await host.set_threads(threads)
        await run_kernel(dut, host)
        result = await host.read_data(16, 8)
        expected = [(a[i] + b[i]) & 0xFF for i in range(threads)] + [0] * (8 - threads)
        assert result == expected, f"threads={threads}: {result} != {expected}"
