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
| `scpasm243` | `src/ASM243.ASM` (SCP ASM 2.43) | the previous release, used the same way |
| `scpasm240` | `src/ASM240.ASM` (2.40 development snapshot) | built and tested, but not usable: see below |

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
with status 1 if the error count is non-zero. Source files still need **CRLF** line endings. A
source file without the DOS end-of-file mark (`^Z`, 1Ah) is treated as if it had one.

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

The macOS release binaries are not notarized, so macOS may refuse to run them after a browser
download. To allow them, run this in the unpacked folder:
`xattr -d com.apple.quarantine scpasm scpasm243 hex2bin`.

To self-test a cross-compiled build, set `RUN` to an emulator, for example
`CC="aarch64-linux-gnu-gcc -static" RUN=qemu-aarch64 ./build-native.sh`.

## Earlier versions and Tim Paterson's printed listings

[DOS-History/Paterson-Listings](https://github.com/DOS-History/Paterson-Listings) transcribes the
stack of fan-fold listings Tim Paterson kept from 1981-82. Two bundles are assembler listings of
ASM itself, with the address and encoded bytes of every line as his assembler printed them. The
sources and those two listings are included here (`src/ASM240.ASM`, `src/ASM243.ASM`,
`reference/ASM240.PRN`, `reference/ASM243.PRN`) and checked by `build-native.sh`:

- **2.43** (bundle 6, 4252 lines with symbol table). `scpasm243` is recompiled from the paper
  listing itself. Run on its own source with the `S` option it writes a listing **byte-identical**
  to the transcription. So does `ASM243.COM` under DOSBox (`build-dos.sh`).
- **2.40 development snapshot** (bundle 5, 3753 lines; its banner still says 2.31). ASM 2.44
  assembling this source reproduces the paper listing exactly, followed by the memory report that
  2.44 added. The assembler that results does not work, though: it drops the address word of
  direct memory operands (`MOV B,[COUNT],3` becomes `C6 06 03`). The binary does the same in
  DOSBox, and `scpasm240` matches it byte for byte, so it is kept as a curiosity and left out of
  the release archives.

The same toolchain assembles the other SCP-dialect sources in that repository with no errors:
the **86-DOS 1.00 kernel** (5446 bytes), the two PC-DOS 1.00 development kernels (5717 and 6211
bytes) and both CHKDSK versions. Those bundles are source printouts without encoded bytes, so the
check there is that the native tools and the DOS tools under DOSBox produce the same files.

## Building the rest of MS-DOS 1.25

Microsoft's [MS-DOS v1.25 source](https://github.com/microsoft/MS-DOS/tree/main/v1.25/source) has
seven files. Four are in SCP's dialect and build with this toolchain:

| Source | Result | Check |
|---|---|---|
| `ASM.ASM` | `ASM.COM` (8208 bytes) | self-hosting fixed point, and SCP ASM 2.42 |
| `HEX2BIN.ASM` | `HEX2BIN.COM` (470 bytes) | converts itself to itself |
| `IO.ASM` | SCP's I/O system for its S-100 machine (1655 bytes) | same bytes natively and under DOSBox |
| `TRANS.ASM` | `TRANS.COM`, the Z80 to 8086 translator (3079 bytes) | **identical to the original** `TRANS.COM` of 2 July 1982 |

`build-native.sh` assembles `IO` and `TRANS` as part of its self-test. The release has no
binaries of either, but the SCP MS-DOS 1.25 disk image that supplied ASM 2.42 (see above) does:
its `TRANS.COM` and `HEX2BIN.COM` are byte-identical to the ones built here (SHA-256
`1393fbbc…1b80be` and `e044f819…1e4498`). Its `IO.SYS` was built from a later, differently
configured `IO.ASM`, so for `IO` the check is that the native tools and the DOS tools agree.

The other three, `MSDOS.ASM`, `STDDOS.ASM` and `COMMAND.ASM`, had already been converted to
Microsoft MASM syntax by the time of 1.25, so SCP ASM cannot build the kernel or the command
interpreter.

## Fingerprinting SCP ASM output

`tools/fingerprint.py` examines an 8086 binary and estimates whether SCP ASM assembled it. It
needs only Python 3.

```sh
python3 tools/fingerprint.py DEBUG.COM -v
python3 tools/fingerprint.py IO.SYS --base 0
python3 tools/fingerprint.py image.bin --base 0x400 --offset 0x200 --size 0x800 --entry 0x403
```

It reads a `.COM` file (loaded at 100h), an MZ `.EXE` (the entry point's code segment) or a raw
image. Code is found by following jumps and calls from the entry point, then by trying the bytes
after each `RET` and `JMP` as the start of another routine; `--no-guess` turns the second step off
and `--entry` adds starting points.

The verdict rests on the encodings in the section below that no other assembler shares:

- **82h**: a byte `ADD`/`ADC`/`SUB`/`SBB`/`CMP` with an immediate encoded with 82h is decisive.
  The same instructions with a small immediate under 80h, and no 82h anywhere, count against.
- Word `OR`/`AND`/`XOR` shortened to `83h ib`, `AX,imm` in the 83h form, register-to-register
  instructions with the direction bit clear (NASM and most later assemblers), and MASM's
  `EB xx 90` forward jump all count against.
- Shown but not decisive: near `JMP`s to short-range targets, conditional jumps to a `RET`
  (the `Jcc RET` idiom) and `DM`-style strings with the high bit set on the last character.

Run on the binaries in the MS-DOS 1.25 release it reports `DEBUG.COM`, `EDLIN.COM` and
`DISKCOPY.COM` as SCP ASM output, and `COMMAND.COM`, `CHKDSK.COM`, `FORMAT.COM`, `SYS.COM`,
`BASIC.COM`, `EXE2BIN.EXE` and `LINK.EXE` as not.

ASM 2.42, 2.43 and 2.44 cannot be told apart this way. A probe of about 17,500 statements, every
mnemonic against every operand form, assembles to the same bytes and the same listing under all
three (2.42 run from the original binary in DOSBox). The 2.43 fix to 2.42 is two bytes in the
mnemonic lookup and only changes what happens to an unknown mnemonic.

Treat the verdict as a lead. Compiled code linked with other modules can show 82h next to signs of
another tool and reads as `unclear: mixed evidence`. A program with no byte arithmetic against an immediate reads as
`unclear`, a small one may have a single deciding instruction, and data mistaken for code can add
false counts; `-v` lists the addresses behind each count so they can be checked by hand.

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
- Byte `ADD` `ADC` `SUB` `SBB` `CMP` with an immediate use the undocumented **82h** alias of the 80h
  group when the value is known on the first pass and lies in -128..127 (`CMP CL,5` = `82 F9 05`);
  80h..FFh and forward references get 80h. `OR` `AND` `XOR` always use 80h, and their word forms
  always use `81h iw`, never the sign-extended 83h.
- Trailing `DS` buffers are not written to the output (the NASM build is trimmed to match).

`tools/force_next_ret.txt` lists the 4 source lines where `Jcc RET` must use the *next* `RET`
(found by letting NASM report out-of-range short jumps).

## Layout

```
src/ASM.ASM               assembler source (LF line endings; convert to CRLF for DOS)
src/HEX2BIN.ASM           HEX2BIN 1.02 source
src/IO.ASM, src/TRANS.ASM  the other SCP-dialect programs from MS-DOS 1.25 (build test inputs)
src/ASM240.ASM, ASM243.ASM  SCP ASM 2.40 (dev) and 2.43, from Paterson-Listings
reference/ASM240.PRN, ASM243.PRN  transcriptions of Paterson's printed listings of those
tools/scp2nasm.py         SCP dialect → NASM translator
tools/hex2bin.py          Intel HEX → .COM (86-DOS used HEX2BIN for this)
tools/compare.py          statement-by-statement comparison against the reference
tools/force_next_ret.txt  Jcc RET forward-resolution lines
tools/scp2c.py            static recompiler: SCP source + listing -> C
tools/fingerprint.py      estimate whether an 8086 binary was assembled by SCP ASM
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

The files in `src/` come from the MS-DOS v1.25 source that Microsoft published
under the MIT license at [microsoft/MS-DOS](https://github.com/microsoft/MS-DOS)
(Copyright (c) Microsoft Corporation), and from
[DOS-History/Paterson-Listings](https://github.com/DOS-History/Paterson-Listings), which is under
the same license and notice, as are the two listings taken from it. `ASM.COM`, `HEX2BIN.COM`, the reference listings and the
native `scpasm` / `hex2bin` programs are built from those sources and carry the same notice. The
translator, recompiler, runtime, build scripts and tests are Copyright (c) 2026 gage-marshall,
also under the MIT license.

## Running the assembler in DOSBox

Source files must have **CRLF** line endings: the assembler ends lines on CR. With LF-only input
it reports thousands of bogus errors. `ASM NAME` reads `NAME.ASM` and writes `NAME.HEX` and
`NAME.PRN`. Convert the HEX to a COM with `tools/hex2bin.py`.

```sh
dosbox -exit -c "mount c /path/to/dir" -c "c:" -c "RUN.BAT"   # RUN.BAT ends with: exit
```

Requires: Python 3, NASM, a C compiler (gcc) for the native build, and (optionally) DOSBox Staging.
