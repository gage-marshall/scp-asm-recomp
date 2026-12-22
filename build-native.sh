#!/bin/sh
# Statically recompile the SCP assembler to a native command-line program
# (scpasm / scpasm.exe) and self-test it against the reference outputs.
set -e
cd "$(dirname "$0")"
./build.sh                                      # verified ASM.COM image -> build/ASM.COM
python tools/scp2c.py src/ASM.ASM reference/ASM.PRN build/ASM.COM build/scpasm.c --errcount ERRCNT
${CC:-gcc} -O2 -Wall -Wno-unused-label -Iruntime -o build/scpasm build/scpasm.c

# Self-test: assemble its own source and the HELLO test; compare every output file
rm -rf build/selftest && mkdir -p build/selftest
python -c "import sys; d=open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(d.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))" \
    src/ASM.ASM build/selftest/ASM.ASM
cp tests/HELLO.ASM build/selftest/
cd build/selftest
../scpasm ASM > ASM.OUT
../scpasm HELLO > HELLO.OUT
cmp ASM.HEX   ../../reference/ASM.HEX
cmp ASM.PRN   ../../reference/ASM.PRN
cmp ASM.OUT   ../../reference/ASM.OUT
cmp HELLO.HEX ../../tests/HELLO.HEX
cmp HELLO.PRN ../../tests/HELLO.PRN
cmp HELLO.OUT ../../tests/HELLO.OUT
echo "native self-test passed: outputs identical to SCP ASM under DOS"
