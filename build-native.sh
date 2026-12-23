#!/bin/sh
# Statically recompile the 86-DOS toolchain to native command-line programs:
#   scpasm   SCP 8086 Assembler 2.44   (src/ASM.ASM)
#   hex2bin  HEX2BIN 1.02              (src/HEX2BIN.ASM)
# and self-test both against output recorded from the originals running under DOS.
set -e
cd "$(dirname "$0")"
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
sha256check() {  # verify "HASH  FILE" on stdin (macOS has shasum instead of sha256sum)
    if command -v sha256sum >/dev/null 2>&1; then sha256sum -c -; else shasum -a 256 -c -; fi
}
CC=${CC:-cc}
# macOS: run on any Apple Silicon Mac, not only the build machine's OS version or later
export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-11.0}
# RUN: optional prefix for running a cross-compiled build, e.g. RUN=qemu-aarch64
CFLAGS="-O2 -Wall -Wno-unused-label -Iruntime"
crlf() {  # copy a source file with CRLF line endings, as the DOS assembler requires
    "$PYTHON" -c "import sys; d=open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(d.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))" "$1" "$2"
}

# ---- scpasm ------------------------------------------------------------------
PYTHON="$PYTHON" ./build.sh                                      # verified ASM.COM image -> build/ASM.COM
"$PYTHON" tools/scp2c.py src/ASM.ASM reference/ASM.PRN build/ASM.COM build/scpasm.c --errcount ERRCNT
$CC $CFLAGS -o build/scpasm build/scpasm.c

rm -rf build/selftest && mkdir -p build/selftest
crlf src/ASM.ASM build/selftest/ASM.ASM
crlf src/HEX2BIN.ASM build/selftest/HEX2BIN.ASM
cp tests/HELLO.ASM build/selftest/
cd build/selftest
$RUN ../scpasm ASM > ASM.OUT
$RUN ../scpasm HELLO > HELLO.OUT
$RUN ../scpasm HEX2BIN > HEX2BIN.OUT
for f in ASM.HEX ASM.PRN ASM.OUT HEX2BIN.HEX HEX2BIN.PRN HEX2BIN.OUT; do cmp $f ../../reference/$f; done
for f in HELLO.HEX HELLO.PRN HELLO.OUT; do cmp $f ../../tests/$f; done
echo "scpasm self-test passed: outputs identical to SCP ASM under DOS"
cd ../..

# ---- hex2bin -----------------------------------------------------------------
# Bootstrap HEX2BIN.COM from the native assembler's HEX output with tools/hex2bin.py
"$PYTHON" tools/hex2bin.py build/selftest/HEX2BIN.HEX build/HEX2BIN.COM
echo "e044f819c20821687e09d7d2789a47068a304a285a8fd23c60d436b2251e4498  build/HEX2BIN.COM" | sha256check
"$PYTHON" tools/scp2c.py src/HEX2BIN.ASM reference/HEX2BIN.PRN build/HEX2BIN.COM build/hex2bin.c
$CC $CFLAGS -o build/hex2bin build/hex2bin.c

cd build/selftest
cp HEX2BIN.HEX H2B.HEX
$RUN ../hex2bin ASM > /dev/null                      # ASM.HEX from scpasm above
$RUN ../hex2bin HELLO > /dev/null
$RUN ../hex2bin H2B > /dev/null
cmp ASM.COM ../ASM.COM                          # the verified 2.44 binary
cmp HELLO.COM ../../tests/HELLO.COM             # HEX2BIN under DOS
cmp H2B.COM ../HEX2BIN.COM                      # converts itself to itself
echo "hex2bin self-test passed: native toolchain rebuilds ASM.COM byte-for-byte"

# ---- other SCP-dialect programs from the MS-DOS 1.25 source release -----------
# IO.ASM (SCP's I/O system) and TRANS.ASM (Z80 to 8086 translator). The hashes
# are of the output of the original tools assembling the same files in DOSBox;
# TRANS.COM is also the hash of the original TRANS.COM on SCP's MS-DOS 1.25 disk.
crlf ../../src/IO.ASM IO.ASM
crlf ../../src/TRANS.ASM TRANS.ASM
for n in IO TRANS; do $RUN ../scpasm $n > /dev/null; $RUN ../hex2bin $n > /dev/null; done
sha256check <<EOF
00619b559e00a027bc473ec095506ea18fcfa3e28dd45cde3aaa7639ec49cb27  IO.COM
1393fbbc25cb5e30d5a2ca820fc85a7061a54fc6bbb22693663a1645dd1b80be  TRANS.COM
EOF
echo "IO and TRANS from MS-DOS 1.25 assemble to the same bytes as under DOS"

# ---- earlier assembler versions, from Tim Paterson's printed listings --------------
# src/ASM240.ASM, src/ASM243.ASM and reference/ASM240.PRN, ASM243.PRN come from
# github.com/DOS-History/Paterson-Listings: the sources, and transcriptions of the
# assembler listings Paterson printed at the time. The recompiler takes the paper
# listing itself as its input.
crlf ../../src/ASM240.ASM ASM240.ASM
crlf ../../src/ASM243.ASM ASM243.ASM
for v in 240 243; do $RUN ../scpasm ASM$v > /dev/null; $RUN ../hex2bin ASM$v > /dev/null; cp ASM$v.COM ..; done
sha256check <<EOF
599be8e2e580a708eca6d21cf7a88bf0c16dea0bac626a54fea096f22a7094eb  ASM240.COM
dc8552d954628a01cd8c988cdb1ab3a2c7ec351c63d4af8805bf0ebed1024383  ASM243.COM
EOF
# 2.44's listing of the 2.40 source is the paper listing plus the memory report 2.44 added
"$PYTHON" -c "import sys; a=open(sys.argv[1],'rb').read().rstrip(b'\x1a'); b=open(sys.argv[2],'rb').read(); sys.exit(not b.startswith(a))" ../../reference/ASM240.PRN ASM240.PRN
cd ../..
for v in 240 243; do
    "$PYTHON" tools/scp2c.py src/ASM$v.ASM reference/ASM$v.PRN build/ASM$v.COM build/scpasm$v.c --errcount ERRCNT
    $CC $CFLAGS -o build/scpasm$v build/scpasm$v.c
done
cd build/selftest
$RUN ../scpasm243 ASM243 S > /dev/null          # S: with symbol table, as Paterson printed it
cmp ASM243.PRN ../../reference/ASM243.PRN
echo "scpasm243 self-test passed: reproduces Paterson's printed 2.43 listing byte-for-byte"
# The 2.40 development snapshot drops the address of direct memory operands, under DOS
# too; the hashes are of what the same binary writes for its own source in DOSBox.
$RUN ../scpasm240 ASM240 > /dev/null || true
sha256check <<EOF
93a2fcd09489b6a29617876c324ec35057a54a6d3816bd7dffd19d153f750f33  ASM240.PRN
ef76f34536f95a6906857a39f0df85e2d272bc77e590ff940c2d6072b666ee73  ASM240.HEX
EOF
echo "scpasm240 self-test passed: behaves as ASM 2.40 (dev) does under DOS"

# ---- fingerprinter -------------------------------------------------------------
for f in ASM.COM IO.COM TRANS.COM H2B.COM; do
    "$PYTHON" ../../tools/fingerprint.py $f | grep -q '^verdict: SCP ASM$' || { echo "fingerprint.py: $f not recognised" >&2; exit 1; }
done
echo "fingerprint.py recognises all four as SCP ASM output"
