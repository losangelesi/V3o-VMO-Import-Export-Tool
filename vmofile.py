# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

# EM4 v3o importer/exporter by losiii - Emergency 4 .vmo (skeleton + bone animations)
# and the game's packed file wrapper. Pure Python, no Blender: reads and
# writes every .vmo of the game and the mods byte for byte (checked on
# 1,366 files).
#
# Packed files (all game .v3o, some .vmo):
#   u32 0x1337C0D3, u32 1, u32 unpacked size, u32 0, u32 0xECC83F2C, zlib data
#   (some streams have no end marker - the data is complete anyway)
#
# .vmo:
#   char[5] "VMOTC" or "VMOTA", u8 version (1), u16 animation count,
#   u32 total frame count, u32 bone count
#   per animation:
#     name, 0, 17 more bytes (always 0)
#     u16 frames, u16 bones
#     per frame: bounding box min xyz / max xyz of the posed model in
#                game units / 100 - i32 in VMOTC, i16 in VMOTA
#     per frame: u32 time in milliseconds (the last frame usually 1)
#     per frame: 24 bytes (always 0)
#     per bone: name, 0, then per frame 16 floats - the bone's matrix relative
#               to its parent, rows, translation in column 4 (game units / 100)
# The first animation is "BindPose" (1 frame): the skeleton the model's
# vertices are bound to (see the K lines of the .v3o). Bones point along +X.

import struct
import zlib

PACK_MAGIC = b'\xd3\xc0\x37\x13'
PACK_CONST = 0xECC83F2C
_BBOX = {b'VMOTC': ('<6i', 24), b'VMOTA': ('<6h', 12)}
ENCODING = 'latin-1'


def is_packed(data):
    return data[:4] == PACK_MAGIC


def unpack_info(data):
    """(bytes, complete). A few game files are cut short (e.g. phc_rotor.V3O
    holds 96% of its data): what is there is returned, complete = False."""
    if not is_packed(data):
        return data, True
    if len(data) < 20:
        return b'', False                   # not even the whole header
    size = struct.unpack_from('<I', data, 8)[0]
    try:
        out = zlib.decompressobj().decompress(data[20:])
    except zlib.error:
        out = b''
        d = zlib.decompressobj()
        for i in range(20, len(data), 4096):
            try:
                out += d.decompress(data[i:i + 4096])
            except zlib.error:
                break
    if len(out) == size:
        return out, True
    return out, False


def unpack(data):
    """Bytes of a game file, unpacked if it is packed (raises if it is cut short)."""
    out, complete = unpack_info(data)
    if not complete:
        size = struct.unpack_from('<I', data, 8)[0] if len(data) >= 12 else 0
        raise ValueError("packed file is damaged (%d of %d bytes)" % (len(out), size))
    return out


def pack(data):
    return PACK_MAGIC + struct.pack('<IIII', 1, len(data), 0, PACK_CONST) + zlib.compress(data, 9)


def read_file(path):
    with open(path, 'rb') as f:
        return unpack(f.read())


IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
_F32_MAX = 3.4028234663852886e38
_INF = float("inf")


def _f32(v):
    """A value struct packs as a float: finite values past the float range
    (a collapsed bone gives a huge inverse) would raise OverflowError."""
    v = float(v)
    if v > _F32_MAX and v != _INF:
        return _F32_MAX
    if v < -_F32_MAX and v != -_INF:
        return -_F32_MAX
    return v


class Animation:
    def __init__(self, name="", frames=0):
        self.name = name
        self.extra = bytes(17)
        self.bbox = [(0, 0, 0, 0, 0, 0)] * frames
        self.ms = [1] * frames
        self.tail = bytes(24 * frames)
        self.bones = []             # [(name, [16 floats per frame])]

    @property
    def frames(self):
        return len(self.ms)

    def bone(self, name):
        for n, mats in self.bones:
            if n == name:
                return mats
        return None


class VMO:
    def __init__(self, magic=b'VMOTC'):
        self.magic = magic
        self.version = 1
        self.anims = []

    # -- reading -------------------------------------------------------------
    @classmethod
    def from_bytes(cls, data):
        data = unpack(data)
        try:
            return cls._read(data)
        except (struct.error, IndexError) as exc:
            raise ValueError("the .vmo is cut short or damaged (%s)" % exc)
        except ValueError as exc:
            if "subsection not found" in str(exc):      # a name without its end
                raise ValueError("the .vmo is cut short or damaged (a name has no end)")
            raise

    @classmethod
    def _read(cls, data):
        magic, ver, nanims, _total, _nb = struct.unpack_from('<5sBHII', data, 0)
        if magic not in _BBOX:
            raise ValueError("not a .vmo file (%r)" % magic)
        bf, bs = _BBOX[magic]
        self = cls(magic)
        self.version = ver
        pos = 16
        for _a in range(nanims):
            e = data.index(b'\0', pos)
            a = Animation(data[pos:e].decode(ENCODING))
            a.extra = data[e + 1:e + 18]
            pos = e + 18
            ns, nb = struct.unpack_from('<HH', data, pos)
            pos += 4
            a.bbox = [struct.unpack_from(bf, data, pos + bs * i) for i in range(ns)]
            pos += bs * ns
            a.ms = list(struct.unpack_from('<%dI' % ns, data, pos))
            pos += 4 * ns
            a.tail = data[pos:pos + 24 * ns]
            pos += 24 * ns
            for _b in range(nb):
                e = data.index(b'\0', pos)
                name = data[pos:e].decode(ENCODING)
                pos = e + 1
                mats = [struct.unpack_from('<16f', data, pos + 64 * i) for i in range(ns)]
                pos += 64 * ns
                a.bones.append((name, mats))
            self.anims.append(a)
        if pos != len(data):
            raise ValueError("unexpected data at the end of the .vmo (%d of %d bytes read)" % (pos, len(data)))
        return self

    @classmethod
    def load(cls, path):
        return cls.from_bytes(read_file(path))

    # -- writing -------------------------------------------------------------
    def to_bytes(self):
        bf, bs = _BBOX[self.magic]
        nb = len(self.anims[0].bones) if self.anims else 0
        out = [struct.pack('<5sBHII', self.magic, self.version, len(self.anims),
                           sum(a.frames for a in self.anims), nb)]
        for a in self.anims:
            ns = a.frames
            out.append(a.name.encode(ENCODING, 'replace') + b'\0' + (bytes(a.extra) + bytes(17))[:17])
            out.append(struct.pack('<HH', ns, len(a.bones)))
            lo, hi = (-32768, 32767) if self.magic == b'VMOTA' else (-2 ** 31, 2 ** 31 - 1)
            # one box and one matrix per frame per bone, whatever was given
            # (a list of another length would shift everything after it)
            boxes = (list(a.bbox) + [(0, 0, 0, 0, 0, 0)] * ns)[:ns]
            for box in boxes:
                box = (list(box) + [0] * 6)[:6]
                out.append(struct.pack(bf, *[max(lo, min(hi, int(v))) for v in box]))
            out.append(struct.pack('<%dI' % ns, *[min(max(0, int(m)), 2 ** 32 - 1) for m in a.ms]))
            tail = bytes(a.tail)
            out.append((tail + bytes(24 * ns))[:24 * ns])
            for name, mats in a.bones:
                out.append(name.encode(ENCODING, 'replace') + b'\0')
                mats = list(mats)
                mats = (mats + [mats[-1] if mats else IDENTITY] * ns)[:ns]
                for m in mats:
                    out.append(struct.pack('<16f', *[_f32(v) for v in m]))
        return b''.join(out)

    def save(self, path):
        with open(path, 'wb') as f:
            f.write(self.to_bytes())

    # -- helpers -------------------------------------------------------------
    def anim(self, name):
        for a in self.anims:
            if a.name == name:
                return a
        return None

    @property
    def bind(self):
        """The BindPose animation (or the first one: BoneReference in some
        animals, a real animation in object .vmo files - its first frame is
        the bind pose then)."""
        return self.anim('BindPose') or (self.anims[0] if self.anims else None)

    @property
    def has_pose(self):
        """True if the first animation is a reference pose (one frame:
        BindPose, BoneReference) rather than a real animation."""
        return bool(self.anims) and self.anims[0].frames == 1

    def bone_names(self):
        b = self.bind
        return [n for n, _m in b.bones] if b else []


# ---------------------------------------------------------------------------
# Matrices: 16 floats, rows, translation in game units / 100
# ---------------------------------------------------------------------------

def mul(a, b):
    return tuple(sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4))


def to_game(m):
    """Bone matrix with the translation in game units (x 100)."""
    m = list(m)
    m[3] *= 100.0
    m[7] *= 100.0
    m[11] *= 100.0
    return tuple(m)


def from_game(m):
    m = list(m)
    m[3] /= 100.0
    m[7] /= 100.0
    m[11] /= 100.0
    return tuple(m)


def apply(m, v, w=1.0):
    """m (game units) applied to the point (w=1) or direction (w=0) v."""
    return (m[0] * v[0] + m[1] * v[1] + m[2] * v[2] + m[3] * w,
            m[4] * v[0] + m[5] * v[1] + m[6] * v[2] + m[7] * w,
            m[8] * v[0] + m[9] * v[1] + m[10] * v[2] + m[11] * w)


def invert(m):
    """Inverse of a rigid (rotation + translation) or general 4x4 matrix."""
    a = [list(m[r * 4:r * 4 + 4]) for r in range(4)]
    n = 4
    inv = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-12:
            raise ValueError("bone matrix cannot be inverted")
        a[c], a[p] = a[p], a[c]
        inv[c], inv[p] = inv[p], inv[c]
        f = a[c][c]
        a[c] = [x / f for x in a[c]]
        inv[c] = [x / f for x in inv[c]]
        for r in range(n):
            if r != c and a[r][c]:
                g = a[r][c]
                a[r] = [x - g * y for x, y in zip(a[r], a[c])]
                inv[r] = [x - g * y for x, y in zip(inv[r], inv[c])]
    return tuple(x for row in inv for x in row)


def world_matrices(names, parents, local):
    """{name: world matrix (game units)} from local matrices (VMO units)."""
    out = {}

    def world(n, seen=()):
        if n in out:
            return out[n]
        m = to_game(local[n])
        p = parents.get(n)
        if p and p in local and p not in seen and p != n:
            m = mul(world(p, seen + (n,)), m)       # parents listed after a child too
        out[n] = m
        return m
    for n in names:
        world(n)
    return out
