"""Read-only dump of the chapter structures inside an M4B."""
import struct, sys
f = open(sys.argv[1], "rb"); f.seek(0, 2); size = f.tell()
def boxes(a, b):
    while a + 8 <= b:
        f.seek(a); n, t = struct.unpack(">I4s", f.read(8)); h = 8
        if n == 1: n = struct.unpack(">Q", f.read(8))[0]; h = 16
        if n == 0: n = b - a
        if n < h: return
        yield t.decode("latin1"), a + h, a + n
        a += n
def body(a, b): f.seek(a); return f.read(b - a)
def find(a, b, path):
    for t, s, e in boxes(a, b):
        if t == path[0]:
            if len(path) == 1: yield s, e
            else: yield from find(s, e, path[1:])
def one(a, b, *path): return next(find(a, b, path), None)
def u32(d, o): return struct.unpack(">I", d[o:o+4])[0]
def head(d):
    return (u32(d, 20), struct.unpack(">Q", d[24:32])[0]) if d[0] else (u32(d, 12), u32(d, 16))
moov = one(0, size, "moov")
print("FILE_BYTES", size, "TOP", [t for t, _, _ in boxes(0, size)])
ts, dur = head(body(*one(*moov, "mvhd"))); print("MOVIE timescale", ts, "seconds", round(dur / ts, 3))
for s, e in find(*moov, ["trak"]):
    tk = body(*one(s, e, "tkhd")); tid = u32(tk, 20 if tk[0] else 12)
    ts, dur = head(body(*one(s, e, "mdia", "mdhd")))
    kind = body(*one(s, e, "mdia", "hdlr"))[8:12].decode("latin1")
    ref = one(s, e, "tref", "chap")
    print("TRACK", tid, kind, "flags", tk[3], "timescale", ts, "seconds", round(dur / ts, 3),
          "chap->" + str(u32(body(*ref), 0)) if ref else "")
    if kind != "text": continue
    st = (s, e); tbl = lambda name: one(*st, "mdia", "minf", "stbl", name)
    d = body(*tbl("stts")); deltas = []
    for i in range(u32(d, 4)):
        deltas += [u32(d, 12 + 8 * i)] * u32(d, 8 + 8 * i)
    d = body(*tbl("stsz")); one_size = u32(d, 4)
    sizes = [one_size or u32(d, 12 + 4 * i) for i in range(u32(d, 8))]
    box, w = (tbl("stco"), 4) if tbl("stco") else (tbl("co64"), 8)
    d = body(*box)
    offs = [int.from_bytes(d[8 + w * i:8 + w * i + w], "big") for i in range(u32(d, 4))]
    d = body(*tbl("stsc")); runs = [(u32(d, 8 + 12 * i), u32(d, 12 + 12 * i)) for i in range(u32(d, 4))]
    n = 0; t = 0
    for c, off in enumerate(offs, 1):
        per = [p for first, p in runs if first <= c][-1]
        for _ in range(per):
            if n >= len(sizes): break
            f.seek(off); raw = f.read(sizes[n]); off += sizes[n]
            title = raw[2:2 + int.from_bytes(raw[:2], "big")].decode("utf-8", "replace")
            delta = deltas[n] if n < len(deltas) else -1
            print(f"  SAMPLE {n+1} start={t/ts:.3f} len={delta/ts:.3f} bytes={sizes[n]} in_file={off <= size} {title[:30]}")
            t += max(delta, 0); n += 1
    print("  samples", len(sizes), "durations", len(deltas))
c = one(*moov, "udta", "chpl")
if not c: print("CHPL none")
else:
    d = body(*c); o = 9 if d[0] else 5; print("CHPL count", d[o - 1])
    for i in range(d[o - 1]):
        start = struct.unpack(">Q", d[o:o+8])[0] / 1e7; L = d[o+8]
        print(f"  CHPL {i+1} start={start:.3f} {d[o+9:o+9+L].decode('utf-8','replace')[:30]}"); o += 9 + L
