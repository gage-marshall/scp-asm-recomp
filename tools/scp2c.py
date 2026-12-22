"""Statically recompile an SCP-dialect 8086 .COM program to C.

Usage: python scp2c.py SRC.ASM SRC.PRN IMAGE.COM OUT.c [--errcount SYMBOL]

  SRC.ASM   program source (SCP 86-DOS assembler dialect)
  SRC.PRN   listing written by SCP ASM for that source: gives every line's
            address and encoded bytes
  IMAGE.COM the assembled binary; embedded as the initial memory image so all
            data (tables, strings) is byte-exact
  --errcount SYMBOL  word variable whose non-zero value at exit makes the
            process exit with status 1

Semantics come from the source text; branch targets and conditions are decoded
from the encoded bytes. Each instruction's operand width is checked against its
opcode, so a translation error fails here rather than producing wrong code.
The generated C includes runtime/scprt.h.
"""
import re
import sys

args = sys.argv[1:]
errsym = None
if '--errcount' in args:
    k = args.index('--errcount'); errsym = args[k + 1]; del args[k:k + 2]
src_path, prn_path, img_path, out_path = args

src = open(src_path, encoding='latin-1').read().splitlines()
image = open(img_path, 'rb').read()

# ---- listing: line number -> (address, bytes) ---------------------------------
lst = {}
last = None
for ln in open(prn_path, encoding='latin-1'):
    ln = ln.rstrip('\r\n')
    m = re.match(r'^([0-9A-F]{4}) ((?:[0-9A-F]{2} )*)\s*(\d{4}) ', ln)
    if m:
        last = int(m[3])
        lst[last] = [int(m[1], 16), bytes.fromhex(m[2])]
        continue
    m = re.match(r'^     ((?:[0-9A-F]{2} )+)\s*$', ln)
    if m and last:
        lst[last][1] += bytes.fromhex(m[1])

# ---- source parsing -------------------------------------------------------------
def split_comment(s):
    q = None
    for i, c in enumerate(s):
        if q:
            if c == q: q = None
        elif c in "'\"": q = c
        elif c == ';': return s[:i]
    return s

def split_ops(s):
    out, cur, q = [], '', None
    for c in s:
        if q:
            cur += c
            if c == q: q = None
        elif c in "'\"": q = c; cur += c
        elif c == ',': out.append(cur.strip()); cur = ''
        else: cur += c
    if cur.strip(): out.append(cur.strip())
    return out

lines = []   # (lineno, label, mnem, ops)
for n, text in enumerate(src, 1):
    code = split_comment(text)
    label = ''
    if code and not code[0].isspace():
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):?', code)
        if m: label = m[1].upper(); code = code[m.end():]
    p = code.strip().split(None, 1)
    mnem = p[0].upper() if p else ''
    ops = p[1] if len(p) > 1 else ''
    lines.append((n, label, mnem, ops))

# ---- symbols ---------------------------------------------------------------------
labels, equs = {}, {}
for n, label, mnem, ops in lines:
    if not label: continue
    if mnem == 'EQU': equs[label] = (ops, lst[n][0] if n in lst else 0)
    elif n in lst: labels[label] = lst[n][0]

def tokens(expr):
    return re.findall(r"'[^']*'|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_]*|\d[0-9A-Fa-f]*[Hh]?|\$|[-+*/()]|\S", expr)

def ev(expr, here, depth=0):
    py = []
    for t in tokens(expr):
        if t[0] in "'\"":
            body = t[1:-1]
            if len(body) != 1: raise ValueError(f'string constant in expression: {expr}')
            py.append(str(ord(body)))
        elif re.fullmatch(r'\d[0-9A-Fa-f]*[Hh]', t): py.append(str(int(t[:-1], 16)))
        elif t.isdigit(): py.append(t)
        elif t == '$': py.append(str(here))
        elif re.fullmatch(r'[A-Za-z_]\w*', t): py.append(str(sym(t.upper(), depth)))
        elif t == '/': py.append('//')
        elif t in '+-*()': py.append(t)
        else: raise ValueError(f'bad token {t!r} in {expr}')
    return eval(' '.join(py), {'__builtins__': {}}, {})

def sym(name, depth=0):
    if name in labels: return labels[name]
    if name in equs:
        if depth > 50: raise ValueError(f'recursive EQU {name}')
        e, here = equs[name]
        return ev(e, here, depth + 1)
    raise KeyError(f'undefined symbol {name}')

# ---- operands ----------------------------------------------------------------------
R8 = ['AL', 'AH', 'CL', 'CH', 'DL', 'DH', 'BL', 'BH']
R16 = ['AX', 'CX', 'DX', 'BX', 'SP', 'BP', 'SI', 'DI']
SREGS = ['ES', 'CS', 'SS', 'DS']
SEG_PREFIX = {0x26: 'ES', 0x2E: 'CS', 0x36: 'SS', 0x3E: 'DS'}

class Op:
    def __init__(self, text, here, seg=None):
        t = text.strip(); u = t.upper()
        self.text = t
        if u in R8: self.kind, self.w, self.c = 'reg', 0, u
        elif u in R16: self.kind, self.w, self.c = 'reg', 1, u
        elif u in SREGS: self.kind, self.w, self.c = 'sreg', 1, u
        elif t.startswith('['):
            assert t.endswith(']'), t
            inner = t[1:-1]
            regs = [x for x in re.findall(r'[A-Za-z_]\w*', inner) if x.upper() in R16]
            for x in regs:
                assert x.upper() in ('BX', 'SI', 'DI', 'BP'), t
                assert not re.search(r'-\s*' + x + r'\b', inner, re.I), t
            disp = ev(re.sub(r'\b(BX|SI|DI|BP)\b', '0', inner, flags=re.I), here) & 0xFFFF
            parts = [x.upper() for x in regs] + ([f'0x{disp:04X}'] if disp or not regs else [])
            self.kind, self.w, self.ea = 'mem', None, '(uint16_t)(' + ' + '.join(parts) + ')'
            # default segment: SS for BP-based addressing, else DS; a prefix overrides
            self.seg = seg or ('SS' if 'BP' in parts else 'DS')
        else:
            self.kind, self.w, self.v = 'imm', None, ev(t, here)

    def read(self, w):
        if self.kind in ('reg', 'sreg'): return self.c
        if self.kind == 'mem': return f'rw({self.seg}, {self.ea})' if w else f'rb({self.seg}, {self.ea})'
        return f'0x{self.v & (0xFFFF if w else 0xFF):X}'

    def write(self, w, val):
        if self.kind in ('reg', 'sreg'): return f'{self.c} = (uint{16 if w else 8}_t)({val});'
        if self.kind == 'mem':
            return f'ww({self.seg}, {self.ea}, {val});' if w else f'wb({self.seg}, {self.ea}, (uint8_t)({val}));'
        raise ValueError('write to immediate')

def opcode_w(b):
    """Width implied by the opcode byte, or None if it doesn't encode one."""
    o = b[0]
    if o < 0x40 and (o & 7) < 6: return o & 1
    if o in (0x80, 0x82): return 0
    if o in (0x81, 0x83): return 1
    if 0x84 <= o <= 0x8B or o in (0xC6, 0xC7, 0xD0, 0xD1, 0xD2, 0xD3, 0xF6, 0xF7, 0xFE, 0xFF): return o & 1
    if 0xA0 <= o <= 0xA3 or 0xA4 <= o <= 0xAF: return o & 1
    if 0xB0 <= o <= 0xB7: return 0
    if 0xB8 <= o <= 0xBF or 0x40 <= o <= 0x5F or 0x90 <= o <= 0x97: return 1
    return None

ALU = {'ADD': 'OP_ADD', 'OR': 'OP_OR', 'ADC': 'OP_ADC', 'SBB': 'OP_SBB', 'AND': 'OP_AND',
       'SUB': 'OP_SUB', 'XOR': 'OP_XOR', 'CMP': 'OP_CMP', 'TEST': 'OP_TEST'}
SHIFTS = {'ROL': 'SH_ROL', 'ROR': 'SH_ROR', 'RCL': 'SH_RCL', 'RCR': 'SH_RCR',
          'SHL': 'SH_SHL', 'SAL': 'SH_SAL', 'SHR': 'SH_SHR', 'SAR': 'SH_SAR'}
JCC = {0x70: 'OF', 0x71: '!OF', 0x72: 'CF', 0x73: '!CF', 0x74: 'ZF', 0x75: '!ZF',
       0x76: '(CF || ZF)', 0x77: '!(CF || ZF)', 0x78: 'SF', 0x79: '!SF', 0x7A: 'PF', 0x7B: '!PF',
       0x7C: '(SF != OF)', 0x7D: '(SF == OF)', 0x7E: '(ZF || SF != OF)', 0x7F: '(!ZF && SF == OF)'}
STRING = {'LODB': ('LODS', 0), 'LODSB': ('LODS', 0), 'LODW': ('LODS', 1), 'LODSW': ('LODS', 1),
          'STOB': ('STOS', 0), 'STOSB': ('STOS', 0), 'STOW': ('STOS', 1), 'STOSW': ('STOS', 1),
          'MOVB': ('MOVS', 0), 'MOVSB': ('MOVS', 0), 'MOVW': ('MOVS', 1), 'MOVSW': ('MOVS', 1),
          'CMPB': ('CMPS', 0), 'CMPSB': ('CMPS', 0), 'CMPW': ('CMPS', 1), 'CMPSW': ('CMPS', 1),
          'SCAB': ('SCAS', 0), 'SCASB': ('SCAS', 0), 'SCAW': ('SCAS', 1), 'SCASW': ('SCAS', 1)}
DATA = {'DB', 'DW', 'DM', 'DS', 'EQU', 'ORG', 'PUT', 'ALIGN', 'END', ''}

def string_op(kind, w, seg=None):
    """Source is seg:SI (default DS, overridable); destination is always ES:DI."""
    n = 2 if w else 1
    rd, wr = ('rw', 'ww') if w else ('rb', 'wb')
    acc = 'AX' if w else 'AL'
    s = seg or 'DS'
    return {
        'LODS': f'{acc} = {rd}({s}, SI); SI += STEP({n});',
        'STOS': f'{wr}(ES, DI, {acc}); DI += STEP({n});',
        'MOVS': f'{wr}(ES, DI, {rd}({s}, SI)); SI += STEP({n}); DI += STEP({n});',
        'CMPS': f'alu(OP_CMP, {w}, {rd}({s}, SI), {rd}(ES, DI)); SI += STEP({n}); DI += STEP({n});',
        'SCAS': f'alu(OP_CMP, {w}, {acc}, {rd}(ES, DI)); DI += STEP({n});',
    }[kind]

# ---- code generation ------------------------------------------------------------------
body, addrs, code_ranges = [], [], []
errors = []
rep_prefix = None   # pending REP prefix byte
seg_prefix = None   # pending segment override ('ES', ...)
prefix_addr = None  # address of the first pending prefix (the instruction's entry point)

def emit(addr, stmt, line_no, text):
    body.append(f'L_{addr:04X}: /* {line_no:4} {text.strip()[:60]} */\n    {stmt}')

for n, label, mnem, ops in lines:
    if mnem in DATA or not mnem.isalpha(): continue
    if n not in lst:
        errors.append(f'line {n}: no listing entry for {mnem}'); continue
    addr, b = lst[n]
    if not b:
        errors.append(f'line {n}: instruction with no bytes'); continue
    code_ranges.append((addr, len(b)))
    nxt = (addr + len(b)) & 0xFFFF
    text = src[n - 1].split(';')[0]
    try:
        # prefixes written on their own line apply to the next instruction
        if mnem in ('REP', 'REPE', 'REPZ', 'REPNE', 'REPNZ'):
            rep_prefix = b[0]; prefix_addr = prefix_addr if prefix_addr is not None else addr; continue
        if mnem == 'SEG':
            assert len(b) == 1 and b[0] in SEG_PREFIX, b.hex()
            seg_prefix = SEG_PREFIX[b[0]]; prefix_addr = prefix_addr if prefix_addr is not None else addr; continue
        entry = prefix_addr if prefix_addr is not None else addr
        seg, rp = seg_prefix, rep_prefix
        seg_prefix = rep_prefix = prefix_addr = None
        if rp is not None and mnem not in STRING:
            raise ValueError('REP prefix not followed by a string instruction')
        # operand size: explicit B/W flag (written as a first operand), else the
        # register operand's size, else word (SCP ASM's default)
        raw = split_ops(ops)
        w = None
        if raw and raw[0].upper() in ('B', 'W'):
            w = 0 if raw[0].upper() == 'B' else 1
            raw = raw[1:]
        is_branch = b[0] in JCC or b[0] in (0xEB, 0xE2, 0xE3, 0xE9, 0xE8, 0xC3)
        o = [] if is_branch else [Op(x, addr, seg) for x in raw]
        regs = [x for x in (o[:1] if mnem in SHIFTS else o) if x.kind == 'reg']
        if w is None and regs: w = regs[0].w
        if w is None: w = 1
        ow = opcode_w(b)

        if mnem in STRING:
            kind, sw = STRING[mnem]
            assert ow == sw, f'string width {sw} vs opcode {b.hex()}'
            op = string_op(kind, sw, seg)
            if rp is not None:
                if kind in ('CMPS', 'SCAS'):
                    stop = 'if (!ZF) break;' if rp == 0xF3 else 'if (ZF) break;'
                    stmt = f'while (CX) {{ {op} CX--; {stop} }}'
                else:
                    stmt = f'while (CX) {{ {op} CX--; }}'
            else:
                stmt = op
            emit(entry, stmt, n, text)
            continue

        if ow is not None and mnem not in ('PUSH', 'POP', 'INT', 'RET') and not (0x40 <= b[0] <= 0x5F):
            assert ow == w, f'width {w} but opcode {b.hex()} says {ow}'

        o0 = o[0] if o else None
        stmt = None
        if b[0] in JCC:
            t = (addr + 2 + (b[1] - 256 if b[1] > 127 else b[1])) & 0xFFFF
            stmt = f'if ({JCC[b[0]]}) goto L_{t:04X};'
        elif b[0] == 0xEB:
            t = (addr + 2 + (b[1] - 256 if b[1] > 127 else b[1])) & 0xFFFF
            stmt = f'goto L_{t:04X};'
        elif b[0] == 0xE2:
            t = (addr + 2 + (b[1] - 256 if b[1] > 127 else b[1])) & 0xFFFF
            stmt = f'if (--CX) goto L_{t:04X};'
        elif b[0] == 0xE3:
            t = (addr + 2 + (b[1] - 256 if b[1] > 127 else b[1])) & 0xFFFF
            stmt = f'if (!CX) goto L_{t:04X};'
        elif b[0] == 0xE9:
            t = (addr + 3 + int.from_bytes(b[1:3], 'little')) & 0xFFFF
            stmt = f'goto L_{t:04X};'
        elif b[0] == 0xE8:
            t = (addr + 3 + int.from_bytes(b[1:3], 'little')) & 0xFFFF
            stmt = f'push(0x{nxt:04X}); goto L_{t:04X};'
        elif b == b'\xc3':
            stmt = 'target = pop(); goto dispatch;'
        elif b[0] == 0xFF and (b[1] >> 3) & 7 == 4:          # JMP r/m16
            stmt = f'target = {o0.read(1)}; goto dispatch;'
        elif mnem == 'MOV':
            stmt = o0.write(w, o[1].read(w))
        elif mnem in ALU:
            v = f'alu({ALU[mnem]}, {w}, {o0.read(w)}, {o[1].read(w)})'
            stmt = v + ';' if mnem in ('CMP', 'TEST') else o0.write(w, v)
        elif mnem in ('INC', 'DEC', 'NEG'):
            stmt = o0.write(w, f'{mnem.lower()}({w}, {o0.read(w)})')
        elif mnem == 'NOT':
            stmt = o0.write(w, f'~{o0.read(w)}')
        elif mnem in SHIFTS:
            cnt = 'CL' if len(o) > 1 and o[1].text.upper() == 'CL' else (o[1].read(0) if len(o) > 1 else '1')
            stmt = o0.write(w, f'shift({SHIFTS[mnem]}, {w}, {o0.read(w)}, {cnt})')
        elif mnem == 'XCHG':
            stmt = f'{{ uint16_t t = {o0.read(w)}; {o0.write(w, o[1].read(w))} {o[1].write(w, "t")} }}'
        elif mnem == 'PUSH':
            stmt = f'push({o0.read(1)});'
        elif mnem == 'POP':
            stmt = f'{{ uint16_t t = pop(); {o0.write(1, "t")} }}'
        elif mnem in ('MUL', 'DIV'):
            s = o[-1]
            sw = s.w if s.kind == 'reg' else w
            stmt = f'mul({sw}, {s.read(sw)});' if mnem == 'MUL' else f'div_({sw}, {s.read(sw)}, 0x{addr:04X});'
        elif mnem == 'INT':
            v = o0.v
            if v == 0x21: stmt = f'dos_int21(0x{addr:04X});'
            elif v == 0x20:
                stmt = (f'exit_errors = rw(PSP_SEG, 0x{sym(errsym):04X}); ' if errsym else '') + 'dos_exit();'
            else: raise ValueError(f'INT {v}')
        elif mnem == 'CBW': stmt = 'AH = (AL & 0x80) ? 0xFF : 0;'
        elif mnem == 'LAHF': stmt = 'lahf();'
        elif mnem == 'SAHF': stmt = 'sahf();'
        elif mnem == 'STC': stmt = 'CF = 1;'
        elif mnem == 'CLC': stmt = 'CF = 0;'
        elif mnem == 'CMC': stmt = 'CF = !CF;'
        elif mnem in ('UP', 'CLD'): stmt = 'DF = 0;'
        elif mnem in ('DOWN', 'STD'): stmt = 'DF = 1;'
        elif mnem == 'XLAT': stmt = f'AL = rb({seg or "DS"}, (uint16_t)(BX + AL));'
        elif mnem == 'AAM': stmt = 'aam();'
        elif mnem == 'NOP': stmt = ';'
        else:
            raise ValueError(f'unsupported instruction {mnem}')
        emit(entry, stmt, n, text)
        addrs.append(addr)
    except Exception as e:
        errors.append(f'line {n}: {src[n-1].strip()}  ->  {e}')

if errors:
    print('\n'.join(errors), file=sys.stderr)
    sys.exit(f'{len(errors)} translation error(s)')

# PSP:0000 holds INT 20h (terminate): a jump or return there exits
exit_stmt = (f'exit_errors = rw(PSP_SEG, 0x{sym(errsym):04X}); ' if errsym else '') + 'dos_exit();'
body.insert(0, f'L_0000: /* PSP:0000  INT 20h */\n    {exit_stmt}')
# PSP:0005 is the CP/M-style DOS entry: function number in CL
body.insert(1, 'L_0005: /* PSP:0005  CALL 5 entry */\n'
               '    { uint8_t ah = AH; AH = CL; dos_int21(5); AH = ah; } target = pop(); goto dispatch;')

# every direct goto must hit an emitted label
defined = set(int(m, 16) for m in re.findall(r'^L_([0-9A-F]{4}):', '\n'.join(body), re.M))
for t in set(int(m, 16) for m in re.findall(r'goto L_([0-9A-F]{4})', '\n'.join(body))):
    if t not in defined:
        bad = [l for l in body if f'goto L_{t:04X}' in l]
        sys.exit(f'jump target {t:04X} is not an instruction start:\n' + '\n'.join(bad[:5]))

with open(out_path, 'w', newline='\n') as f:
    f.write(f'/* Generated by scp2c.py from {src_path.replace(chr(92), "/").split("/")[-1]} - do not edit. */\n')
    f.write('#include "scprt.h"\n\n')
    f.write(f'static const uint8_t image[{len(image)}] = {{\n')
    for i in range(0, len(image), 16):
        f.write('    ' + ', '.join(f'0x{x:02X}' for x in image[i:i + 16]) + ',\n')
    f.write('};\n\n')
    f.write('static const uint16_t code_ranges[][2] = {\n')
    for a, l in sorted(code_ranges):
        f.write(f'    {{0x{a:04X}, {l}}},\n')
    f.write('};\n\n')
    f.write('static void run(void) {\n    uint16_t target;\n')
    f.write(f'    goto L_{0x100:04X};\n')
    f.write('\n'.join(body))
    f.write('\ndispatch:\n    switch (target) {\n')
    for a in sorted(defined):
        f.write(f'    case 0x{a:04X}: goto L_{a:04X};\n')
    f.write('    default: fatal("indirect jump to unknown address", target);\n    }\n}\n\n')
    f.write('int main(int argc, char **argv) {\n'
            '    dos_init(argc, argv, image, sizeof image);\n'
            '    for (size_t i = 0; i < sizeof code_ranges / sizeof code_ranges[0]; i++)\n'
            '        mark_code(code_ranges[i][0], code_ranges[i][1]);\n'
            '    run();\n    return 0;\n}\n')
print(f'{len(addrs)} instructions -> {out_path}')
