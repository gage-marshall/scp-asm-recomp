# scp-asm-recomp

Rebuilding Tim Paterson's **Seattle Computer Products 8086 Assembler v2.44** (1983, 86-DOS / MS-DOS)
from its original source with a modern assembler (NASM), byte-for-byte.

The source is written in SCP's own assembler dialect, which no modern assembler accepts directly.
`tools/scp2nasm.py` translates it to NASM syntax; with `--exact` the NASM build is
**byte-identical** to what the original assembler produces when it assembles itself.

```
$ ./build.sh
8208 bytes, checksums OK
SCP-built 8208 bytes; NASM-built 8208 bytes; ...
differing bytes: 0 of 8208
 3217  identical
build/ASM.COM: OK
```

SHA-256 of the rebuilt `ASM.COM`: `437b2dce4a6297d882d9dd8eef042771befa25fe5e8c21f1b98fab361b13806b`

## How it was verified

1. `ASM.ASM` translated to NASM, assembled, and run in DOSBox Staging. It assembles a test program
   (`tests/HELLO.ASM`) that runs correctly.
2. **Dogfooding:** the NASM-built assembler assembled its own source in DOSBox (0 errors) →
   `reference/ASM.HEX` + `reference/ASM.PRN`.
3. **Fixed point:** that output, run again on the same source, reproduces itself exactly
   (generation 2 == generation 1).
4. The NASM translation was refined until every one of the 3,217 statements matches the
   reference output.

5. **Genuine assembler check:** an original SCP ASM **v2.42** binary (18 Aug 1982, from an SCP
   MS-DOS 1.25 disk image; SHA-256 `deb6f780…0106`, not included) was run on the 2.44 source in
   DOSBox. It produces exactly the same `ASM.HEX` and the same listing (apart from the memory
   report that 2.44 added), so the reference output is confirmed by an independent original tool.

## Native command-line toolchain (Windows, Linux, macOS)

`build-native.sh` **statically recompiles** the 86-DOS toolchain to C and compiles it into native
programs. No emulator or DOSBox is needed.

| Program | Source | What it does |
|---|---|---|
| `scpasm` | `src/ASM.ASM` (SCP ASM 2.44) | `scpasm NAME` reads `NAME.ASM`, writes `NAME.HEX` + `NAME.PRN` |
| `hex2bin` | `src/HEX2BIN.ASM` (HEX2BIN 1.02) | `hex2bin NAME [offset]` reads `NAME.HEX`, writes `NAME.COM` |

```
$ ./build-native.sh
...
scpasm self-test passed: outputs identical to SCP ASM under DOS
hex2bin self-test passed: native toolchain rebuilds ASM.COM byte-for-byte

> scpasm hello
> hex2bin hello          (HELLO.COM, ready to run under DOS)
```

The self-test runs the whole native toolchain on the assembler's own source: `scpasm ASM` then
`hex2bin ASM` produces the verified 2.44 `ASM.COM` (SHA-256 `437b2dce…3806b`). HEX2BIN itself is
assembled by the native `scpasm` (output identical to the DOS assembler's) and converts its own
HEX file back into itself.

How it works:

- `tools/scp2c.py` turns every instruction into C. Semantics come from the source text; branch
  targets and conditions are decoded from the encoded bytes in the SCP listing, and each
  instruction's operand width is checked against its opcode. `RET` and `JMP [BX]` go through an
  address `switch`. Segment registers, `SEG` overrides and `REP` prefixes are supported.
- The program's verified `.COM` image is embedded and loaded into a 1 MB segmented memory, so every
  table and string is byte-exact. A write into code aborts (no self-modifying code is used).
- `runtime/scprt.h` provides the registers, segment registers and flags (including PF/AF for
  `LAHF`/`SAHF`) and a DOS shim: FCB open/create/close/sequential read/random block write, set DMA,
  create program segment (HEX2BIN's output buffer), console output, the CP/M-style `CALL 5` entry,
  and `INT 20h`/`JMP 0` exit.

Cross-checks against the originals running in DOSBox (HEX, PRN, COM and console output all
byte-identical):

- `scpasm`: its own source, HELLO, a file with errors, the `S` symbol-table option, the HEX/PRN
  drive-letter options, a missing file and a bad drive letter.
- `hex2bin`: ASM, HELLO, itself, a corrupt HEX file, a missing file, and `0` / `-80` / `+10` load
  offsets. Not reproducible: when the output reaches the top ~1 KB of HEX2BIN's 64 KB output
  segment, that segment overlaps HEX2BIN's own stack, and the file picks up whatever the DOS left
  on the stack (it differs between DOS implementations).

Host behaviour: drive letters are ignored (files are in the current directory and found
case-insensitively); printer output (the assembler's `P` option) goes to stdout; `scpasm` exits
with status 1 if the error count is non-zero. Source files still need **CRLF** line endings.

Building needs a C compiler (`cc` by default, override with `CC=`), NASM, Python 3 and a POSIX
shell. The C uses only portable C99 plus POSIX `dirent`/`ftruncate` and assumes a little-endian
host. The Windows build depends only on the system UCRT (MSYS2 `ucrt64` gcc; on Windows the
programs are `scpasm.exe` and `hex2bin.exe`).

| Host | Status |
|---|---|
| Windows x86-64 (MSYS2 ucrt64 gcc) | self-test passes, run in CI |
| Linux x86-64, x86 (32-bit), ARM64 (gcc, clang) | self-test passes, run in CI |
| macOS ARM64 (Apple clang) | self-test passes, run in CI |
| DOS (the original `ASM.COM` / `HEX2BIN.COM`) | `build-dos.sh` self-test under DOSBox, run in CI |

On DOS the toolchain is simply the rebuilt originals: `build/ASM.COM` and `build/HEX2BIN.COM`.
`build-dos.sh` runs them headless in DOSBox on their own sources and checks the results against
the reference output.

To self-test a cross-compiled build, set `RUN` to an emulator, for example
`CC="aarch64-linux-gnu-gcc -static" RUN=qemu-aarch64 ./build-native.sh`.

## SCP dialect → NASM

| SCP | NASM / meaning |
|---|---|
| `LODB` `STOB` `MOVB` `CMPB` `SCAB` (+`W`) | `LODSB` `STOSB` `MOVSB` `CMPSB` `SCASB` |
| `UP` / `DOWN` | `CLD` / `STD` |
| `JP`, `JMPS` | short `JMP` (EBh): `JP` is *not* jump-if-parity |
| `JMP`, `CALL` | always near (pinned with `STRICT NEAR`) |
| `Jcc RET` | jump to the previous `RET` if in short range, else the next one |
| `MOV B,[X],5` / `W,` | `MOV BYTE [X],5` / `WORD` |
| memory op with no size or register | defaults to **word** |
| `DM 'text'` | `DB` with the high bit set on the last byte |
| `DS n` | `TIMES n db 0` |
| `SHL AL` (no count) | `SHL AL,1` |
| `MUL AX,BX` | `MUL BX` |
| `PUT 100H` | dropped (load address for the HEX file) |
| labels `LOOP` `IF` `END` `ORG` `OUT` `ALIGN` `DEFAULT` | prefixed `L_` |

## SCP ASM's encoding choices

Reproduced by `nasm -Ox` plus the translator (raw `DB` lines in `--exact` mode):

- Word immediates that fit in a byte use sign-extended `83h /r ib`; `AX,imm` uses the accumulator form (`3D iw`).
- reg,reg ALU/MOV set the **direction bit** (ModRM reg field = destination): `OR AL,AL` = `0A C0`, not `08 C0`.
- `XCHG r,r`: reg field = 1st operand for 8-bit, 2nd operand for 16-bit.
- `CMP r/m8,imm8` uses the undocumented **82h** alias of the 80h group; other byte-immediate ops use 80h.
- Trailing `DS` buffers are not written to the output (the NASM build is trimmed to match).

`tools/force_next_ret.txt` lists the 4 source lines where `Jcc RET` must use the *next* `RET`
(found by letting NASM report out-of-range short jumps).

## Layout

```
src/ASM.ASM               assembler source (LF line endings; convert to CRLF for DOS)
src/HEX2BIN.ASM           HEX2BIN 1.02 source
tools/scp2nasm.py         SCP dialect → NASM translator
tools/hex2bin.py          Intel HEX → .COM (86-DOS used HEX2BIN for this)
tools/compare.py          statement-by-statement comparison against the reference
tools/force_next_ret.txt  Jcc RET forward-resolution lines
tools/scp2c.py            static recompiler: SCP source + listing -> C
runtime/scprt.h           8086 state, ALU/flags, DOS FCB shim for the recompiled program
reference/ASM.HEX/.PRN/.OUT  output of SCP ASM assembling itself under DOS (DOSBox)
reference/HEX2BIN.HEX/.PRN/.OUT  output of SCP ASM assembling HEX2BIN under DOS
tests/HELLO.ASM (+ .HEX/.PRN/.OUT/.COM)  small test program and its reference outputs
build.sh                  translate, assemble with NASM, verify
build-native.sh           recompile to native scpasm + hex2bin executables and self-test
build-dos.sh              self-test ASM.COM + HEX2BIN.COM under DOSBox
```

## License

MIT; see [LICENSE](LICENSE).

`src/ASM.ASM` and `src/HEX2BIN.ASM` come from the MS-DOS v1.25 source that Microsoft published
under the MIT license at [microsoft/MS-DOS](https://github.com/microsoft/MS-DOS)
(Copyright (c) Microsoft Corporation). `ASM.COM`, `HEX2BIN.COM`, the reference listings and the
native `scpasm` / `hex2bin` programs are built from those sources and carry the same notice. The
translator, recompiler, runtime, build scripts and tests are Copyright (c) 2026 Gage Marshall,
also under the MIT license.

## Running the assembler in DOSBox

Source files must have **CRLF** line endings: the assembler ends lines on CR. With LF-only input
it reports thousands of bogus errors. `ASM NAME` reads `NAME.ASM` and writes `NAME.HEX` and
`NAME.PRN`. Convert the HEX to a COM with `tools/hex2bin.py`.

```sh
dosbox -exit -c "mount c /path/to/dir" -c "c:" -c "RUN.BAT"   # RUN.BAT ends with: exit
```

Requires: Python 3, NASM, a C compiler (gcc) for the native build, and (optionally) DOSBox Staging.
