## How it works

XGPU Tiny is a small SIMT (single instruction, multiple threads) GPU core. One core runs blocks of
2 threads; each thread has its own ALU, load/store unit, program counter and 16 8-bit registers.
The program (16 instruction words of 16 bits) and the data (16 bytes) live in flip-flop
memories on the chip and are loaded over a 4-wire SPI port. There is no hardware divider: `DIV`
returns `0xFF`.

Instructions: `NOP, BRnzp, CMP, ADD, SUB, MUL, DIV, LDR, STR, CONST, RET`. `CMP` is a signed compare
that sets the n (rs < rt), z (rs == rt) and p (rs > rt) flags used by `BRnzp`. The registers
`R13`, `R14` and `R15` hold `%blockIdx`, `%blockDim` (2) and `%threadIdx`.

### SPI protocol (mode 0, MSB first, one command per chip-select frame)

| Command | Meaning |
| --- | --- |
| `01 addr {hi lo}*` | write program words (address auto-increments) |
| `02 addr {byte}*` | write data bytes |
| `03 addr {x}*` | read data bytes (one byte returned per extra byte clocked) |
| `04 count` | set the number of threads to run |
| `05 01` | start the kernel |
| `07 x` | read status `{6'b0, busy, done}` |
| `08` | soft reset (clears done and the thread count, keeps the program) |

Writes are ignored while `busy` is high. Sequence: reset, write program, write data, set thread
count, start, poll status until `done`, read results, soft reset before the next kernel.
Keep the SPI clock below `clk / 10` (2.5 MHz at 25 MHz).

## How to test

Run the cocotb tests in the XGPU repository (`make test_tt_tiny`). They drive only the pins above and
run a vector add (`C[i] = A[i] + B[i]`) over SPI, including a partial last block.

## External hardware

A microcontroller or FPGA acting as an SPI master (mode 0). `uo[1]` (done) and `uo[2]` (busy) can drive LEDs.
