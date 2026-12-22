"""Compare a NASM-built binary against SCP ASM's own output, statement by statement.

Usage: python compare.py SCP.HEX SCP.PRN NASM.COM

SCP.HEX / SCP.PRN are the HEX and listing files SCP ASM 2.44 wrote when assembling
ASM.ASM (see reference/). Differences are classified as equivalent encodings or OTHER.
"""
import re, sys
from collections import Counter
from hex2bin import load_hex

scp_hex, scp_prn, nasm_com = sys.argv[1:4]
scp = load_hex(scp_hex)
nb = open(nasm_com, 'rb').read()
n = len(scp)
print(f'SCP-built {n} bytes; NASM-built {len(nb)} bytes; '
      f'NASM tail beyond {n} all zero (DS buffers): {all(x == 0 for x in nb[n:])}')
print('differing bytes:', sum(1 for i in range(n) if i >= len(nb) or scp[i] != nb[i]), 'of', n)

stm = []
for ln in open(scp_prn, encoding='latin-1'):
    ln = ln.rstrip('\r\n')
    m = re.match(r'^([0-9A-F]{4}) ((?:[0-9A-F]{2} )+)\s*(\d{4}) (.*)', ln)
    if m:
        stm.append([int(m[1], 16) - 0x100, len(bytes.fromhex(m[2])), int(m[3]), m[4]]); continue
    m = re.match(r'^     ((?:[0-9A-F]{2} )+)\s*$', ln)
    if m and stm:
        stm[-1][1] += len(bytes.fromhex(m[1]))

swap = lambda m: 0xC0 | ((m & 7) << 3) | ((m >> 3) & 7)
cat, other = Counter(), []
for off, L, line, src in stm:
    p, q = scp[off:off + L], nb[off:off + L]
    if p == q: cat['identical'] += 1
    elif L == 2 and p[1] >= 0xC0 and p[0] ^ q[0] == 2 and q[1] == swap(p[1]):
        cat['reg,reg: other direction bit (equivalent)'] += 1
    elif L == 2 and p[0] in (0x86, 0x87) and p[0] == q[0] and q[1] == swap(p[1]):
        cat['XCHG operands swapped (equivalent)'] += 1
    elif p[0] == 0x82 and q[:1] == b'\x80' and p[1:] == q[1:]:
        cat['82h vs 80h byte-immediate alias (equivalent)'] += 1
    else:
        cat['OTHER'] += 1; other.append((line, src, p, q))
for k, v in cat.most_common():
    print(f'{v:5}  {k}')
for line, src, p, q in other[:40]:
    print(f'line {line:4} {src.strip()[:40]:40} SCP {p.hex(" ").upper():18} NASM {q.hex(" ").upper()}')
sys.exit(1 if other else 0)
