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

# EM4 v3o importer/exporter by losiii - skeletons of persons and animals: armature
# <-> K lines + .vmo.
#
# Spaces
#   game      v3o / vmo coordinates (vmo translations are game units / 100)
#   local     the mesh's (and armature's) own space: local = k * P * game,
#             P = (x, y, z) -> (-y, x, z), k = 1 / scale when the import
#             scale is applied, else 1 - exactly like the vertices
#   bones     EM4 bones point along their +X axis, Blender bones along +Y:
#             Blender bone axes (a, b, c) = EM4 bone axes (b, -a, c)
#
# The original .vmo is kept in the .blend (a text block) together with the
# bind pose as read, so an unchanged skeleton and unchanged animations are
# written back byte for byte, and the vertices stay in the exact bone spaces
# the game's animations (Models/Persons/adult_anim.vmo) were made for.

import base64
import hashlib
import json
import os

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import vmofile

P = Matrix(((0, -1, 0, 0), (1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
P_INV = P.transposed()
C = Matrix(((0, 1, 0, 0), (-1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
C_INV = C.transposed()

PROP = "em4_skeleton"           # JSON on the armature object
ANIM = "em4_anim"               # on actions: the .vmo animation name
SHARED = "em4_shared"           # on actions: from adult_anim.vmo (not written)
SIG = "em4_sig"                 # on actions: keyframe fingerprint at import
OWNER = "em4_owner"             # on actions: the skeleton id
BUNDLED_BIND = os.path.join(os.path.dirname(__file__), "bindpose.vmo")
BUNDLED_ADULT = os.path.join(os.path.dirname(__file__), "adult_anim.vmo")


def m4(flat):
    return Matrix([flat[0:4], flat[4:8], flat[8:12], flat[12:16]])


def flat(m):
    return tuple(m[r][c] for r in range(4) for c in range(4))


def rigid(m):
    """m without scale (rotation + translation)."""
    loc, rot, _sca = m.decompose()
    out = rot.to_matrix().to_4x4()
    out.translation = loc
    return out


def axis_flip(A, B):
    """Mirrored bones (3ds Max, e.g. the birds' wings and the horses' legs):
    a bind matrix with a reflection becomes a plain rotation in Blender,
    mirrored across a plane along the bone. Returns that reflection F as 4x4
    (A @ F = B, rotation parts), or None if A and B differ by no reflection."""
    R = A.to_3x3().inverted_safe() @ B.to_3x3()
    if R.determinant() > -0.99:
        return None
    RRt = R @ R.transposed()
    if any(abs(RRt[i][j] - (1.0 if i == j else 0.0)) > 1e-3 for i in range(3) for j in range(3)):
        return None
    return R.to_4x4()


def bind_from_info(info):
    """{bone: EM4 world matrix of the stored bind pose} or {}."""
    names = info.get("bones", [])
    loc = dict(zip(names, info.get("bind", [])))
    par = dict(zip(names, info.get("parents", [])))
    if any(n not in loc for n in names):
        return {}
    out = {}

    def world(n, depth=0):
        # parents first, wherever they are listed
        if n not in out:
            m = m4(vmofile.to_game(loc[n]))
            p = par.get(n)
            if p and p in loc and p != n and depth < 256:
                m = world(p, depth + 1) @ m
            out[n] = m
        return out[n]
    for n in names:
        world(n)
    return out


def game_to_local(W, k):
    """EM4 bone world matrix (game units) -> Blender bone matrix (local space)."""
    M = P @ W @ C
    M.translation = M.translation * k
    return M


# ---------------------------------------------------------------------------
# Finding the skeleton of a model
# ---------------------------------------------------------------------------

def find_vmo(v3o_path):
    """The model's own .vmo (same name, any case), or ''."""
    base, _ext = os.path.splitext(v3o_path)
    folder, name = os.path.split(base)
    for cand in (base + ".vmo", base + ".VMO"):
        if os.path.isfile(cand):
            return cand
    try:
        for f in os.listdir(folder or "."):
            if f.lower() == (name + ".vmo").lower():
                return os.path.join(folder, f)
    except OSError:
        pass
    return ""


def find_adult_anim(v3o_path):
    """Models/Persons/adult_anim.vmo of the game or mod the model is in,
    else the copy that comes with the add-on."""
    d = os.path.dirname(os.path.abspath(v3o_path))
    for _i in range(6):
        for cand in (os.path.join(d, "adult_anim.vmo"), os.path.join(d, "Persons", "adult_anim.vmo")):
            if os.path.isfile(cand):
                return cand
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return BUNDLED_ADULT if os.path.isfile(BUNDLED_ADULT) else ""


def compatible(names, parents, vmo):
    """True if the .vmo animates this skeleton: it has every bone of it."""
    have = set(vmo.bone_names())
    return all(n in have for n in names)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def bind_world(model, vmo):
    """{bone name: world matrix (game units)} of the model's bones."""
    names = [b.name for b in model.bones]
    parents = {b.name: (model.bones[b.parent - 1].name if 0 < b.parent <= len(model.bones) else None)
               for b in model.bones}
    bind = vmo.bind
    local = {}
    for n in names:
        mats = bind.bone(n)
        local[n] = mats[0] if mats else vmofile.IDENTITY
    out = {}

    def world(n, depth=0):
        if n in out:
            return out[n]
        p = parents.get(n)
        m = m4(vmofile.to_game(local[n]))
        if p and depth < 256:
            m = world(p, depth + 1) @ m
        out[n] = m
        return m
    for n in names:
        world(n)
    return out, parents, local


def build_armature(context, name, model, vmo, vmo_path, k, matrix_world, collection):
    """Armature object with the exact bind pose; returns it."""
    W, parents, local = bind_world(model, vmo)
    arm_data = bpy.data.armatures.new(name + "_skeleton")
    arm = bpy.data.objects.new(name + "_skeleton", arm_data)
    collection.objects.link(arm)
    arm.matrix_world = matrix_world
    arm_data.display_type = 'STICK'
    arm.show_in_front = True

    prev_active = context.view_layer.objects.active
    prev_mode = context.object.mode if context.object else 'OBJECT'
    if prev_mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    ebs = arm_data.edit_bones
    made = {}
    for i, b in enumerate(model.bones):
        eb = ebs.new(b.name)
        eb.head = (0, 0, 0)
        eb.tail = (0, 1, 0)
        eb.matrix = game_to_local(W[b.name], k)
        # length: the bone's vertices along +X, else to its first child
        length = b.box[3] if b.box[3] > 50 else 0
        if not length and 0 < b.child <= len(model.bones):
            c = W[model.bones[b.child - 1].name].translation - W[b.name].translation
            length = c.length
        eb.length = max(length, 150.0) * k
        made[b.name] = eb
    for b in model.bones:
        p = parents.get(b.name)
        if p in made:
            made[b.name].parent = made[p]
    bpy.ops.object.mode_set(mode='OBJECT')
    context.view_layer.objects.active = prev_active

    info = {
        "version": 1,
        "id": hashlib.sha1(("%s%s" % (name, os.urandom(8).hex())).encode()).hexdigest()[:16],
        "k": k,
        "bones": [b.name for b in model.bones],
        "parents": [parents.get(b.name) or "" for b in model.bones],
        "extra": [list(b.extra) for b in model.bones],
        "bind": [list(local[b.name]) for b in model.bones],
        "magic": vmo.magic.decode('latin-1'),
        "vmo_name": os.path.basename(vmo_path) if vmo_path else "",
        "vmo_text": "",
    }
    data = vmo.to_bytes()
    if vmo_path and len(data) <= 16 * 1024 * 1024:
        txt = bpy.data.texts.new(".em4_vmo_%s" % info["id"])
        txt.write(base64.b64encode(data).decode('ascii'))
        txt.use_fake_user = True
        info["vmo_text"] = txt.name
    arm[PROP] = json.dumps(info)
    return arm


def skin(obj, arm, model):
    """Vertex groups (all bones of every vertex) and the Armature modifier."""
    groups = {}
    for b in model.bones:
        groups[b.name] = obj.vertex_groups.get(b.name) or obj.vertex_groups.new(name=b.name)
    per_vertex = {}
    for b in model.bones:
        for v, w in b.weights:
            per_vertex.setdefault(v, []).append((b.name, w))
    by_group = {}
    for v, lst in per_vertex.items():
        tot = float(sum(w for _n, w in lst)) or 1.0
        for n, w in lst:
            by_group.setdefault((n, round(w / tot, 6)), []).append(v - 1)
    nv = len(obj.data.vertices)
    for (n, w), idx in by_group.items():
        idx = [i for i in idx if 0 <= i < nv]
        if idx:
            groups[n].add(idx, w, 'REPLACE')
    mod = obj.modifiers.new("Armature", 'ARMATURE')
    mod.object = arm
    obj.parent = arm
    obj.matrix_parent_inverse = arm.matrix_world.inverted()


# ---------------------------------------------------------------------------
# Actions (Blender 4.4+ layered actions and older ones)
# ---------------------------------------------------------------------------

def _new_action(name, arm):
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    slot = None
    if hasattr(act, "slots"):
        slot = act.slots.new(id_type='OBJECT', name=arm.name)
        layer = act.layers.new("Layer")
        strip = layer.strips.new(type='KEYFRAME')
        fcurves = strip.channelbag(slot, ensure=True).fcurves
    else:
        fcurves = act.fcurves
    return act, slot, fcurves


def action_fcurves(act):
    """All F-curves of an action (every slot)."""
    if hasattr(act, "layers"):
        out = []
        for layer in act.layers:
            for strip in layer.strips:
                for cb in getattr(strip, "channelbags", []):
                    out.extend(cb.fcurves)
        if out or not hasattr(act, "fcurves"):
            return out
    return list(getattr(act, "fcurves", []))


def assign_action(arm, act):
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    if act is not None and hasattr(ad, "action_slot") and hasattr(act, "slots") and len(act.slots):
        try:
            ad.action_slot = act.slots[0]
        except Exception:
            pass


def signature(act):
    h = hashlib.sha1()
    for fc in sorted(action_fcurves(act), key=lambda f: (f.data_path, f.array_index)):
        h.update(("%s[%d]" % (fc.data_path, fc.array_index)).encode())
        for kp in fc.keyframe_points:
            h.update(("%.4f:%.6f;" % (kp.co.x, kp.co.y)).encode())
    return h.hexdigest()


def _key(fcurves, path, index, group, frames, values):
    fc = fcurves.new(path, index=index, group_name=group) if _has_group_arg(fcurves) else fcurves.new(path, index=index)
    kps = fc.keyframe_points
    kps.add(len(frames))
    co = []
    for f, v in zip(frames, values):
        co += (f, v)
    kps.foreach_set("co", co)
    kps.foreach_set("interpolation", [1] * len(frames))      # LINEAR
    fc.update()


def _has_group_arg(fcurves):
    try:
        return "group_name" in (fcurves.new.__doc__ or "")
    except Exception:
        return False


def import_animations(arm, vmo, scene, prefix, shared=False, skip=("BindPose",)):
    """One action per .vmo animation (keyframes at the .vmo times)."""
    info = json.loads(arm[PROP])
    k = info["k"]
    names = [n for n in info["bones"]]
    parents = dict(zip(info["bones"], info["parents"]))
    fps = scene.render.fps / (scene.render.fps_base or 1.0)
    bones = arm.data.bones
    rest = {n: bones[n].matrix_local.copy() for n in names if n in bones}
    W0 = bind_from_info(info)
    flip = {}
    for n in rest:
        if n in W0:
            flip[n] = axis_flip(game_to_local(W0[n], k), rest[n])
    acts = []
    for ai, a in enumerate(vmo.anims):
        # the first animation is the reference pose when it has one frame
        # (BindPose / BoneReference); object .vmo files start with a real one
        if (ai == 0 and vmo.has_pose) or a.name in skip or not a.frames:
            continue
        mats = {n: a.bone(n) for n in names}
        if any(m is None for n, m in mats.items() if n in rest):
            continue                     # not this skeleton
        times = [0]
        for ms in a.ms[:-1]:
            times.append(times[-1] + ms)
        frames = [1.0 + t * fps / 1000.0 for t in times]
        tracks = {n: ([], [], []) for n in rest}
        for f in range(a.frames):
            Wf = {}
            Mf = {}

            def world(n, depth=0):
                # parents first, wherever they are listed
                if n not in Wf:
                    L = m4(vmofile.to_game(mats[n][min(f, len(mats[n]) - 1)]))
                    p = parents.get(n)
                    if p and p in rest and p != n and depth < 256:
                        L = world(p, depth + 1) @ L
                    Wf[n] = L
                return Wf[n]
            for n in names:
                if n not in rest:
                    continue
                world(n)
                Mf[n] = game_to_local(Wf[n], k)
                if flip.get(n) is not None:
                    Mf[n] = Mf[n] @ flip[n]
            for n in rest:
                p = parents.get(n)
                if p and p in rest:
                    basis = rest[n].inverted() @ rest[p] @ Mf[p].inverted() @ Mf[n]
                else:
                    basis = rest[n].inverted() @ Mf[n]
                loc, rot, sca = basis.decompose()
                lst = tracks[n]
                if lst[1] and lst[1][-1].dot(rot) < 0:
                    rot = -rot
                lst[0].append(loc)
                lst[1].append(rot)
                lst[2].append(sca)
        act, slot, fcurves = _new_action("%s|%s" % (prefix, a.name), arm)
        for n, (locs, rots, scas) in tracks.items():
            path = 'pose.bones["%s"].' % n.replace('"', '\\"')
            for i in range(3):
                _key(fcurves, path + "location", i, n, frames, [v[i] for v in locs])
            for i in range(4):
                _key(fcurves, path + "rotation_quaternion", i, n, frames, [q[i] for q in rots])
            if any(abs(s[i] - 1.0) > 1e-4 for s in scas for i in range(3)):
                for i in range(3):
                    _key(fcurves, path + "scale", i, n, frames, [s[i] for s in scas])
        act[ANIM] = a.name
        act[OWNER] = info["id"]
        act[SHARED] = bool(shared)
        act["em4_last_ms"] = int(a.ms[-1]) if a.ms else 1
        act[SIG] = signature(act)
        acts.append(act)
    for pb in arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
    return acts


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def armature_of(obj):
    for m in getattr(obj, "modifiers", []):
        if m.type == 'ARMATURE' and m.object is not None and m.show_viewport:
            return m.object
    if obj.parent is not None and obj.parent.type == 'ARMATURE':
        return obj.parent
    return None


def info_of(arm):
    try:
        return json.loads(arm.get(PROP, "") or "{}")
    except ValueError:
        return {}


def original_vmo(info):
    name = info.get("vmo_text")
    txt = bpy.data.texts.get(name) if name else None
    if txt is None:
        return None
    try:
        return vmofile.VMO.from_bytes(base64.b64decode(txt.as_string()))
    except Exception:
        return None


def _bone_order(arm, info):
    """Bones in file order: as imported, new bones after their parents."""
    bones = arm.data.bones
    order = [n for n in info.get("bones", []) if n in bones]
    if not order:
        try:
            ref = vmofile.VMO.load(BUNDLED_ADULT).bone_names()
        except Exception:
            ref = []
        order = [n for n in ref if n in bones]
    seen = set(order)

    def visit(b):
        if b.name not in seen:
            seen.add(b.name)
            order.append(b.name)
        for c in b.children:
            visit(c)
    for b in bones:
        if b.parent is None:
            visit(b)
    # parents before children
    out = []
    placed = set()

    def place(n):
        if n in placed:
            return
        p = bones[n].parent
        if p is not None:
            place(p.name)
        placed.add(n)
        out.append(n)
    for n in order:
        place(n)
    return out


class SkeletonExport:
    """Everything the exporter needs for one armature."""

    def __init__(self, arm, global_matrix, scene):
        self.arm = arm
        self.scene = scene
        self.info = info_of(arm)
        self.names = _bone_order(arm, self.info)
        bones = arm.data.bones
        self.parent = {n: (bones[n].parent.name if bones[n].parent else None) for n in self.names}
        self.T = P_INV @ global_matrix @ arm.matrix_world          # armature -> game
        self.rest = {n: bones[n].matrix_local.copy() for n in self.names}
        self.world = {n: self.game_world(self.rest[n]) for n in self.names}
        self.kept_bind = False
        orig = dict(zip(self.info.get("bones", []), self.info.get("bind", [])))
        oparent = dict(zip(self.info.get("bones", []), self.info.get("parents", [])))
        # mirrored bones: give them back the axis Blender turned round
        self.flip = {}
        ow = bind_from_info(self.info)
        for n in self.names:
            if n in ow:
                f = axis_flip(self.world[n], ow[n])
                if f is not None:
                    self.flip[n] = f
                    self.world[n] = self.world[n] @ f
        if orig and all(n in orig and (oparent.get(n) or None) == self.parent[n] for n in self.names):
            if all(self._close(ow[n], self.world[n]) for n in self.names):
                self.world = ow                  # the exact bind pose as read
                self.kept_bind = True
        self.inv = {n: self.world[n].inverted() for n in self.names}
        self.local = {}
        for n in self.names:
            p = self.parent[n]
            L = self.inv[p] @ self.world[n] if p else self.world[n]
            self.local[n] = vmofile.from_game(flat(L))
        if self.kept_bind:
            self.local = {n: tuple(orig[n]) for n in self.names}
        self.extra = dict(zip(self.info.get("bones", []), self.info.get("extra", [])))

    @staticmethod
    def _close(a, b):
        for r in range(3):
            for c in range(3):
                if abs(a[r][c] - b[r][c]) > 2e-4:
                    return False
            if abs(a[r][3] - b[r][3]) > 0.5:
                return False
        return True

    def game_world(self, M):
        """Blender bone matrix (armature space) -> EM4 world matrix (game)."""
        return rigid(self.T @ M @ C_INV)

    # -- animations ------------------------------------------------------------
    def actions(self):
        """This skeleton's actions to write: (name, action, unchanged)."""
        out = []
        sid = self.info.get("id")
        bones = set(self.names)
        for act in bpy.data.actions:
            if act.get(SHARED):
                continue
            if act.get(OWNER) and act.get(OWNER) != sid:
                continue
            fcs = action_fcurves(act)
            if not fcs:
                continue
            used = {fc.data_path.split('"')[1] for fc in fcs if fc.data_path.startswith('pose.bones["')}
            if not used & bones:
                continue
            if not act.get(OWNER):
                ad = self.arm.animation_data
                mine = ad is not None and (ad.action == act or any(
                    s.action == act for t in ad.nla_tracks for s in t.strips))
                if not mine:
                    continue
            name = act.get(ANIM) or act.name.split("|")[-1]
            out.append((name, act, act.get(SIG) == signature(act)))
        return out

    def pose_frames(self, act):
        """[(frame, {bone: EM4 local matrix (vmo units)}, {bone: world (game)})]"""
        fcs = {}
        for fc in action_fcurves(act):
            fcs[(fc.data_path, fc.array_index)] = fc
        times = sorted({round(kp.co.x, 4) for fc in fcs.values() for kp in fc.keyframe_points})
        pbs = self.arm.pose.bones
        out = []
        for t in times:
            Mpose = {}
            for n in self.names:
                path = 'pose.bones["%s"].' % n.replace('"', '\\"')

                def ev(prop, i, default):
                    fc = fcs.get((path + prop, i))
                    return fc.evaluate(t) if fc is not None else default
                loc = Vector([ev("location", i, 0.0) for i in range(3)])
                sca = Vector([ev("scale", i, 1.0) for i in range(3)])
                mode = pbs[n].rotation_mode if n in pbs else 'QUATERNION'
                if mode == 'QUATERNION':
                    rot = Quaternion([ev("rotation_quaternion", i, (1.0, 0, 0, 0)[i]) for i in range(4)]).normalized()
                    R = rot.to_matrix().to_4x4()
                elif mode == 'AXIS_ANGLE':
                    aa = [ev("rotation_axis_angle", i, (0.0, 0, 1, 0)[i]) for i in range(4)]
                    R = Matrix.Rotation(aa[0], 4, Vector(aa[1:4]) if Vector(aa[1:4]).length else Vector((0, 1, 0)))
                else:
                    from mathutils import Euler
                    R = Euler([ev("rotation_euler", i, 0.0) for i in range(3)], mode).to_matrix().to_4x4()
                basis = Matrix.Translation(loc) @ R @ Matrix.Diagonal(sca.to_4d())
                p = self.parent[n]
                if p:
                    Mpose[n] = Mpose[p] @ self.rest[p].inverted() @ self.rest[n] @ basis
                else:
                    Mpose[n] = self.rest[n] @ basis
            Wd = {n: self.game_world_scaled(Mpose[n]) for n in self.names}
            for n, f in self.flip.items():
                Wd[n] = Wd[n] @ f
            loc = {}
            for n in self.names:
                p = self.parent[n]
                L = Wd[p].inverted() @ Wd[n] if p else Wd[n]
                loc[n] = vmofile.from_game(flat(L))
            out.append((t, loc, Wd))
        return out

    def game_world_scaled(self, M):
        """Like game_world, but keeps a pose scale (bones can be scaled in
        animations)."""
        G = self.T @ M @ C_INV
        loc, rot, sca = G.decompose()
        s0 = self.T.to_3x3().median_scale or 1.0
        out = rot.to_matrix().to_4x4() @ Matrix.Diagonal((sca / s0).to_4d())
        out.translation = loc
        return out
