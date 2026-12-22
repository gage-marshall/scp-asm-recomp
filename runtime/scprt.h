/* scprt.h - runtime for statically recompiled 86-DOS .COM programs.
 *
 * Provides the 8086 register file and flags, a flat 64 KB memory image
 * (CS=DS=ES=SS, as for a .COM program), ALU helpers with exact flag
 * semantics, and a shim for the DOS 1.x calls the SCP assembler uses:
 *   INT 20h            terminate
 *   INT 21h AH=02h     console output      AH=05h printer output (-> stdout)
 *           AH=09h     print '$' string    AH=0Fh/10h/16h FCB open/close/create
 *           AH=14h     sequential read     AH=1Ah set DMA
 *           AH=28h     random block write
 * FCB file names map to files in the current directory (drive letters are ignored).
 */
#ifndef SCPRT_H
#define SCPRT_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <dirent.h>
#include <unistd.h>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif

/* ---- machine state ------------------------------------------------------ */

static union { uint16_t w[8]; uint8_t b[16]; } r;   /* little-endian host assumed */
#define AX r.w[0]
#define CX r.w[1]
#define DX r.w[2]
#define BX r.w[3]
#define SP r.w[4]
#define BP r.w[5]
#define SI r.w[6]
#define DI r.w[7]
#define AL r.b[0]
#define AH r.b[1]
#define CL r.b[2]
#define CH r.b[3]
#define DL r.b[4]
#define DH r.b[5]
#define BL r.b[6]
#define BH r.b[7]

static int CF, ZF, SF, OF, PF, AF, DF;
static uint8_t M[0x10000];
static uint8_t codemap[0x10000];   /* 1 = byte belongs to a recompiled instruction */

static void fatal(const char *msg, unsigned v) {
    fflush(stdout);
    fprintf(stderr, "\nscprt: %s (0x%04X)\n", msg, v);
    exit(3);
}

static inline uint8_t rb(uint16_t a) { return M[a]; }
static inline uint16_t rw(uint16_t a) { return M[a] | (M[(uint16_t)(a + 1)] << 8); }
static inline void wb(uint16_t a, uint8_t v) {
    if (codemap[a]) fatal("write into code (self-modifying code is not supported)", a);
    M[a] = v;
}
static inline void ww(uint16_t a, uint16_t v) { wb(a, (uint8_t)v); wb((uint16_t)(a + 1), v >> 8); }
static inline void push(uint16_t v) { SP -= 2; ww(SP, v); }
static inline uint16_t pop(void) { uint16_t v = rw(SP); SP += 2; return v; }

/* ---- ALU ---------------------------------------------------------------- */

enum { OP_ADD, OP_OR, OP_ADC, OP_SBB, OP_AND, OP_SUB, OP_XOR, OP_CMP, OP_TEST };

static inline int parity(uint8_t v) { v ^= v >> 4; v ^= v >> 2; v ^= v >> 1; return !(v & 1); }
static inline void szp(int w, uint32_t res) {
    uint32_t sign = w ? 0x8000 : 0x80;
    ZF = (res & (w ? 0xFFFF : 0xFF)) == 0; SF = (res & sign) != 0; PF = parity((uint8_t)res);
}

static uint16_t alu(int op, int w, uint32_t a, uint32_t b) {
    uint32_t mask = w ? 0xFFFF : 0xFF, sign = w ? 0x8000 : 0x80, res = 0, c;
    switch (op) {
    case OP_ADD: case OP_ADC:
        c = (op == OP_ADC) ? (uint32_t)CF : 0;
        res = a + b + c;
        CF = res > mask; OF = ((a ^ res) & (b ^ res) & sign) != 0; AF = ((a ^ b ^ res) & 0x10) != 0;
        break;
    case OP_SUB: case OP_SBB: case OP_CMP:
        c = (op == OP_SBB) ? (uint32_t)CF : 0;
        res = a - b - c;
        CF = a < b + c; OF = ((a ^ b) & (a ^ res) & sign) != 0; AF = ((a ^ b ^ res) & 0x10) != 0;
        break;
    case OP_AND: case OP_TEST: res = a & b; CF = OF = AF = 0; break;
    case OP_OR:  res = a | b; CF = OF = AF = 0; break;
    case OP_XOR: res = a ^ b; CF = OF = AF = 0; break;
    }
    res &= mask; szp(w, res);
    return (uint16_t)res;
}
static uint16_t inc(int w, uint16_t a) { int c = CF; uint16_t v = alu(OP_ADD, w, a, 1); CF = c; return v; }
static uint16_t dec(int w, uint16_t a) { int c = CF; uint16_t v = alu(OP_SUB, w, a, 1); CF = c; return v; }
static uint16_t neg(int w, uint16_t a) { return alu(OP_SUB, w, 0, a); }

enum { SH_ROL, SH_ROR, SH_RCL, SH_RCR, SH_SHL, SH_SHR, SH_SAL, SH_SAR };
static uint16_t shift(int op, int w, uint16_t a, unsigned count) {
    uint32_t mask = w ? 0xFFFF : 0xFF, top = w ? 0x8000 : 0x80, v = a & mask;
    count &= 0x1F;
    if (!count) return (uint16_t)v;
    for (unsigned i = 0; i < count; i++) {
        uint32_t msb = (v & top) != 0, lsb = v & 1;
        switch (op) {
        case SH_ROL: v = ((v << 1) | msb) & mask; CF = (int)msb; break;
        case SH_ROR: v = (v >> 1) | (lsb ? top : 0); CF = (int)lsb; break;
        case SH_RCL: v = ((v << 1) | (uint32_t)CF) & mask; CF = (int)msb; break;
        case SH_RCR: v = (v >> 1) | (CF ? top : 0); CF = (int)lsb; break;
        case SH_SHL: case SH_SAL: v = (v << 1) & mask; CF = (int)msb; break;
        case SH_SHR: v >>= 1; CF = (int)lsb; break;
        case SH_SAR: v = (v >> 1) | (v & top); CF = (int)lsb; break;
        }
    }
    /* OF as defined for single-bit shifts/rotates */
    switch (op) {
    case SH_ROL: case SH_RCL: case SH_SHL: case SH_SAL: OF = (((v & top) != 0) ^ CF); break;
    case SH_ROR: case SH_RCR: OF = ((v ^ (v << 1)) & top) != 0; break;
    case SH_SHR: OF = (a & top) != 0; break;
    case SH_SAR: OF = 0; break;
    }
    if (op >= SH_SHL) szp(w, v);
    return (uint16_t)v;
}

static void mul(int w, uint16_t s) {
    if (w) { uint32_t p = (uint32_t)AX * s; AX = (uint16_t)p; DX = p >> 16; CF = OF = DX != 0; }
    else   { AX = (uint16_t)(AL * (uint8_t)s); CF = OF = AH != 0; }
}
static void div_(int w, uint16_t s, uint16_t at) {
    if (w) {
        uint32_t n = ((uint32_t)DX << 16) | AX;
        if (!s || n / s > 0xFFFF) fatal("divide overflow", at);
        AX = (uint16_t)(n / s); DX = (uint16_t)(n % s);
    } else {
        uint8_t d = (uint8_t)s;
        if (!d || AX / d > 0xFF) fatal("divide overflow", at);
        uint16_t n = AX; AL = (uint8_t)(n / d); AH = (uint8_t)(n % d);
    }
}
static void aam(void) { uint8_t a = AL; AH = a / 10; AL = a % 10; szp(0, AL); }
static void lahf(void) { AH = (uint8_t)(SF << 7 | ZF << 6 | AF << 4 | PF << 2 | 2 | CF); }
static void sahf(void) { SF = AH >> 7 & 1; ZF = AH >> 6 & 1; AF = AH >> 4 & 1; PF = AH >> 2 & 1; CF = AH & 1; }
#define STEP(n) ((uint16_t)(DF ? -(n) : (n)))

/* ---- DOS shim ------------------------------------------------------------ */

static uint16_t dta = 0x80;
static int exit_errors = 0;            /* set by the generated program before exit */
static struct { uint16_t fcb; FILE *f; } files[8];

static void fcb_name(uint16_t fcb, char *out) {
    char *p = out;
    for (int i = 1; i <= 8 && M[fcb + i] != ' '; i++) *p++ = (char)M[fcb + i];
    if (M[fcb + 9] != ' ') {
        *p++ = '.';
        for (int i = 9; i <= 11 && M[fcb + i] != ' '; i++) *p++ = (char)M[fcb + i];
    }
    *p = 0;
}

/* Find an existing file case-insensitively (matters on case-sensitive hosts). */
static FILE *open_ci(const char *name, const char *mode) {
    FILE *f = fopen(name, mode);
    if (f) return f;
    DIR *d = opendir(".");
    struct dirent *e;
    if (!d) return NULL;
    while ((e = readdir(d))) {
#ifdef _WIN32
        if (!_stricmp(e->d_name, name)) { f = fopen(e->d_name, mode); break; }
#else
        if (!strcasecmp(e->d_name, name)) { f = fopen(e->d_name, mode); break; }
#endif
    }
    closedir(d);
    return f;
}

static FILE **slot(uint16_t fcb, int create) {
    for (int i = 0; i < 8; i++) if (files[i].f && files[i].fcb == fcb) return &files[i].f;
    if (!create) return NULL;
    for (int i = 0; i < 8; i++) if (!files[i].f) { files[i].fcb = fcb; return &files[i].f; }
    fatal("too many open files", fcb);
    return NULL;
}

static void fcb_opened(uint16_t fcb, FILE *f) {
    long size;
    fseek(f, 0, SEEK_END); size = ftell(f); fseek(f, 0, SEEK_SET);
    M[fcb + 12] = M[fcb + 13] = 0;                 /* current block */
    M[fcb + 14] = 128; M[fcb + 15] = 0;            /* record size */
    for (int i = 0; i < 4; i++) M[fcb + 16 + i] = (uint8_t)(size >> (8 * i));
}

static void dos_exit(void) {
    for (int i = 0; i < 8; i++) if (files[i].f) fclose(files[i].f);
    fflush(stdout);
    exit(exit_errors ? 1 : 0);
}

static void dos_int21(uint16_t at) {
    char name[16];
    uint16_t fcb = DX;
    FILE **fp;
    switch (AH) {
    case 0x02: putchar(DL); break;
    case 0x05: putchar(DL); break;
    case 0x09: for (uint16_t p = DX; M[p] != '$'; p++) putchar(M[p]); break;
    case 0x0F:                                         /* open */
        fcb_name(fcb, name);
        if ((fp = slot(fcb, 0))) { fclose(*fp); *fp = NULL; }
        { FILE *f = open_ci(name, "rb");
          if (!f) { AL = 0xFF; break; }
          *slot(fcb, 1) = f; fcb_opened(fcb, f); AL = 0; }
        break;
    case 0x16:                                         /* create / truncate */
        fcb_name(fcb, name);
        if ((fp = slot(fcb, 0))) { fclose(*fp); *fp = NULL; }
        { FILE *f = fopen(name, "w+b");
          if (!f) { AL = 0xFF; break; }
          *slot(fcb, 1) = f; fcb_opened(fcb, f); AL = 0; }
        break;
    case 0x10:                                         /* close */
        if ((fp = slot(fcb, 0))) { fclose(*fp); *fp = NULL; }
        AL = 0;
        break;
    case 0x1A: dta = DX; break;
    case 0x14: {                                       /* sequential read */
        uint16_t recsz = rw(fcb + 14);
        uint32_t rec = rw(fcb + 12) * 128u + M[fcb + 32];
        if (!(fp = slot(fcb, 0))) { AL = 1; break; }
        fseek(*fp, (long)rec * recsz, SEEK_SET);
        size_t n = 0;
        for (uint16_t i = 0; i < recsz; i++) {
            int c = fgetc(*fp);
            if (c == EOF) break;
            wb((uint16_t)(dta + i), (uint8_t)c); n++;
        }
        if (n == 0) { AL = 1; break; }
        for (uint16_t i = (uint16_t)n; i < recsz; i++) wb((uint16_t)(dta + i), 0);
        rec++;
        ww(fcb + 12, (uint16_t)(rec / 128)); M[fcb + 32] = rec % 128;
        AL = n < recsz ? 3 : 0;
        break;
    }
    case 0x28: {                                       /* random block write */
        uint16_t recsz = rw(fcb + 14);
        uint32_t rr = M[fcb + 33] | M[fcb + 34] << 8 | (uint32_t)M[fcb + 35] << 16;
        if (recsz < 64) rr |= (uint32_t)M[fcb + 36] << 24;
        if (!(fp = slot(fcb, 0))) { AL = 1; break; }
        fseek(*fp, (long)(rr * recsz), SEEK_SET);
        if (CX == 0) {
            fflush(*fp);
            if (ftruncate(fileno(*fp), (long)(rr * recsz))) fatal("truncate failed", at);
        } else {
            for (uint32_t i = 0; i < (uint32_t)CX * recsz; i++) fputc(M[(uint16_t)(dta + i)], *fp);
        }
        rr += CX;
        for (int i = 0; i < (recsz < 64 ? 4 : 3); i++) M[fcb + 33 + i] = (uint8_t)(rr >> (8 * i));
        ww(fcb + 12, (uint16_t)(rr / 128)); M[fcb + 32] = rr % 128;
        AL = 0;
        break;
    }
    default: fatal("unsupported INT 21h function (AH)", AH);
    }
}

/* Parse one command-line argument into an FCB, like DOS function 29h. */
static void parse_fcb(uint16_t fcb, const char *s) {
    memset(&M[fcb], 0, 12);
    memset(&M[fcb + 1], ' ', 11);
    if (!s) return;
    if (s[0] && s[1] == ':') { M[fcb] = (uint8_t)(toupper((unsigned char)s[0]) - 'A' + 1); s += 2; }
    for (int i = 0; i < 8 && *s && *s != '.'; i++) M[fcb + 1 + i] = (uint8_t)toupper((unsigned char)*s++);
    while (*s && *s != '.') s++;
    if (*s == '.') s++;
    for (int i = 0; i < 3 && *s; i++) M[fcb + 9 + i] = (uint8_t)toupper((unsigned char)*s++);
}

/* Build the PSP and register state for a .COM program loaded at 100h. */
static void dos_init(int argc, char **argv, const uint8_t *image, size_t len) {
    uint16_t t = 0x81;
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    { uint16_t one = 1; if (*(uint8_t *)&one != 1) fatal("big-endian hosts are not supported", 0); }
    memcpy(&M[0x100], image, len);
    M[0] = 0xCD; M[1] = 0x20;                          /* INT 20h at PSP:0 */
    M[6] = 0xFF; M[7] = 0xFF;                          /* top of memory (same value DOSBox uses) */
    parse_fcb(0x5C, argc > 1 ? argv[1] : NULL);
    parse_fcb(0x6C, argc > 2 ? argv[2] : NULL);
    for (int i = 1; i < argc; i++) {                   /* command tail */
        M[t++] = ' ';
        for (const char *p = argv[i]; *p && t < 0xFF; p++) M[t++] = (uint8_t)toupper((unsigned char)*p);
    }
    M[t] = 0x0D; M[0x80] = (uint8_t)(t - 0x81);
    SP = 0xFFFE; M[0xFFFE] = M[0xFFFF] = 0;            /* RET from main -> PSP:0 -> exit */
    AX = BX = CX = DX = SI = DI = BP = 0;
}

#endif
