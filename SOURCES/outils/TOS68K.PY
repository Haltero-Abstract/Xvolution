#!/usr/bin/env python3
# tos68k.py DIR PROG.TTP args... : runs an Atari TOS program (68030) with a
#   minimal GEMDOS / BIOS / XBIOS emulation (files in DIR), on machine68k.
import sys, os, struct, time
import machine68k as m

DIR = os.path.abspath(sys.argv[1]); PROG = sys.argv[2]; ARGS = ' '.join(sys.argv[3:])
RAM_KIB = 64 * 1024
mc = m.Machine(m.CPUType.M68030, RAM_KIB)
mem, cpu, tr = mc.mem, mc.cpu, mc.traps
RAMTOP = RAM_KIB * 1024
done = [None]

def host(name):
    name = name.replace('\\', '/')
    if len(name) > 1 and name[1] == ':': name = name[2:]
    name = name.lstrip('/')
    p = DIR
    for part in [x for x in name.split('/') if x and x != '.']:
        cand = [f for f in os.listdir(p) if f.upper() == part.upper()] if os.path.isdir(p) else []
        p = os.path.join(p, cand[0] if cand else part)
    return p

files = {}
nexth = [6]
heap = [0x400000]  # bump allocator
dta = [0]
log = []

def a(n):  # stack arg (supervisor caller : frame 8 bytes)
    return cpu.r_reg(15) + 8 + n

def gemdos(op, pc):
    sp = a(0); fn = mem.r16(sp)
    r = 0
    if fn in (0x00, 0x4C, 0x31):
        done[0] = mem.r16s(sp + 2) if fn == 0x4C else 0; mc.abort_execute(); return
    elif fn == 0x02: sys.stdout.write(chr(mem.r16(sp + 2) & 255))
    elif fn == 0x09: sys.stdout.write(mem.r_cstr(mem.r32(sp + 2)))
    elif fn == 0x1A: dta[0] = mem.r32(sp + 2)
    elif fn == 0x2F: r = dta[0]
    elif fn == 0x20: r = 0
    elif fn == 0x30: r = 0x2000
    elif fn == 0x19: r = 2
    elif fn == 0x0E: r = 1 << 2
    elif fn == 0x47: mem.w8(mem.r32(sp + 2), 0)
    elif fn == 0x3B: r = 0
    elif fn in (0x48, 0x44):
        n = mem.r32s(sp + 2)
        if n == -1: r = RAMTOP - 0x10000 - heap[0]
        else:
            n = (n + 15) & ~15
            if heap[0] + n > RAMTOP - 0x10000: r = 0
            else: r = heap[0]; heap[0] += n
    elif fn in (0x49, 0x4A): r = 0
    elif fn in (0x3C, 0x3D):
        nm = mem.r_cstr(mem.r32(sp + 2)); p = host(nm)
        try:
            f = open(p, 'w+b') if fn == 0x3C else open(p, 'r+b' if (mem.r16(sp + 6) & 3) else 'rb')
            h = nexth[0]; nexth[0] += 1; files[h] = f; r = h
        except OSError:
            r = -33
    elif fn == 0x3E:
        h = mem.r16s(sp + 2)
        if h in files: files.pop(h).close()
    elif fn == 0x3F:
        h = mem.r16s(sp + 2); n = mem.r32(sp + 4); b = mem.r32(sp + 8)
        if h in files:
            d = files[h].read(n); mem.w_block(b, d); r = len(d)
        else: r = 0
    elif fn == 0x40:
        h = mem.r16s(sp + 2); n = mem.r32(sp + 4); b = mem.r32(sp + 8)
        d = mem.r_block(b, n)
        if h in (1, 2, -1): sys.stdout.write(d.decode('latin-1')); r = n
        elif h in files: files[h].write(d); r = n
        else: r = -37
    elif fn == 0x41:
        try: os.remove(host(mem.r_cstr(mem.r32(sp + 2))))
        except OSError: r = -33
    elif fn == 0x42:
        o = mem.r32s(sp + 2); h = mem.r16s(sp + 6); w = mem.r16(sp + 8)
        if h in files: r = files[h].seek(o, w)
        else: r = -37
    elif fn == 0x43:
        p = host(mem.r_cstr(mem.r32(sp + 2)))
        r = (0x10 if os.path.isdir(p) else 0) if os.path.exists(p) else -33
    elif fn == 0x4E:
        p = host(mem.r_cstr(mem.r32(sp + 2)))
        if os.path.isfile(p):
            d = dta[0]; st = os.stat(p)
            mem.w8(d + 21, 0); mem.w16(d + 22, 0); mem.w16(d + 24, 0x5000)
            mem.w32(d + 26, st.st_size); mem.w_cstr(d + 30, os.path.basename(p).upper()[:13])
            r = 0
        else: r = -33
    elif fn == 0x4F: r = -49
    elif fn == 0x2A: r = (46 << 9) | (12 << 5) | 20
    elif fn == 0x2C: r = 0
    elif fn == 0x119: r = 0
    elif fn == 0x57: r = 0
    else:
        log.append('gemdos %x' % fn); r = -32
    cpu.w_reg(0, r & 0xffffffff)

def bios(op, pc):
    sp = a(0); fn = mem.r16(sp); r = 0
    if fn == 3: sys.stdout.write(chr(mem.r16(sp + 4) & 255))
    elif fn == 5: r = mem.r32(mem.r16(sp + 2) * 4)
    elif fn == 11: r = 0
    else: log.append('bios %x' % fn)
    cpu.w_reg(0, r & 0xffffffff)

def xbios(op, pc):
    sp = a(0); fn = mem.r16(sp)
    log.append('xbios %x' % fn); cpu.w_reg(0, 0)

T1 = tr.alloc(gemdos); T13 = tr.alloc(bios); T14 = tr.alloc(xbios)
STUB = 0x800
for i, t in enumerate((T1, T13, T14)):
    mem.w16(STUB + 4 * i, 0xA000 | t); mem.w16(STUB + 4 * i + 2, 0x4E73)  # RTE
mem.w32(33 * 4, STUB); mem.w32(45 * 4, STUB + 4); mem.w32(46 * 4, STUB + 8)

# --- load the program
d = open(host(PROG), 'rb').read()
mag, tl, dl, bl, sl = struct.unpack('>HIIII', d[:18])
BP = 0x10000; TB = BP + 0x100
img = d[0x1C:0x1C + tl + dl]
mem.w_block(TB, img); mem.clear_block(TB + tl + dl, bl, 0)
ro = 0x1C + tl + dl + sl
first = struct.unpack('>I', d[ro:ro + 4])[0]
if first:
    p = TB + first; mem.w32(p, mem.r32(p) + TB); i = ro + 4
    while d[i]:
        p += 254 if d[i] == 1 else d[i]
        if d[i] != 1: mem.w32(p, mem.r32(p) + TB)
        i += 1
end = TB + tl + dl + bl
heap[0] = (end + 0x10000 + 0xffff) & ~0xffff
HITPA = 0x380000
mem.w32(BP + 0, BP); mem.w32(BP + 4, HITPA)
mem.w32(BP + 8, TB); mem.w32(BP + 12, tl); mem.w32(BP + 16, TB + tl); mem.w32(BP + 20, dl)
mem.w32(BP + 24, TB + tl + dl); mem.w32(BP + 28, bl); mem.w32(BP + 32, BP + 0x80)
ENV = 0x900; mem.w_cstr(ENV, 'PATH=C:\\'); mem.w8(ENV + 9, 0); mem.w8(ENV + 10, 0)
mem.w32(BP + 0x2C, ENV)
ca = ARGS.encode('latin-1')[:124]
mem.w8(BP + 0x80, len(ca)); mem.w_block(BP + 0x81, ca + b'\0')
dta[0] = BP + 0x80
SP = HITPA - 16
mem.w32(SP + 4, BP); mem.w32(SP, 0)
mem.w32(0, SP); mem.w32(4, TB)
cpu.pulse_reset()
cpu.w_sr(0x2700)
t0 = time.time()
while done[0] is None:
    res = mc.execute(50_000_000)
    if done[0] is None and 'abort' not in str(res):
        pass
    if time.time() - t0 > 900: print('\n[timeout]'); break
    if done[0] is None and 'abort' in str(res):
        print('\n[abort]', res, hex(cpu.r_pc())); break
for f in files.values(): f.close()
sys.stdout.flush()
print('\n[exit %s, %.1fs]' % (done[0], time.time() - t0), set(log))
