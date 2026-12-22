#!/bin/sh
# Rebuild SCP ASM 2.44 from source with NASM and verify it matches the original
# assembler's self-hosted output byte-for-byte.
set -e
cd "$(dirname "$0")"
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
sha256check() {  # verify "HASH  FILE" on stdin (macOS has shasum instead of sha256sum)
    if command -v sha256sum >/dev/null 2>&1; then sha256sum -c -; else shasum -a 256 -c -; fi
}
mkdir -p build
"$PYTHON" tools/scp2nasm.py --exact src/ASM.ASM build/asm_exact.asm tools/force_next_ret.txt
nasm -Ox -f bin -o build/ASM_FULL.COM -l build/asm_exact.lst build/asm_exact.asm
"$PYTHON" tools/hex2bin.py reference/ASM.HEX build/REFERENCE.COM
# SCP ASM does not emit trailing DS buffers; trim NASM's zero fill to match
head -c "$(wc -c < build/REFERENCE.COM)" build/ASM_FULL.COM > build/ASM.COM
"$PYTHON" tools/compare.py reference/ASM.HEX reference/ASM.PRN build/ASM.COM
echo "437b2dce4a6297d882d9dd8eef042771befa25fe5e8c21f1b98fab361b13806b  build/ASM.COM" | sha256check
