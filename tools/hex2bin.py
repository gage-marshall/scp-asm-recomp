"""Convert an Intel HEX file (as written by SCP ASM) to a .COM image loaded at 100h.

Usage: python hex2bin.py IN.HEX OUT.COM
"""
import sys

def load_hex(path, base=0x100):
    mem = {}
    for ln in open(path):
        ln = ln.strip()
        if not ln.startswith(':'):
            continue
        b = bytes.fromhex(ln[1:])
        n, addr, typ = b[0], b[1] << 8 | b[2], b[3]
        if sum(b) & 0xFF:
            raise ValueError(f'bad checksum: {ln}')
        if typ == 0:
            for i, x in enumerate(b[4:4 + n]):
                mem[addr + i] = x
    return bytes(mem.get(a, 0) for a in range(base, max(mem) + 1))

if __name__ == '__main__':
    data = load_hex(sys.argv[1])
    open(sys.argv[2], 'wb').write(data)
    print(f'{len(data)} bytes, checksums OK')
