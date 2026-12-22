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

## Native command-line build (Windows, and other hosts)

`build-native.sh` **statically recompiles** the assembler to C and compiles it into a native
program, `scpasm.exe`. No emulator or DOSBox is needed.

```
$ ./build-native.sh
...
2307 instructions -> build/scpasm.c
native self-test passed: outputs identical to SCP ASM under DOS

> scpasm hello          (reads HELLO.ASM, writes HELLO.HEX and HELLO.PRN)
```

- `tools/scp2c.py` turns every instruction of `ASM.ASM` into C. Semantics come from the source
  text; branch targets and conditions are decoded from the encoded bytes in the SCP listing, and
  each instruction's operand width is checked against its opcode. `RET` and `JMP [BX]` go through
  an address `switch`.
- The verified `ASM.COM` image is embedded as the program's 64 KB memory, so every table and
  string is byte-exact. A write into code aborts (no self-modifying code is used).
- `runtime/scprt.h` provides the registers and flags (including PF/AF for `LAHF`/`SAHF`) and a DOS
  shim: FCB open/create/close/sequential read/random block write, console output, the CP/M-style
  `CALL 5` entry, and `INT 20h`/`JMP 0` exit.
- The self-test assembles `ASM.ASM` and `tests/HELLO.ASM` and checks that the HEX, PRN and console
  output are **byte-identical** to the assembler running under DOS. Error reporting, the `S`
  symbol-table option, and the HEX/PRN drive-letter options were also cross-checked against
  DOSBox.
- Host behaviour: drive letters are ignored (files are in the current directory and found
  case-insensitively); printer output (`P` option) goes to stdout; the exit status is 1 if the
  error count is non-zero. Source files still need **CRLF** line endings.
- The Windows build depends only on the system UCRT (MSYS2 `ucrt64` gcc). The C uses only
  portable C99 plus POSIX `dirent`/`ftruncate`, so other hosts should build with `CC=cc`.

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
src/ASM.ASM               original source (LF line endings; convert to CRLF for DOS)
tools/scp2nasm.py         SCP dialect → NASM translator
tools/hex2bin.py          Intel HEX → .COM (86-DOS used HEX2BIN for this)
tools/compare.py          statement-by-statement comparison against the reference
tools/force_next_ret.txt  Jcc RET forward-resolution lines
tools/scp2c.py            static recompiler: SCP source + listing -> C
runtime/scprt.h           8086 state, ALU/flags, DOS FCB shim for the recompiled program
reference/ASM.HEX/.PRN/.OUT  output of SCP ASM assembling itself under DOS (DOSBox)
tests/HELLO.ASM (+ .HEX/.PRN/.OUT)  small test program and its reference outputs
build.sh                  translate, assemble with NASM, verify
build-native.sh           recompile to a native scpasm executable and self-test
```

## Running the assembler in DOSBox

Source files must have **CRLF** line endings: the assembler ends lines on CR. With LF-only input
it reports thousands of bogus errors. `ASM NAME` reads `NAME.ASM` and writes `NAME.HEX` and
`NAME.PRN`. Convert the HEX to a COM with `tools/hex2bin.py`.

```sh
dosbox -exit -c "mount c /path/to/dir" -c "c:" -c "RUN.BAT"   # RUN.BAT ends with: exit
```

Requires: Python 3, NASM, a C compiler (gcc) for the native build, and (optionally) DOSBox Staging.
