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
