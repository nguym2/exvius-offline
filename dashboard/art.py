"""Reads pictures straight out of the game's packed files (CRI "CPK"), for friends.py. Nothing is unpacked to disk."""
import glob, os, struct

HERE = os.path.dirname(os.path.abspath(__file__))
SD = os.path.join(HERE, '../game/native/common_lang/sd')


def table(b):
    """The rows of an "@UTF" table, the format CPK files keep their lists in."""
    if b[:4] != b'@UTF':  # lightly scrambled in some files
        key, out = 0x655f, bytearray(b)
        for i in range(len(out)):
            out[i] ^= key & 255
            key = key * 0x4115 & 0xffffffff
        b = bytes(out)
    rows, strings, data, _, ncols, width, nrows = struct.unpack('>IIIIHHI', b[8:32])
    text = lambda o: b[strings + 8 + o:b.index(b'\0', strings + 8 + o)].decode('utf-8', 'replace')
    kinds = 'BbHhIiQqf.I'

    def value(kind, at):
        if kind == 11:
            o, n = struct.unpack_from('>II', b, at)
            return b[data + 8 + o:data + 8 + o + n], at + 8
        fmt = '>' + kinds[kind]
        v = struct.unpack_from(fmt, b, at)[0]
        return text(v) if kind == 10 else v, at + struct.calcsize(fmt)
    at, cols = 32, []
    for _ in range(ncols):
        flags, name, fixed = b[at], text(struct.unpack_from('>I', b, at + 1)[0]), None
        at += 5
        if flags & 0xf0 == 0x30:
            fixed, at = value(flags & 15, at)
        cols.append((name, flags, fixed))
    out = []
    for r in range(nrows):
        at, row = rows + 8 + r * width, {}
        for name, flags, fixed in cols:
            row[name] = fixed
            if flags & 0xf0 == 0x50:
                row[name], at = value(flags & 15, at)
        out.append(row)
    return out


def contents(path):
    """(name with folder, offset, size) of every file in a CPK."""
    with open(path, 'rb') as f:
        def chunk(o):
            f.seek(o)
            size = struct.unpack('<Q', f.read(16)[8:])[0]
            return table(f.read(size))
        head = chunk(0)[0]
        base = min(head['TocOffset'], head['ContentOffset'] or 1 << 62)
        return [((r['DirName'] + '/' if r['DirName'] else '') + r['FileName'], r['FileOffset'] + base, r['FileSize']) for r in chunk(head['TocOffset'])]


def unpack(b):
    """Undoes CRI's "CRILAYLA" compression: 256 plain bytes, then the rest written backwards."""
    if b[:8] != b'CRILAYLA':
        return b
    size, plain = struct.unpack_from('<II', b, 8)
    out, src, pool, have = bytearray(), 16 + plain - 1, 0, 0

    def get(n):
        nonlocal src, pool, have
        while have < n:
            pool = (pool << 8 | b[src]) & 0xffffffff
            src -= 1
            have += 8
        have -= n
        return pool >> have & (1 << n) - 1
    while len(out) < size:
        if not get(1):
            out.append(get(8))
            continue
        back, length = get(13) + 3, 3
        for n in (2, 3, 5):
            more = get(n)
            length += more
            if more != (1 << n) - 1:
                break
        else:
            while True:
                more = get(8)
                length += more
                if more != 255:
                    break
        for _ in range(length):
            out.append(out[-back])
    return b[16 + plain:16 + plain + 256] + bytes(out[:size][::-1])


def index():
    """Where each picture is: {name: (file, offset, size)}."""
    found = {}
    packs = [p for d in ('unit', 'item', 'visioncard', 'beast', 'resources') for p in sorted(glob.glob(os.path.join(SD, d, '*.cpk'))) if 'LBM' not in p.upper()]
    for path in packs + [os.path.join(HERE, '../mac/assets/cpk/common.cpk'), os.path.join(HERE, '../mac/assets/cpk/en/sd/resources/resources_pretutorial.cpk')]:
        found.update((name, (path, offset, size)) for name, offset, size in contents(path) if name.endswith(('.png', '.plist')))
    return found


def read(where):
    path, offset, size = where
    with open(path, 'rb') as f:
        f.seek(offset)
        return unpack(f.read(size))
