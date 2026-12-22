#!/usr/bin/env python3
"""Estimate whether an 8086 binary was assembled by the SCP 8086 Assembler.

Usage: fingerprint.py FILE [-v] [--base ADDR] [--offset N] [--size N]
                           [--entry ADDR]... [--no-guess]

Reads a .COM file (loaded at 100h), an MZ .EXE (code traced from its entry
point) or a raw image (--base, default 0). Code is found by following jumps
and calls from the entry point, then by guessing at routines that start right
after a RET or JMP. Python 3 only, no dependencies.

The verdict rests on encodings where SCP ASM differs from other assemblers:

  r/m8,imm8         ADD ADC SUB SBB CMP: SCP uses the 82h alias of the 80h
                    group when the value is in -128..127 (80h only for
                    80h..FFh and forward references); no other assembler
                    of the period is known to emit 82h
  r/m16,imm8        OR AND XOR: SCP always uses 81h iw; later assemblers
                    shorten these to 83h ib
  reg,reg           SCP (and MASM) set the direction bit: OR AL,AL = 0A C0;
                    NASM and most later assemblers emit 08 C0
  AX,imm            SCP always uses the accumulator form, never 83 /r ib
  EB xx 90          MASM's forward short jump padded with NOP; SCP has none
  JMP               SCP never shortens a JMP by itself, so a near JMP (E9) to
                    a target in short range behind it can occur; MASM emits
                    EB there (weak: it follows the source, not the assembler)
"""
import argparse
import sys
from collections import Counter

PREFIX = {0x26, 0x2E, 0x36, 0x3E, 0xF0, 0xF2, 0xF3}
MODRM = (set(range(0x84, 0x90)) | {0xC4, 0xC5, 0xC6, 0xC7, 0xFE, 0xFF}
         | set(range(0x80, 0x84)) | set(range(0xD0, 0xD4)) | set(range(0xD8, 0xE0))
         | {0xF6, 0xF7}
         | {b + d for b in range(0, 0x40, 8) for d in range(4)})
IMM8 = ({b + 4 for b in range(0, 0x40, 8)} | {0xA8, 0xCD, 0xD4, 0xD5, 0xEB}
        | set(range(0xB0, 0xB8)) | set(range(0xE4, 0xE8))
        | set(range(0x70, 0x80)) | set(range(0xE0, 0xE4)))
IMM16 = ({b + 5 for b in range(0, 0x40, 8)} | {0xA9, 0xC2, 0xCA, 0xE8, 0xE9}
         | set(range(0xB8, 0xC0)) | set(range(0xA0, 0xA4)))
# Not 8086 instructions (186+ opcodes, or undefined): a trace that meets one is data
NOT_8086 = {0x0F, 0xC0, 0xC1, 0xC8, 0xC9, 0xD6, 0xF1} | set(range(0x60, 0x70))
REL8 = set(range(0x70, 0x80)) | set(range(0xE0, 0xE4)) | {0xEB}
JCC = set(range(0x70, 0x80)) | set(range(0xE0, 0xE4))
ALU = ['ADD', 'OR', 'ADC', 'SBB', 'AND', 'SUB', 'XOR', 'CMP']


class Insn:
    __slots__ = ('addr', 'size', 'op', 'modrm', 'imm', 'target', 'stop', 'nprefix')


def decode(mem, base, addr):
    """Decode one instruction at address addr. Returns Insn or None if invalid."""
    end = base + len(mem)
    p = addr
    def byte():
        nonlocal p
        if p >= end:
            raise IndexError
        v = mem[p - base]
        p += 1
        return v
    try:
        op = byte()
        npre = 0
        while op in PREFIX:
            npre += 1
            if npre > 3:
                return None
            op = byte()
        if op in NOT_8086:
            return None
        i = Insn()
        i.addr, i.op, i.modrm, i.imm, i.target, i.stop, i.nprefix = addr, op, None, None, None, False, npre
        if op in MODRM:
            m = byte()
            i.modrm = m
            mod, rm = m >> 6, m & 7
            if mod == 1:
                byte()
            elif mod == 2 or (mod == 0 and rm == 6):
                byte(); byte()
            reg = (m >> 3) & 7
            if op in (0x80, 0x82, 0x83, 0xC6) or (op == 0xF6 and reg < 2):
                i.imm = byte()
            elif op in (0x81, 0xC7) or (op == 0xF7 and reg < 2):
                i.imm = byte() | byte() << 8
            if op in (0xC6, 0xC7) and reg != 0:
                return None
            if op == 0x8F and reg != 0:
                return None
            if op in (0x8C, 0x8E) and reg > 3:
                return None
            if op in (0xC4, 0xC5, 0x8D) and mod == 3:
                return None
            if op == 0xFE and reg > 1:
                return None
            if op == 0xFF and (reg == 7 or (reg in (3, 5) and mod == 3)):
                return None
            if op == 0xFF and reg in (4, 5):
                i.stop = True
        elif op in IMM8:
            i.imm = byte()
        elif op in IMM16:
            i.imm = byte() | byte() << 8
        elif op in (0x9A, 0xEA):
            byte(); byte(); byte(); byte()
        if op in REL8:
            i.target = (p + ((i.imm ^ 0x80) - 0x80)) & 0xFFFF
        elif op in (0xE8, 0xE9):
            i.target = (p + i.imm) & 0xFFFF
        if op in (0xC3, 0xCB, 0xC2, 0xCA, 0xCF, 0xE9, 0xEB, 0xEA, 0xF4):
            i.stop = True
        if op == 0xCD and i.imm in (0x20, 0x27):
            i.stop = True
        i.size = p - addr
        return i
    except IndexError:
        return None


def trace(mem, base, seeds, known, trial=False):
    """Follow control flow from seeds. Returns {addr: Insn}, or None if a trial
    trace runs into something that cannot be code."""
    end = base + len(mem)
    found = {}
    covered = set()
    work = list(seeds)
    while work:
        a = work.pop()
        while True:
            if a in known or a in found:
                break
            if not base <= a < end:
                if trial:
                    return None
                break
            i = decode(mem, base, a)
            span = set(range(a, a + i.size)) if i else set()
            if i is None or span & covered or (trial and span & known['__bytes__']):
                if trial:
                    return None
                break
            if trial and i.op == 0 and i.modrm == 0:        # 00 00: zero fill
                return None
            found[a] = i
            covered |= span
            if i.target is not None:
                if trial and not base <= i.target < end:
                    return None
                work.append(i.target)
            if i.stop:
                break
            a += i.size
    return found


def find_code(mem, base, entries, guess=True):
    known = {'__bytes__': set()}
    def merge(found):
        for a, i in found.items():
            known[a] = i
            known['__bytes__'].update(range(a, a + i.size))
    merge(trace(mem, base, entries, known))
    n_entry = len(known) - 1
    while guess:
        added = False
        for a in sorted(i.addr + i.size for k, i in list(known.items()) if k != '__bytes__' and i.stop):
            if a in known['__bytes__'] or not base <= a < base + len(mem) - 1:
                continue
            head = mem[a - base:a - base + 4]
            if all(0x20 <= b < 0x7F or b in (9, 10, 13) for b in head):   # looks like text
                continue
            found = trace(mem, base, [a], known, trial=True)
            if found and len(found) >= 3:
                merge(found)
                added = True
        if not added:
            break
    del known['__bytes__']
    return known, n_entry


def dm_strings(mem, code_bytes, base):
    """SCP's DM directive: text whose last character has the high bit set."""
    n = 0
    run = 0
    for off, b in enumerate(mem):
        if base + off in code_bytes:
            run = 0
        elif 0x20 <= b < 0x7F:
            run += 1
        else:
            if run >= 3 and 0xA0 <= b < 0xFF:
                n += 1
            run = 0
    return n


def analyse(mem, base, insns):
    c = Counter()
    ex = {}
    def hit(key, i):
        c[key] += 1
        ex.setdefault(key, []).append(i.addr)
    for a in sorted(insns):
        i = insns[a]
        op, m = i.op, i.modrm
        mod = m >> 6 if m is not None else None
        reg = (m >> 3) & 7 if m is not None else None
        rm = m & 7 if m is not None else None
        arith = reg in (0, 2, 3, 5, 7)              # ADD ADC SBB SUB CMP
        if op == 0x82:
            hit('arith82' if arith else 'logic82', i)
        elif op == 0x80 and arith:
            hit('arith80_small' if i.imm < 0x80 else 'arith80_high', i)
        if op == 0x83 and not arith:
            hit('logic83', i)
        if op == 0x81 and not arith and not (mod == 3 and rm == 0) and (i.imm < 0x80 or i.imm >= 0xFF80):
            hit('logic81_small', i)
        if op == 0x83 and mod == 3 and rm == 0:
            hit('ax_imm8', i)                       # e.g. 83 F8 05  CMP AX,5
        if op == 0x81 and arith and not (mod == 3 and rm == 0) and (i.imm < 0x80 or i.imm >= 0xFF80):
            hit('arith81_small', i)                 # SCP: forward references only
        if op == 0x81 and mod == 3 and rm == 0:
            hit('ax_81', i)
        if m is not None and mod == 3 and (op < 0x40 and op & 7 < 4 or 0x88 <= op <= 0x8B):
            hit('dir_set' if op & 2 else 'dir_clear', i)
        if 0x88 <= op <= 0x8B and mod == 0 and rm == 6 and reg == 0:
            hit('acc_long', i)                      # MOV AX/AL <-> [addr] without A0-A3
        if op == 0xE9:
            d = i.target - (a + 2)
            d = (d ^ 0x8000) - 0x8000 if abs(d) > 0x7FFF else d
            if -128 <= d < 0:
                hit('jmp_near_back', i)
            elif 0 <= d <= 127:
                hit('jmp_near_fwd', i)
            else:
                c['jmp_near_far'] += 1
        if op == 0xEB:
            fwd = i.target > a
            hit('jmp_short_fwd' if fwd else 'jmp_short_back', i)
            nxt = a + 2 - base
            if fwd and nxt < len(mem) and mem[nxt] == 0x90 and (a + 2) not in insns:
                hit('jmp_short_nop', i)
        if op == 0x90:
            hit('nop', i)
        if op in JCC:
            c['jcc'] += 1
            t = insns.get(i.target)
            if t is not None and t.op in (0xC3, 0xCB):
                hit('jcc_ret', i)
    return c, ex


def verdict(c, n):
    """Returns (verdict, [reasons])."""
    for_, weak, against = [], [], []
    if c['arith82']:
        for_.append(f"{c['arith82']} byte ADD/ADC/SUB/SBB/CMP with an immediate encoded with 82h")
    if c['logic81_small']:
        weak.append(f"{c['logic81_small']} word OR/AND/XOR with a byte-sized immediate kept as 81h iw")
    if c['jmp_near_back']:
        weak.append(f"{c['jmp_near_back']} near JMP (E9) to a short-range backward target")
    if c['arith80_small'] and not c['arith82']:
        against.append(f"{c['arith80_small']} byte ADD/ADC/SUB/SBB/CMP with a small immediate encoded with 80h")
    if c['logic82']:
        against.append(f"{c['logic82']} OR/AND/XOR encoded with 82h")
    if c['logic83']:
        against.append(f"{c['logic83']} word OR/AND/XOR shortened to 83h ib")
    if c['dir_clear'] > max(2, c['dir_set'] // 8):
        against.append(f"{c['dir_clear']} of {c['dir_clear'] + c['dir_set']} reg,reg instructions have the direction bit clear")
    if c['ax_imm8']:
        against.append(f"{c['ax_imm8']} AX,imm8 in the sign-extended 83h form")
    if c['ax_81']:
        against.append(f"{c['ax_81']} AX,imm16 in the 81h form instead of the accumulator form")
    if c['acc_long']:
        against.append(f"{c['acc_long']} accumulator loads/stores not using A0h-A3h")
    if c['jmp_short_nop']:
        against.append(f"{c['jmp_short_nop']} forward short JMP padded with NOP (MASM)")

    if n < 30:
        return 'unclear', ['too little code found'] + for_ + weak + against
    if for_ and not against:
        return 'SCP ASM', for_ + weak
    if against and not for_:
        thin = len(against) == 1 and c['arith80_small'] in (1, 2)
        return ('probably not SCP ASM' if thin else 'not SCP ASM'), against + ['but: ' + x for x in weak]
    if for_ and against:
        return 'unclear: mixed evidence', for_ + weak + ['against: ' + x for x in against]
    if weak:
        return 'unclear: consistent with SCP ASM, but nothing decisive', weak
    return 'unclear', ['no byte arithmetic with an immediate to judge by']


def load(path, args):
    data = open(path, 'rb').read()
    kind = 'raw'
    base = 0
    entries = [0]
    if data[:2] in (b'MZ', b'ZM') and args.base is None and not args.offset:
        hdr = int.from_bytes(data[8:10], 'little') * 16
        ip = int.from_bytes(data[0x14:0x16], 'little')
        cs = int.from_bytes(data[0x16:0x18], 'little')
        cs = (cs ^ 0x8000) - 0x8000 if cs >= 0xFFF0 else cs
        pages = int.from_bytes(data[4:6], 'little')
        last = int.from_bytes(data[2:4], 'little')
        size = pages * 512 - ((512 - last) % 512 if last else 0)
        start = hdr + cs * 16
        data = data[start:min(size, len(data))][:0x10000]     # the entry point's code segment
        kind, base, entries = 'MZ EXE', 0, [ip]
    elif path.upper().endswith('.COM') and args.base is None:
        kind, base, entries = 'COM', 0x100, [0x100]
    if args.base is not None:
        base = args.base
        entries = [base]
    if args.offset or args.size is not None:
        data = data[args.offset:args.offset + args.size if args.size is not None else None]
    if args.entry:
        entries = args.entry
    return data, kind, base, entries


def main():
    num = lambda s: int(s, 0)
    ap = argparse.ArgumentParser(description='Estimate whether an 8086 binary was assembled by SCP ASM.')
    ap.add_argument('file')
    ap.add_argument('-v', '--verbose', action='store_true', help='show addresses of the instructions counted')
    ap.add_argument('--base', type=num, help='load address of a raw image (default 0; .COM files use 0x100)')
    ap.add_argument('--offset', type=num, default=0, help='skip this many bytes of the file')
    ap.add_argument('--size', type=num, help='use only this many bytes')
    ap.add_argument('--entry', type=num, action='append', help='entry point address (repeatable; default: start of image)')
    ap.add_argument('--no-guess', action='store_true', help='only follow code reachable from the entry points')
    args = ap.parse_args()

    mem, kind, base, entries = load(args.file, args)
    if not mem:
        sys.exit('no data')
    insns, n_entry = find_code(mem, base, entries, guess=not args.no_guess)
    code_bytes = {b for i in insns.values() for b in range(i.addr, i.addr + i.size)}
    c, ex = analyse(mem, base, insns)
    c['dm'] = dm_strings(mem, code_bytes, base)
    v, reasons = verdict(c, len(insns))

    print(f"{args.file}: {kind}, {len(mem)} bytes at {base:04X}h")
    print(f"code: {len(insns)} instructions, {len(code_bytes)} bytes ({100 * len(code_bytes) // len(mem)}% of image); "
          f"{n_entry} reached from entry, {len(insns) - n_entry} guessed")
    rows = [
        ('arith r/m8,imm8', f"{c['arith82']} as 82h, {c['arith80_small']} as 80h (+{c['arith80_high']} with imm 80h..FFh)", ['arith82', 'arith80_small']),
        ('logic r/m,imm', f"{c['logic82']} as 82h, {c['logic83']} as 83h ib, {c['logic81_small']} as 81h iw with a byte-sized value", ['logic82', 'logic83', 'logic81_small']),
        ('JMP, short range back', f"{c['jmp_near_back']} near (E9), {c['jmp_short_back']} short (EB)", ['jmp_near_back']),
        ('JMP, short range fwd', f"{c['jmp_near_fwd']} near (E9), {c['jmp_short_fwd']} short (EB), {c['jmp_short_nop']} short+NOP", ['jmp_short_nop']),
        ('reg,reg direction bit', f"{c['dir_set']} set, {c['dir_clear']} clear", ['dir_clear']),
        ('AX,imm', f"{c['ax_imm8']} as 83h ib, {c['ax_81']} as 81h iw", ['ax_imm8', 'ax_81']),
        ('arith r/m16,imm8', f"{c['arith81_small']} as 81h iw (SCP: forward references only)", ['arith81_small']),
        ('AX/AL <-> [addr], long form', f"{c['acc_long']}", ['acc_long']),
        ('NOP', f"{c['nop']}", ['nop']),
        ('Jcc to a RET', f"{c['jcc_ret']} of {c['jcc']} conditional jumps", []),
        ('DM-style strings', f"{c['dm']}", []),
    ]
    for name, val, keys in rows:
        print(f"  {name:<30}{val}")
        if args.verbose:
            for k in keys:
                if ex.get(k):
                    addrs = ' '.join(f'{a:04X}' for a in ex[k][:12])
                    print(f"  {'':<30}  {k}: {addrs}{' ...' if len(ex[k]) > 12 else ''}")
    print(f"verdict: {v}")
    for r in reasons:
        print(f"  - {r}")


if __name__ == '__main__':
    main()
