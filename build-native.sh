#!/bin/sh
# Statically recompile the 86-DOS toolchain to native command-line programs:
#   scpasm   SCP 8086 Assembler 2.44   (src/ASM.ASM)
#   hex2bin  HEX2BIN 1.02              (src/HEX2BIN.ASM)
# and self-test both against output recorded from the originals running under DOS.
set -e
cd "$(dirname "$0")"
CC=${CC:-gcc}
CFLAGS="-O2 -Wall -Wno-unused-label -Iruntime"
crlf() {  # copy a source file with CRLF line endings, as the DOS assembler requires
    python -c "import sys; d=open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(d.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))" "$1" "$2"
}

# ---- scpasm ------------------------------------------------------------------
./build.sh                                      # verified ASM.COM image -> build/ASM.COM
python tools/scp2c.py src/ASM.ASM reference/ASM.PRN build/ASM.COM build/scpasm.c --errcount ERRCNT
$CC $CFLAGS -o build/scpasm build/scpasm.c

rm -rf build/selftest && mkdir -p build/selftest
crlf src/ASM.ASM build/selftest/ASM.ASM
crlf src/HEX2BIN.ASM build/selftest/HEX2BIN.ASM
cp tests/HELLO.ASM build/selftest/
cd build/selftest
../scpasm ASM > ASM.OUT
../scpasm HELLO > HELLO.OUT
../scpasm HEX2BIN > HEX2BIN.OUT
for f in ASM.HEX ASM.PRN ASM.OUT HEX2BIN.HEX HEX2BIN.PRN HEX2BIN.OUT; do cmp $f ../../reference/$f; done
for f in HELLO.HEX HELLO.PRN HELLO.OUT; do cmp $f ../../tests/$f; done
echo "scpasm self-test passed: outputs identical to SCP ASM under DOS"
cd ../..

# ---- hex2bin -----------------------------------------------------------------
# Bootstrap HEX2BIN.COM from the native assembler's HEX output with tools/hex2bin.py
python tools/hex2bin.py build/selftest/HEX2BIN.HEX build/HEX2BIN.COM
echo "e044f819c20821687e09d7d2789a47068a304a285a8fd23c60d436b2251e4498  build/HEX2BIN.COM" | sha256sum -c -
python tools/scp2c.py src/HEX2BIN.ASM reference/HEX2BIN.PRN build/HEX2BIN.COM build/hex2bin.c
$CC $CFLAGS -o build/hex2bin build/hex2bin.c

cd build/selftest
cp HEX2BIN.HEX H2B.HEX
../hex2bin ASM > /dev/null                      # ASM.HEX from scpasm above
../hex2bin HELLO > /dev/null
../hex2bin H2B > /dev/null
cmp ASM.COM ../ASM.COM                          # the verified 2.44 binary
cmp HELLO.COM ../../tests/HELLO.COM             # HEX2BIN under DOS
cmp H2B.COM ../HEX2BIN.COM                      # converts itself to itself
echo "hex2bin self-test passed: native toolchain rebuilds ASM.COM byte-for-byte"
