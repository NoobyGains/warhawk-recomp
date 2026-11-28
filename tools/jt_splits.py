"""Find function starts that sit right after a `bctr` and look like an inline
switch table (first word is a small signed offset, |v| < 64 KB), i.e. places
where the function finder cut a function at its own jump table.
Usage: python -B jt_splits.py <elf> <functions_full.json> [--out merged.json]
With --out, writes a copy of the functions list in which each such start is
merged into the preceding function (end extended), and prints what it merged."""
import json, struct, sys

elf, fj = sys.argv[1], sys.argv[2]
out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else None
data = open(elf, 'rb').read()
phoff, = struct.unpack_from('>Q', data, 0x20)
phentsize, phnum = struct.unpack_from('>HH', data, 0x36)
segs = []
for i in range(phnum):
    t, f, off, va, _, fs, _, _ = struct.unpack_from('>IIQQQQQQ', data, phoff + i * phentsize)
    if t == 1 and fs:
        segs.append((va, fs, off))

def u32(a):
    for va, fs, off in segs:
        if va <= a < va + fs - 3:
            return struct.unpack_from('>I', data, off + a - va)[0]
    return None

d = json.load(open(fj))
items = d['functions'] if isinstance(d, dict) and 'functions' in d else d
def gi(x):
    return int(x, 16) if isinstance(x, str) else int(x)
rng = sorted((gi(it['start']), gi(it['end'])) for it in items)
hits = []
for k, (s, e) in enumerate(rng):
    if k == 0:
        continue
    ps, pe = rng[k - 1]
    if pe != s:                 # only starts directly after the previous function
        continue
    if u32(s - 4) != 0x4E800420:
        continue
    v = u32(s)
    if v is None:
        continue
    sv = v - (1 << 32) if v & 0x80000000 else v
    if abs(sv) < 0x10000 and sv % 4 == 0:
        hits.append((s, ps, e, sv))
print(f'{len(rng)} functions; {len(hits)} starts right after a bctr that begin with a table offset')
for s, ps, e, sv in hits[:40]:
    print(f'  start 0x{s:08x} (prev 0x{ps:08x}) end 0x{e:08x} first word {sv:+#x}')
if out:
    drop = {s for s, _, _, _ in hits}
    merged = []
    for s, e in rng:
        if s in drop and merged:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    res = [{'start': f'0x{s:08X}', 'end': f'0x{e:08X}'} for s, e in merged]
    if isinstance(d, dict) and 'functions' in d:
        d2 = dict(d); d2['functions'] = res
    else:
        d2 = res
    json.dump(d2, open(out, 'w'), indent=1)
    print(f'wrote {out}: {len(res)} functions ({len(rng) - len(res)} merged)')
