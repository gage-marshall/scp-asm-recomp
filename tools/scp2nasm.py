"""Translate Seattle Computer Products 86-DOS ASM dialect to NASM syntax.

Usage: python scp2nasm.py [--exact] SRC.ASM OUT.asm [FORCE_NEXT_RET.txt]

  --exact             reproduce SCP ASM's encoding choices byte-for-byte (raw DB
                      for reg,reg direction bit, XCHG operand order, CMP 82h alias)
  FORCE_NEXT_RET.txt  source line numbers whose 'Jcc RET' must resolve to the NEXT
                      RET because the previous one is out of short-jump range

Output keeps a 1:1 line correspondence with the input. Assemble with:
  nasm -Ox -f bin -o ASM.COM OUT.asm
"""
import re, sys

EXACT = '--exact' in sys.argv
sys.argv = [a for a in sys.argv if a != '--exact']
src, dst = sys.argv[1], sys.argv[2]
# Optional: source line numbers (1-based) whose 'Jcc RET' must use the NEXT RET
force_next = set(int(x) for x in open(sys.argv[3]).read().split()) if len(sys.argv) > 3 else set()
lines = open(src, encoding='latin-1').read().splitlines()

ALIAS = {'LODB': 'LODSB', 'LODW': 'LODSW', 'STOB': 'STOSB', 'STOW': 'STOSW',
         'MOVB': 'MOVSB', 'MOVW': 'MOVSW', 'CMPB': 'CMPSB', 'CMPW': 'CMPSW',
         'SCAB': 'SCASB', 'SCAW': 'SCASW', 'UP': 'CLD', 'DOWN': 'STD'}
SHORTJ = {'JP', 'JMPS', 'JZ', 'JE', 'JNZ', 'JNE', 'JC', 'JNC', 'JB', 'JNB', 'JA', 'JNA',
          'JAE', 'JBE', 'JNAE', 'JNBE', 'JS', 'JNS', 'JO', 'JNO', 'JPE', 'JPO', 'JL', 'JG',
          'JLE', 'JGE', 'JNL', 'JNG', 'JNLE', 'JNGE', 'JCXZ', 'LOOP', 'LOOPZ', 'LOOPNZ',
          'LOOPE', 'LOOPNE'}
# Labels in the source that collide with NASM reserved words
RESERVED = {'LOOP', 'OUT', 'IF', 'END', 'ALIGN', 'ORG', 'DEFAULT'}

def split_comment(s):
    q = None
    for i, c in enumerate(s):
        if q:
            if c == q: q = None
        elif c in "'\"": q = c
        elif c == ';': return s[:i], s[i:]
    return s, ''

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

def rename(expr):
    # rename reserved-word identifiers outside of string literals
    parts = re.split(r"('[^']*'|\"[^\"]*\")", expr)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r'\b[A-Za-z_][A-Za-z0-9_]*\b',
                          lambda m: 'L_' + m.group(0) if m.group(0).upper() in RESERVED else m.group(0),
                          parts[i])
    return ''.join(parts)

R8 = ['AL','CL','DL','BL','AH','CH','DH','BH']
R16 = ['AX','CX','DX','BX','SP','BP','SI','DI']
ALU = {'ADD':0x00,'OR':0x08,'ADC':0x10,'SBB':0x18,'AND':0x20,'SUB':0x28,'XOR':0x30,'CMP':0x38,'MOV':0x88}

def scp_exact(m, ops):
    """Raw bytes for encodings where SCP ASM's choice differs from NASM's (or None)."""
    if len(ops) != 2: return None
    a, b = ops[0].upper(), ops[1].upper()
    for regs, w in ((R8, 0), (R16, 1)):
        if a in regs and b in regs:
            d, s_ = regs.index(a), regs.index(b)
            if m in ALU:   # SCP sets the direction bit: reg field = destination
                return f'{ALU[m] | w | 2:03X}H,{0xC0 | d << 3 | s_:03X}H'
            if m == 'XCHG' and not (w and 'AX' in (a, b)):
                # SCP quirk: reg field = 1st operand for 8-bit, 2nd operand for 16-bit
                r, rm = (d, s_) if w == 0 else (s_, d)
                return f'{0x86 | w:03X}H,{0xC0 | r << 3 | rm:03X}H'
    # SCP encodes byte CMP-with-immediate via the 82h alias of the 80h group
    if m == 'CMP':
        imm = rename(ops[1])
        if a in R8 and a != 'AL' and b not in R8 + R16 and '[' not in b:
            return f'82H,{0xF8 | R8.index(a):03X}H,{imm}'
        mm = re.fullmatch(r'BYTE\s*\[(.+)\]', ops[0], re.I)
        if mm and b not in R8 + R16:
            inner = mm.group(1).strip()
            if inner.upper() == 'BX': return f'82H,3FH,{imm}'
            if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_+\-*]*', inner) and not any(r in inner.upper().split('+') for r in R16):
                return f'82H,3EH,(({rename(inner)})-$$+100H) & 0FFH,(({rename(inner)})-$$+100H) >> 8,{imm}'
            raise SystemExit(f'unhandled 82h form: {ops}')
    return None

# Parse lines
parsed = []
for ln in lines:
    code, cmt = split_comment(ln)
    label = mnem = ''
    ops = ''
    m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):?', code) if code and not code[0].isspace() else None
    rest = code
    if m:
        label = m.group(1); rest = code[m.end():]
    rest = rest.strip()
    if rest:
        p = rest.split(None, 1)
        mnem = p[0].upper(); ops = p[1] if len(p) > 1 else ''
    parsed.append([label, mnem, ops, cmt])

ret_lines = [i for i, p in enumerate(parsed) if p[1] == 'RET' and not p[2]]
out = []
for i, (label, mnem, ops, cmt) in enumerate(parsed):
    if label and label.upper() in RESERVED: label = 'L_' + label
    ops_l = split_ops(ops)
    txt = ''
    if mnem == 'EQU':
        txt = f'{label}\tEQU\t{rename(ops)}'; label = ''
    elif mnem == 'PUT':
        txt = '; PUT ' + ops
    elif mnem == 'ORG':
        txt = '\tORG\t' + ops
    elif mnem == 'ALIGN':
        txt = '\tALIGN\t2, db 0'
    elif mnem == 'DS':
        txt = f'\tTIMES\t{rename(ops)} db 0'
    elif mnem == 'DM':
        # Define message: last byte has high bit set
        last = ops_l[-1]
        if last[0] in "'\"":
            s = last[1:-1]
            items = ops_l[:-1] + ([last[0] + s[:-1] + last[0]] if len(s) > 1 else []) + [f"'{s[-1]}'+80H"]
        else:
            items = ops_l[:-1] + [f'({last})+80H']
        txt = '\tDB\t' + ','.join(rename(x) for x in items)
    elif mnem in SHORTJ:
        tgt = ops.strip()
        if tgt.upper() == 'RET':
            # SCP rule: previous RET if in short range, else the next RET
            prev = [r for r in ret_lines if r < i]
            nxt = [r for r in ret_lines if r > i]
            j = nxt[0] if (i + 1 in force_next or not prev) else prev[-1]
            tgt = f'RET_{j}'
        m2 = 'JMP' if mnem in ('JP', 'JMPS') else mnem
        # LOOP is always short; NASM 2.16.01 rejects STRICT SHORT on it
        strict = '' if m2.startswith('LOOP') else 'STRICT SHORT '
        txt = f'\t{m2}\t{strict}{rename(tgt)}'
    elif mnem:
        m2 = ALIAS.get(mnem, mnem)
        if ops_l and ops_l[0].upper() in ('B', 'W'):
            size = 'BYTE' if ops_l[0].upper() == 'B' else 'WORD'
            ops_l = [size + ' ' + ops_l[1]] + ops_l[2:]
        REGS = {'AL','AH','BL','BH','CL','CH','DL','DH','AX','BX','CX','DX','SI','DI','BP','SP','CS','DS','ES','SS'}
        if (any('[' in o for o in ops_l) and not any(o.upper() in REGS for o in ops_l)
                and not any(o.upper().startswith(('BYTE','WORD')) for o in ops_l)
                and m2 not in ('JMP','CALL','LEA','LDS','LES') and not m2.startswith('F')):
            ops_l = ['WORD ' + o if '[' in o else o for o in ops_l]
        if m2 == 'JMP' or m2 == 'CALL':
            ops_l = ['STRICT NEAR ' + ops_l[0]] if '[' not in ops_l[0] else ops_l
        if m2 in ('SHL', 'SHR', 'SAL', 'SAR', 'ROL', 'ROR', 'RCL', 'RCR') and len(ops_l) == 1:
            ops_l = ops_l + ['1']
        if m2 in ('MUL', 'DIV', 'IMUL', 'IDIV') and len(ops_l) == 2 and ops_l[0].upper() in ('AX', 'AL'):
            ops_l = ops_l[1:]
        # SCP always uses the short accumulator form (e.g. 3D iw) for AX,imm
        if (m2 in ('ADD','OR','ADC','SBB','AND','SUB','XOR','CMP') and len(ops_l) == 2
                and ops_l[0].upper() == 'AX' and ops_l[1].upper() not in REGS and '[' not in ops_l[1]):
            ops_l = ['AX', 'STRICT WORD ' + ops_l[1]]
        txt = '\t' + m2 + ('\t' + ','.join(rename(o) for o in ops_l) if ops_l else '')
        if EXACT:
            raw = scp_exact(m2, ops_l)
            if raw:
                txt = '\tDB\t' + raw + '\t; ' + m2 + ' ' + ','.join(ops_l)
    pre = ''
    if mnem == 'RET' and not ops:
        pre += f'RET_{i}: '
    if label:
        pre += label + ': '
    line = pre + txt + ('\t' + cmt if cmt else '')
    if i == 0:
        line = '\tCPU 8086\t' + line   # keep 1:1 line numbering with the source
    out.append(line)
open(dst, 'w', encoding='latin-1').write('\n'.join(out) + '\n')
