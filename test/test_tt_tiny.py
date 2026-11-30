"""Tests of the small Tiny Tapeout variant (`tt_um_xgpu_tiny`) driven only through its TT pins.

SPI master on ui_in[0] (sck), ui_in[1] (cs_n), ui_in[2] (mosi); MISO on uo_out[0], done on
uo_out[1], busy on uo_out[2]. Build with `-s tt_um_xgpu_tiny` (see `make test_tt_tiny`).
The variant has 1 core, 2 threads per core, 16 instruction words, 16 data bytes and no divider.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

from .helpers.logger import logger

OP_WR_PROG = 0x01
OP_WR_DATA = 0x02
OP_RD_DATA = 0x03
OP_WR_THREADS = 0x04
OP_START = 0x05
OP_STATUS = 0x07
OP_RESET = 0x08

SCK_HALF_PERIOD = 8  # clk cycles; sck = clk / 16, inside the f_clk / 10 limit of spi_slave

# C[i] = A[i] + B[i] for A at 0..3, B at 4..7, C at 8..11 (13 instructions, fits in 16 words)
VECADD_PROGRAM = [
    0b0101000011011110,  # MUL R0, %blockIdx, %blockDim
    0b0011000000001111,  # ADD R0, R0, %threadIdx         ; i = blockIdx * blockDim + threadIdx
    0b1001000100000000,  # CONST R1, #0                   ; baseA
    0b1001001000000100,  # CONST R2, #4                   ; baseB
    0b1001001100001000,  # CONST R3, #8                   ; baseC
    0b0011010000010000,  # ADD R4, R1, R0                 ; addr(A[i])
    0b0111010001000000,  # LDR R4, R4
    0b0011010100100000,  # ADD R5, R2, R0                 ; addr(B[i])
    0b0111010101010000,  # LDR R5, R5
    0b0011011001000101,  # ADD R6, R4, R5                 ; C[i] = A[i] + B[i]
    0b0011011100110000,  # ADD R7, R3, R0                 ; addr(C[i])
    0b1000000001110110,  # STR R7, R6
    0b1111000000000000,  # RET
]


class TtHost:
    """Bit-banged SPI master (mode 0) on the Tiny Tapeout pins."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 0b010  # cs_n high, sck low, mosi low

    def _drive(self, sck=None, cs_n=None, mosi=None):
        bits = {0: sck, 1: cs_n, 2: mosi}
        for position, value in bits.items():
            if value is not None:
                self.ui = (self.ui & ~(1 << position)) | (int(value) << position)
        self.dut.ui_in.value = self.ui

    @property
    def miso(self):
        return int(self.dut.uo_out.value) & 1

    async def frame(self, tx):
        dut = self.dut
        rx = []
        self._drive(cs_n=0)
        await ClockCycles(dut.clk, 6)
        for byte in tx:
            value = 0
            for bit in range(7, -1, -1):
                self._drive(mosi=(byte >> bit) & 1)
                await ClockCycles(dut.clk, SCK_HALF_PERIOD)
                self._drive(sck=1)
                value = (value << 1) | self.miso
                await ClockCycles(dut.clk, SCK_HALF_PERIOD)
                self._drive(sck=0)
            rx.append(value)
        await ClockCycles(dut.clk, 6)
        self._drive(cs_n=1)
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

    @property
    def done(self):
        return (int(self.dut.uo_out.value) >> 1) & 1

    @property
    def busy(self):
        return (int(self.dut.uo_out.value) >> 2) & 1


async def bring_up(dut):
    cocotb.start_soon(Clock(dut.clk, 20, units="ns").start())
    host = TtHost(dut)
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = host.ui
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 8)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    return host


async def run_kernel(host, timeout_polls=200):
    await host.start(1)
    for poll in range(timeout_polls):
        status = await host.status()
        if status & 0b01:
            assert host.done == 1, "done pin must match the status register"
            assert host.busy == 0, "busy must drop once the kernel is done"
            logger.info(f"Kernel finished after {poll + 1} status poll(s)")
            return
    raise AssertionError("kernel did not finish before timeout")


@cocotb.test()
async def test_tt_reset_and_pin_map(dut):
    host = await bring_up(dut)
    assert await host.status() == 0b00
    assert int(dut.uo_out.value) == 0, "all outputs must be low after reset"
    assert int(dut.uio_out.value) == 0 and int(dut.uio_oe.value) == 0, "bidirectional pins stay inputs"


@cocotb.test()
async def test_tt_data_memory_roundtrip(dut):
    host = await bring_up(dut)
    values = [0xA5, 0x00, 0xFF, 0x12, 0x34, 0x56]
    await host.write_data(values, address=4)
    assert await host.read_data(4, len(values)) == values
    assert await host.read_data(200, 2) == [0, 0], "addresses beyond the 16-byte memory read as zero"


@cocotb.test()
async def test_tt_vector_add_two_blocks(dut):
    host = await bring_up(dut)
    a = [1, 2, 3, 4]
    b = [10, 20, 30, 40]
    await host.write_program(VECADD_PROGRAM)
    await host.write_data(a + b)
    await host.set_threads(4)  # 2 threads per block -> 2 blocks run one after the other
    await run_kernel(host)
    assert await host.read_data(8, 4) == [x + y for x, y in zip(a, b)]


@cocotb.test()
async def test_tt_partial_block(dut):
    host = await bring_up(dut)
    await host.write_program(VECADD_PROGRAM)
    await host.write_data([5, 6, 7, 8, 1, 1, 1, 1] + [0xEE] * 4 + [0xEE] * 4)
    await host.set_threads(3)  # one full block and one block with a single active thread
    await run_kernel(host)
    assert await host.read_data(8, 4) == [6, 7, 8, 0xEE], "the fourth element must stay untouched"


@cocotb.test()
async def test_tt_soft_reset_and_rerun(dut):
    host = await bring_up(dut)
    await host.write_program(VECADD_PROGRAM)
    await host.write_data([1, 2, 3, 4, 1, 1, 1, 1])
    await host.set_threads(4)
    await run_kernel(host)
    assert await host.read_data(8, 4) == [2, 3, 4, 5]
    await host.soft_reset()
    assert await host.status() == 0b00
    await host.write_data([9, 9, 9, 9, 1, 2, 3, 4])
    await host.set_threads(4)
    await run_kernel(host)
    assert await host.read_data(8, 4) == [10, 11, 12, 13]


@cocotb.test()
async def test_tt_divider_removed_returns_ff(dut):
    host = await bring_up(dut)
    program = [
        0b1001000100001000,  # CONST R1, #8
        0b1001001000000010,  # CONST R2, #2
        0b0110001100010010,  # DIV R3, R1, R2                 ; unsupported in this variant
        0b1001010000000000,  # CONST R4, #0
        0b1000000001000011,  # STR R4, R3                     ; data[0] = R3
        0b1111000000000000,  # RET
    ]
    await host.write_program(program)
    await host.set_threads(1)
    await run_kernel(host)
    assert (await host.read_data(0, 1))[0] == 0xFF, "DIV must return 0xFF when the divider is removed"
