#!/bin/sh
# Rebuild SCP ASM 2.44 from source with NASM and verify it matches the original
# assembler's self-hosted output byte-for-byte.
set -e
cd "$(dirname "$0")"
mkdir -p build
python tools/scp2nasm.py --exact src/ASM.ASM build/asm_exact.asm tools/force_next_ret.txt
nasm -Ox -f bin -o build/ASM_FULL.COM -l build/asm_exact.lst build/asm_exact.asm
python tools/hex2bin.py reference/ASM.HEX build/REFERENCE.COM
# SCP ASM does not emit trailing DS buffers; trim NASM's zero fill to match
head -c "$(wc -c < build/REFERENCE.COM)" build/ASM_FULL.COM > build/ASM.COM
python tools/compare.py reference/ASM.HEX reference/ASM.PRN build/ASM.COM
echo "437b2dce4a6297d882d9dd8eef042771befa25fe5e8c21f1b98fab361b13806b  build/ASM.COM" | sha256sum -c -
