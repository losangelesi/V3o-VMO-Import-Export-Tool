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

# EM4 v3o importer/exporter by losiii - Emergency 4 .v3o text model: reading and
# writing, no Blender. Game files are packed (see vmofile.unpack); mods and
# exporters write the plain text.
#
#   [VNUM=1.43], [SKELETAL], [BLENDED], [MUSCLE], [NUMVERTICES=n] ...  header
#   SRF, name, 0, 0, 0, texture, 517, transparent, 0, 0, shadows, 0, backface, ...
#     (read by the game's engine, vision71.dll; fields 1-based after SRF):
#      5 texture - or, for surface types 1 / 2 / 128, the colour as a number
#        (RGB 5-5-5: red = bits 10-14, green 5-9, blue 0-4)
#      6 type + 256 x lighting: 517 = type 5 (textured), lighting 2. The
#        engine refuses type 80 / 81 (sky) and lighting 4 (lightmapping)
#      7 transparency (0 opaque, 2 texture alpha)
#      8 + 9 a second texture and its strength (VNUM 1.31 and later)
#     10 a third texture (1.43), 11 a number (1.33), 12 both sides
#     13 not read, 14-16 the surface colour R G B,
#     17 number of extra texture layers, then their names
#   D, x, y, z, nx, ny, nz, u, v, 0, 0, 0, 0      vertex; normal * 256,
#                                                  texture coordinate * 1024
#                                                  (v from the top)
#   P, n, v1 .. vn, 0, 0, 0, 0, surface, 0 ...     polygon (1-based numbers)
#   BP, x, y, z, nx, ny, nz, vertex, bone           blend point: the vertex in
#                                                  the space of one more bone
#   K, name, parent, next sibling, first child,    bone (1-based, 0 = none),
#      box min xyz, box max xyz,                   its vertices' local box,
#      16 x matrix (16384 = 1), 8 x 0,             identity in all game files
#      count, vertex, weight, ...                  weights sum to 1024
#   BOX / N / CBOX                                 bounds (kept as text)
#   M, keyframe name, ms                           vertex animation keyframe,
#   A, vertex, dx, dy, dz, nx, ny, nz              offsets from the rest pose
#
# For a skeletal model the D (and BP) coordinates are in the space of a bone
# of the .vmo bind pose: the vertex's lowest-numbered bone in the D line, its
# other bones in BP lines (checked on all 163 game persons).


IDENTITY_K = [16384, 0, 0, 0, 0, 16384, 0, 0, 0, 0, 16384, 0, 0, 0, 0, 16384]


def _num(s):
    s = s.strip()
    try:
        return int(s)
    except ValueError:
        try:
            return int(round(float(s)))
        except ValueError:
            return 0


COLOUR_TYPES = (1, 2, 128)         # SRF types that have a colour, no texture


def srf_type(fields):
    """(type, lighting) of an SRF line's fields (after 'SRF')."""
    try:
        v = int(str(fields[5]).strip())
    except (IndexError, ValueError):
        return 5, 2
    return v & 0xFF, v >> 8


def srf_colour(fields):
    """(r, g, b) 0-255 of a surface coloured by number instead of a texture
    (types 1 / 2 / 128), else None - as the engine reads it."""
    if srf_type(fields)[0] not in COLOUR_TYPES:
        return None
    try:
        v = int(str(fields[4]).strip())
    except (IndexError, ValueError):
        return None
    return (((v >> 10) & 31) << 3, ((v >> 5) & 31) << 3, (v & 31) << 3)


def decode(data):
    """Text of a (unpacked) v3o file: UTF-8 if it is valid UTF-8, else Latin-1."""
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('latin-1')


class Bone:
    def __init__(self, name, parent=0, sibling=0, child=0):
        self.name = name
        self.parent = parent            # 1-based, 0 = root
        self.sibling = sibling
        self.child = child
        self.box = [0, 0, 0, 0, 0, 0]
        self.matrix = list(IDENTITY_K)
        self.extra = [0] * 8
        self.weights = []               # [(vertex 1-based, weight /1024)]


class Model:
    def __init__(self):
        self.flags = []                 # header lines without '=' ([SKELETAL] ...)
        self.values = {}                # NUMVERTICES ... (as read)
        self.vnum = "1.43"
        self.num_lines = True           # False: older files without NUM... lines
        self.surfaces = []              # [fields after 'SRF']
        self.verts = []                 # [x, y, z, nx, ny, nz, u, v, rest...]
        self.blend = []                 # [x, y, z, nx, ny, nz, vertex, bone]
        self.polys = []                 # ([v1, v2, ...], surface 1-based, fields)
        self.bones = []                 # [Bone]
        self.bounds = []                # raw BOX / N / CBOX lines
        self.keys = []                  # [(name, ms, {vertex: (dx, dy, dz, nx, ny, nz)})]

    @property
    def skeletal(self):
        return bool(self.bones)

    def bone_index(self, name):
        for i, b in enumerate(self.bones):
            if b.name == name:
                return i
        return -1


def parse(text):
    m = Model()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('//'):
            continue
        if s.startswith('['):
            body = s.strip('[]')
            if '=' in body:
                k, v = body.split('=', 1)
                if k.strip().upper() == 'VNUM':
                    m.vnum = v.strip()
                else:
                    m.values[k.strip().upper()] = v.strip()
            else:
                m.flags.append(body.strip().upper())
            continue
        parts = [p.strip() for p in s.split(',')]
        kind = parts[0].upper()
        if kind == 'D':
            f = [_num(x) for x in parts[1:]]
            f += [0] * (12 - len(f))
            m.verts.append(f)
        elif kind == 'P':
            if len(parts) < 2:
                continue                # a cut-off line: no corners
            n = max(_num(parts[1]), 0)
            vs = [_num(x) for x in parts[2:2 + n]]
            rest = parts[2 + n:]
            # 4 fields, then the surface number (as in all game files)
            surf = _num(rest[4]) if len(rest) > 4 else 1
            m.polys.append((vs, surf, rest))
        elif kind == 'SRF':
            m.surfaces.append(parts[1:])
        elif kind == 'BP':
            f = [_num(x) for x in parts[1:9]]
            m.blend.append(f + [0] * (8 - len(f)))
        elif kind == 'K':
            if len(parts) < 2:
                continue
            ids = [_num(x) for x in parts[2:5]] + [0] * 3
            b = Bone(parts[1], ids[0], ids[1], ids[2])
            nums = [_num(x) for x in parts[5:]]
            b.box = (nums[0:6] + [0] * 6)[:6]
            b.matrix = nums[6:22] if len(nums) >= 22 else list(IDENTITY_K)
            b.extra = (nums[22:30] + [0] * 8)[:8]
            cnt = nums[30] if len(nums) > 30 else 0
            pairs = nums[31:31 + 2 * cnt]
            b.weights = [(pairs[2 * i], pairs[2 * i + 1]) for i in range(len(pairs) // 2)]
            m.bones.append(b)
        elif kind == 'M':
            ms = _num(parts[2]) if len(parts) > 2 else 0
            m.keys.append((parts[1] if len(parts) > 1 else '', ms, {}))
        elif kind == 'A' and m.keys:
            f = [_num(x) for x in parts[1:8]]
            f += [0] * (7 - len(f))
            m.keys[-1][2][f[0]] = tuple(f[1:7])
        elif kind in ('BOX', 'N', 'CBOX'):
            m.bounds.append(s)
    return m


def bounds_lines(points):
    """BOX / N / CBOX as in the game's files (checked on 400 game models):
    BOX = bounds / 100 rounded outward, CBOX = bounds / 100 (3 decimals),
    N = radius of the CBOX's farthest corner, rounded (3,692 of 3,693 static
    game models). For a skeletal model the points are the bind pose
    positions."""
    import math
    pts = list(points) or [(0, 0, 0)]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    box = [math.floor(c / 100.0) for c in lo] + [math.ceil(c / 100.0) for c in hi]
    r = math.sqrt(sum(max(abs(lo[i]), abs(hi[i])) ** 2 for i in range(3))) / 100.0
    return ["BOX, %d, %d, %d, %d, %d, %d" % tuple(box),
            "N, 0, 0, 0, %d" % math.floor(r + 0.5),
            "CBOX, %s" % ", ".join("%.3f" % (c / 100.0) for c in lo + hi)]


def _field(text):
    """A text as one field of a line: a comma or a line break in it would
    shift every field after it (a parsed field never has them)."""
    return str(text).replace(",", "_").replace("\r", " ").replace("\n", " ")


def write(model, exporter="Blender2v3o", points=None):
    """Text of the model, CRLF line ends like the game's own files. points:
    the positions BOX / N / CBOX are measured on (default: the D lines)."""
    out = []
    w = out.append
    if exporter:
        w("[Exporter=%s]" % exporter)
        w("")
    w("[VNUM=%s]" % model.vnum)
    w("")
    flags = [f for f in model.flags]
    for f in flags:
        w("[%s]" % f)
    if flags:
        w("")
    nkeys = len(model.keys)
    if model.num_lines:
        w("[NUMSURFACES=%d]" % len(model.surfaces))
        w("[NUMVERTICES=%d]" % len(model.verts))
        w("[NUMBLENDVERTS=%d]" % len(model.blend))
        w("[NUMPOLYGONS=%d]" % len(model.polys))
        w("[NUMBONES=%d]" % len(model.bones))
        w("[NUMMUSCLEANIMS=%s]" % model.values.get('NUMMUSCLEANIMS', 0))
        w("[NUMMUSCLEFRAMES=%d]" % nkeys)
        w("")
    for s in model.surfaces:
        w("SRF, " + ", ".join(_field(x) for x in s))
    for v in model.verts:
        w("D, " + ", ".join(str(int(x)) for x in v))
    for b in model.blend:
        w("BP, " + ", ".join(str(int(x)) for x in b))
    for vs, surf, rest in model.polys:
        rest = list(rest) if rest else ['0', '0', '0', '0', str(surf)] + ['0'] * 11
        rest += ['0'] * (5 - len(rest))          # a short line read: room for the surface
        rest[4] = str(surf)
        w("P, %d, %s, %s" % (len(vs), ", ".join(str(i) for i in vs), ", ".join(str(x) for x in rest)))
    for b in model.bones:
        nums = list(b.box) + list(b.matrix) + list(b.extra)
        pairs = ", ".join("%d, %d" % (v, wt) for v, wt in b.weights)
        line = "K, %s, %d, %d, %d, %s, %d" % (_field(b.name), b.parent, b.sibling, b.child,
                                          ", ".join(str(int(x)) for x in nums), len(b.weights))
        w(line + (", " + pairs if pairs else ""))
    for line in (model.bounds or bounds_lines(points if points is not None else (v[:3] for v in model.verts))):
        w(line)
    for name, ms, offs in model.keys:
        w("M, %s, %d" % (_field(name), ms))
        for vi in offs:                 # in the order given (sorted by the exporter)
            w("A, %d, %s" % (vi, ", ".join(str(int(x)) for x in offs[vi])))
    return "\r\n".join(out) + "\r\n"
