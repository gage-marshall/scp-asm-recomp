#!/bin/sh
# Test the DOS toolchain (build/ASM.COM and build/HEX2BIN.COM, produced by
# build-native.sh) by running it under DOSBox and comparing against the
# recorded reference output. Needs dosbox (or DOSBOX=dosbox-staging etc.).
set -e
cd "$(dirname "$0")"
PYTHON=${PYTHON:-$(command -v python3 || command -v python)}
DOSBOX=${DOSBOX:-dosbox}
[ -f build/ASM.COM ] && [ -f build/HEX2BIN.COM ] || { echo "run ./build-native.sh first" >&2; exit 1; }
crlf() {
    "$PYTHON" -c "import sys; d=open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(d.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))" "$1" "$2"
}

D=build/dos
rm -rf $D && mkdir -p $D/BIN
cp build/ASM.COM build/HEX2BIN.COM $D/BIN/
cp build/ASM243.COM $D/BIN/ASM243.COM
crlf src/ASM243.ASM $D/A243.ASM
crlf src/ASM.ASM $D/ASM.ASM
crlf src/HEX2BIN.ASM $D/HEX2BIN.ASM
cp tests/HELLO.ASM $D/
printf '%s\r\n' \
    'BIN\ASM ASM > ASM.OUT' \
    'BIN\ASM HELLO > HELLO.OUT' \
    'BIN\ASM HEX2BIN > HEX2BIN.OUT' \
    'COPY HEX2BIN.HEX H2B.HEX > NUL' \
    'BIN\HEX2BIN ASM > NUL' \
    'BIN\HEX2BIN HELLO > NUL' \
    'BIN\HEX2BIN H2B > NUL' \
    'HELLO > HELLO.RUN' \
    'BIN\ASM243 A243 S > NUL' \
    'ECHO DONE > DONE.TXT' \
    'EXIT' > $D/RUN.BAT

SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy timeout 300 "$DOSBOX" -exit \
    -c "mount c $D" -c "c:" -c "RUN.BAT" -c "exit" > $D/dosbox.log 2>&1 || true
[ -f $D/DONE.TXT ] || { cat $D/dosbox.log; echo "DOSBox run did not complete" >&2; exit 1; }

cd $D
for f in ASM.HEX ASM.PRN ASM.OUT HEX2BIN.HEX HEX2BIN.PRN HEX2BIN.OUT; do cmp $f ../../reference/$f; done
for f in HELLO.HEX HELLO.PRN HELLO.OUT HELLO.COM; do cmp $f ../../tests/$f; done
cmp ASM.COM BIN/ASM.COM
cmp H2B.COM BIN/HEX2BIN.COM
cmp A243.PRN ../../reference/ASM243.PRN      # Paterson's printed listing of 2.43
echo "DOS self-test passed: ASM.COM and HEX2BIN.COM rebuild themselves under DOSBox;"
echo "ASM243.COM reproduces Paterson's printed 2.43 listing"
