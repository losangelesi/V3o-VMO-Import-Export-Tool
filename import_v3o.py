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

# EM4 v3o importer/exporter by losiii - v3o import.
#
# Game files are packed - they are unpacked on the fly. Persons and animals
# (K / BP lines) get an armature with the exact bind pose of their .vmo,
# vertex groups with every bone of a vertex (up to 4), and - optionally - one
# action per .vmo animation.

import json
import ntpath
import os
import re

import bpy
from bpy_extras.image_utils import load_image
from mathutils import Matrix, Vector

from . import skeleton
from . import v3o_anim
from . import v3ofile
from . import vmofile

SRF_PROP = "em4_srf"
NORMAL_ATTR = "em4_normal"
POSITION_ATTR = "em4_co"
VID_ATTR = "em4_vid"
BP_PROP = "em4_bp"
K_PROP = "em4_k"
DID_ATTR = "em4_did"
BOUNDS_PROP = "em4_bounds"
HEADER_PROP = "em4_header"
ALINES_PROP = "em4_alines"


def _image_file_name(img):
    path = img.filepath or img.name
    return ntpath.basename(bpy.path.abspath(path)).lower()


_SUFFIX = re.compile(r"\.\d{3,}$")      # Blender's ".001" for a second material of a name


def data_directory(model_path):
    """The game's Data\\basedata folder for a model file, or None. It is the
    engine's data directory (em4.exe calls VisFile_cl::SetDataDirectory with
    "base:basedata\\"): the game finds a texture there when it is not next to
    the model - 1,407 of the 5,143 textured SRF lines of the game's models
    (448 of them semi-transparent) name a texture that is only there. Looked
    for above the model's folder, so <game>\\Data\\Models\\... and
    <game>\\Mods\\<mod>\\Models\\... both reach <game>\\Data\\basedata."""
    d = os.path.dirname(os.path.abspath(model_path))
    while True:
        for cand in (os.path.join(d, "basedata"), os.path.join(d, "Data", "basedata")):
            if os.path.isdir(cand):
                return cand
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _texture_image(texture, filepath, relpath):
    """The texture's image as the game finds it: next to the model (or the
    path as written), else in the game's basedata folder. Not found: a
    placeholder that keeps the texture name for the export."""
    folder = os.path.dirname(filepath)
    image = load_image(imagepath=texture, dirname=folder, recursive=False,
                       place_holder=False, relpath=relpath)
    if image is None:
        base = data_directory(filepath)
        if base is not None:
            image = load_image(imagepath=texture, dirname=base, recursive=False,
                               place_holder=False, relpath=relpath)
    if image is None:
        image = load_image(imagepath=texture, dirname=folder, recursive=False,
                           place_holder=True, relpath=relpath)
    return image


def _material(value_name, texture, filepath, use_materials, relpath, srf):
    if use_materials:
        # the same name (or name.001 ...), the same texture - and the same SRF
        # line when it came from a v3o: its transparency, sides and type are
        # what the export writes for every model that uses it
        wanted = ntpath.basename(texture).lower()
        want_srf = json.dumps(srf)
        coloured = v3ofile.srf_colour(srf) is not None if srf else False
        for m in bpy.data.materials:
            if _SUFFIX.sub("", m.name) != value_name or m.library is not None or not m.node_tree:
                continue
            stored = m.get(SRF_PROP)
            if stored is not None and stored != want_srf:
                continue
            if coloured:
                if stored == want_srf:
                    return m
                continue
            if any(n.type == 'TEX_IMAGE' and n.image and _image_file_name(n.image) == wanted
                   for n in m.node_tree.nodes):
                return m
    mat = bpy.data.materials.new(value_name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    mat[SRF_PROP] = json.dumps(srf)
    # the SRF line's transparency (field 6) and sides (field 11) as material
    # settings, so the export writes them back and they can be changed
    if len(srf) > 11:
        if hasattr(mat, "em4_transparency"):
            t = str(srf[6]).strip()
            mat.em4_transparency = {'2': 'SEMI', '0': 'OPAQUE'}.get(t, 'AUTO')    # other values: kept as read
        mat.use_backface_culling = str(srf[11]).strip() != '1'
        mat["em4_sides_set"] = 1
    nodes = mat.node_tree.nodes
    colour = v3ofile.srf_colour(srf) if srf else None
    if colour is not None:
        # a surface coloured by number (no texture): the number is its colour
        texture = ""
        bsdf = nodes.get('Principled BSDF') or next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
        lin = [(c / 255.0) ** 2.2 for c in colour]
        if bsdf is not None:
            bsdf.inputs[0].default_value = (lin[0], lin[1], lin[2], 1.0)
        mat.diffuse_color = (lin[0], lin[1], lin[2], 1.0)
    image = _texture_image(texture, filepath, relpath) if texture else None
    if image is not None:
        tex = nodes.new(type='ShaderNodeTexImage')
        tex.image = image
        tex.location = -500, 0
        bsdf = nodes.get('Principled BSDF') or next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is not None:
            mat.node_tree.links.new(tex.outputs[0], bsdf.inputs[0])
            # semi-transparent surfaces (glass, lights): Blender shows the
            # texture's alpha see-through, as the game does
            if len(srf) > 6 and str(srf[6]).strip() == '2':
                from .export_v3o import show_texture_alpha
                show_texture_alpha(mat, True)
    return mat


def load(self, context, filepath, relpath=None, *, global_matrix='None', use_materials=False,
         use_shading=False, apply_scale=True, merge_vertices=True, import_animations=True,
         import_bone_animations=True, import_shared_animations=False, files=(), **_unused):
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    for o in context.selected_objects:
        o.select_set(False)
    if global_matrix == 'None' or global_matrix is None:
        global_matrix = Matrix()
    if isinstance(filepath, bytes):
        filepath = filepath.decode('utf-8', 'replace')
    name = os.path.splitext(os.path.basename(filepath))[0]

    try:
        with open(filepath, 'rb') as f:
            raw = f.read()
        data, complete = vmofile.unpack_info(raw)
        text = v3ofile.decode(data)
        if not complete:
            text = text[:text.rfind('\n') + 1]
            self.report({'WARNING'}, "%s is cut short in the game files - imported what is there"
                        % os.path.basename(filepath))
        model = v3ofile.parse(text)
    except Exception as e:
        print("v3o import failed:", repr(e))
        self.report({'ERROR'}, "Import failed: %s (%s)" % (os.path.basename(filepath), e))
        return {'CANCELLED'}
    if not model.verts:
        self.report({'WARNING'}, "%s has no vertices" % os.path.basename(filepath))
        return {'CANCELLED'}

    # -- skeleton ----------------------------------------------------------
    vmo = None
    vmo_path = ""
    W = {}
    if model.bones:
        vmo_path = skeleton.find_vmo(filepath)
        cand = [vmo_path] if vmo_path else []
        cand.append(skeleton.BUNDLED_BIND)
        for path in cand:
            try:
                v = vmofile.VMO.load(path)
            except Exception as e:
                print("v3o: cannot read %s: %s" % (path, e))
                continue
            if all(v.bind and v.bind.bone(b.name) for b in model.bones):
                vmo = v
                vmo_path = path if path != skeleton.BUNDLED_BIND else ""
                break
        if vmo is None:
            self.report({'WARNING'}, "%s: no .vmo with its %d bones found next to it - the person "
                        "is imported without skeleton (its parts will be in the wrong place)"
                        % (os.path.basename(filepath), len(model.bones)))
        else:
            W, _parents, _local = skeleton.bind_world(model, vmo)

    # -- vertices (game -> local: (-y, x, z)) --------------------------------
    nv = len(model.verts)
    pos = [None] * nv
    nor = [None] * nv
    if vmo is not None:
        first = {}
        for b in model.bones:
            for v, _w in b.weights:
                if 1 <= v <= nv and (v not in first):
                    first[v] = b.name
        for i, d in enumerate(model.verts):
            bn = first.get(i + 1)
            if bn is None:
                pos[i] = Vector(d[0:3])
                nor[i] = Vector(d[3:6]) / 256.0
            else:
                m = W[bn]
                pos[i] = m @ Vector(d[0:3])
                nor[i] = m.to_3x3() @ (Vector(d[3:6]) / 256.0)
    else:
        for i, d in enumerate(model.verts):
            pos[i] = Vector(d[0:3])
            nor[i] = Vector(d[3:6]) / 256.0
    verts = [(-p.y, p.x, p.z) for p in pos]
    normals = []
    raw_normals = []
    for n in nor:
        n = Vector((-n.y, n.x, n.z))
        raw_normals.append(tuple(n))
        normals.append(n.normalized() if n.length > 1e-6 else Vector((0, 0, 1)))
    # texture coordinates: v3o v is measured from the top
    uvs = [(d[6] / 1024.0, 1.0 - d[7] / 1024.0) for d in model.verts]

    # Blender holds neither a face that uses a vertex twice nor two faces on
    # the same vertices (double-sided parts): such a face gets a copy of a
    # vertex at the same place. src: Blender vertex -> file vertex; the
    # exporter joins the copies again.
    src = list(range(nv))
    faces = []
    face_surf = []
    used = set()
    for vs, surf, _rest in model.polys:
        idx = [v - 1 for v in vs]
        if len(idx) < 3 or not all(0 <= i < nv for i in idx):
            continue
        for j in range(len(idx)):
            if idx[j] in idx[:j]:
                src.append(src[idx[j]])
                idx[j] = len(src) - 1
        while tuple(sorted(idx)) in used:
            src.append(src[idx[0]])
            idx[0] = len(src) - 1
        used.add(tuple(sorted(idx)))
        faces.append(idx)
        face_surf.append(surf - 1)
    if len(src) > nv:
        verts += [verts[src[i]] for i in range(nv, len(src))]
        raw_normals += [raw_normals[src[i]] for i in range(nv, len(src))]
        normals += [normals[src[i]] for i in range(nv, len(src))]
        uvs += [uvs[src[i]] for i in range(nv, len(src))]
    blender_of = {}
    for i, f in enumerate(src):
        blender_of.setdefault(f, []).append(i)

    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    # the file's vertex numbers: with em4_co (below) they tell the exporter
    # which parts of the file still hold
    if nv:
        me.attributes.new(VID_ATTR, 'INT', 'POINT').data.foreach_set("value", [f + 1 for f in src])
    # header style (older files: VNUM 1.41 without the NUM lines)
    me[HEADER_PROP] = json.dumps({"vnum": model.vnum, "nums": bool(model.values), "nverts": nv,
                                  "flags": list(model.flags)})
    # vertex animations: the file's A lines. Blender recomputes normals of a
    # moved mesh its own way, so keyframes whose offsets are unchanged get the
    # file's normals back
    if import_animations and model.keys and vmo is None:
        me[ALINES_PROP] = json.dumps({k[0]: [c for v in k[2] for c in (v, *k[2][v])]
                                      for k in model.keys if k[2]}, separators=(",", ":"))
    if vmo is not None and nv:
        # the game's own BP lines cannot be recomputed to the unit (made from
        # its tool's float data), so vertices that are not moved get them back
        bp = {}
        for d in model.blend:
            v, bi = int(d[6]), int(d[7])
            if 1 <= v <= nv and 1 <= bi <= len(model.bones):
                bp.setdefault(str(v), {})[model.bones[bi - 1].name] = [int(d[0]), int(d[1]), int(d[2])]
        if bp:
            me[BP_PROP] = json.dumps(bp, separators=(",", ":"))
        # K weights as listed in the file (order, totals of 1022/1023)
        me[K_PROP] = json.dumps({b.name: [[int(v), int(w)] for v, w in b.weights] for b in model.bones},
                                separators=(",", ":"))
    # the last D field: an id from the modelling tool (3ds Max / vMax),
    # set in most game files
    if nv and any(len(d) > 11 and d[11] for d in model.verts):
        me.attributes.new(DID_ATTR, 'INT', 'POINT').data.foreach_set(
            "value", [int(model.verts[f][11]) if len(model.verts[f]) > 11 else 0 for f in src])
    # BOX / N / CBOX hold the modelling tool's unrounded bounds: kept for an
    # unchanged model
    if model.bounds:
        me[BOUNDS_PROP] = json.dumps(model.bounds)
    uv_layer = me.uv_layers.new()
    lv = [0] * len(me.loops)
    me.loops.foreach_get("vertex_index", lv)
    flat_uv = []
    for vi in lv:
        flat_uv += uvs[vi]
    uv_layer.data.foreach_set("uv", flat_uv)

    # materials
    surf_mat = []
    for srf in model.surfaces:
        mname = srf[0] if srf else "Material"
        tex = srf[4] if len(srf) > 4 else ""
        mat = _material(mname, tex, filepath, use_materials, relpath, srf)
        me.materials.append(mat)
        surf_mat.append(len(me.materials) - 1)
    if face_surf and surf_mat:
        me.polygons.foreach_set("material_index", [s if 0 <= s < len(surf_mat) else 0 for s in face_surf])

    me.validate(clean_customdata=False)
    me.update()
    # the file's exact normals per corner: Blender stores custom normals in a
    # compressed form, the exporter writes these back while they still fit
    if len(me.loops):
        lv = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", lv)
        att = me.attributes.new(NORMAL_ATTR, 'FLOAT_VECTOR', 'CORNER')
        att.data.foreach_set("vector", [c for i in lv for c in raw_normals[i]])
    if use_shading and len(me.loops):
        me.shade_smooth()
        lv = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", lv)
        me.normals_split_custom_set([normals[i] for i in lv])

    obj = bpy.data.objects.new(name, me)
    # where the model came from: the EM4 Prototype Tool's New Prototype uses
    # it as the prototype's ModelName (mod:Models/...)
    obj["em4_v3o_file"] = os.path.abspath(filepath)
    lc = context.view_layer.active_layer_collection
    collection = lc.collection
    if lc.exclude or lc.hide_viewport or collection.hide_viewport or collection.hide_select:
        # an object there could not be selected: Apply Scaling (and Edit
        # Mode for Merge Vertices / the skeleton) would not reach it
        collection = context.scene.collection
    collection.objects.link(obj)
    if collection != context.scene.collection:
        # (view_layer.objects is only synced later: ask the object)
        usable = obj.visible_get()
        if usable:
            try:
                obj.select_set(True)
                usable = obj.select_get()
            except RuntimeError:            # not in the view layer
                usable = False
        if not usable:
            # the same when a parent collection is excluded, hidden or not
            # selectable
            collection.objects.unlink(obj)
            collection = context.scene.collection
            collection.objects.link(obj)
    context.view_layer.objects.active = obj
    obj.select_set(True)

    # vertex animations (vehicles, rotors, doors): shape keys + markers
    if import_animations and model.keys and vmo is None:
        base = [c for v in verts for c in v]
        anims = []
        for anim_name, idxs in v3o_anim.group_keyframes([(k[0], k[1]) for k in model.keys]):
            keys = []
            for i in idxs:
                offs = model.keys[i][2]
                coords = None
                if offs:
                    coords = list(base)
                    for vi, d in offs.items():
                        for j in blender_of.get(vi - 1, ()):
                            coords[3 * j] += -d[1]
                            coords[3 * j + 1] += d[0]
                            coords[3 * j + 2] += d[2]
                keys.append((model.keys[i][0], model.keys[i][1], coords))
            anims.append((anim_name, keys))
        v3o_anim.build(obj, context.scene, anims)

    # weights before vertices are merged (merging keeps them)
    if vmo is not None:
        groups = {}
        for b in model.bones:
            groups[b.name] = obj.vertex_groups.new(name=b.name)
        per_vertex = {}
        for b in model.bones:
            for v, w in b.weights:
                for j in blender_of.get(v - 1, ()):
                    per_vertex.setdefault(j, []).append((b.name, w))
        by = {}
        for v, lst in per_vertex.items():
            tot = float(sum(w for _n, w in lst)) or 1.0
            for n, w in lst:
                by.setdefault((n, round(w / tot, 6)), []).append(v)
        for (n, w), idx in by.items():
            groups[n].add(idx, w, 'REPLACE')

    # scale / axes, as before: the object keeps the rotation, the scale is
    # applied to the mesh
    obj.matrix_world = global_matrix
    k = 1.0
    if apply_scale:
        loc, rot, sca = global_matrix.decompose()
        k = sca.x if abs(sca.x) > 1e-12 else 1.0
        bpy.ops.object.transform_apply(location=False, scale=True, rotation=False)
    # where each vertex was imported: faces whose corners have not moved keep
    # the file's normals on export (see em4_normal above)
    if len(me.vertices):
        co = [0.0] * (3 * len(me.vertices))
        me.vertices.foreach_get("co", co)
        me.attributes.new(POSITION_ATTR, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", co)
    if merge_vertices and vmo is not None:
        merge_vertices = False
        self.report({'INFO'}, "%s: vertices not merged - on persons the vertices at a seam belong "
                    "to different bones" % name)
    if merge_vertices:
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.remove_doubles(threshold=0.001, use_unselected=True, use_sharp_edge_from_normals=True)
        bpy.ops.object.mode_set(mode='OBJECT')

    if vmo is not None:
        arm = skeleton.build_armature(context, name, model, vmo, vmo_path, k, obj.matrix_world.copy(), collection)
        mod = obj.modifiers.new("Armature", 'ARMATURE')
        mod.object = arm
        mw = obj.matrix_world.copy()
        obj.parent = arm
        obj.matrix_parent_inverse = arm.matrix_world.inverted()
        obj.matrix_world = mw
        n_act = 0
        if import_bone_animations and vmo_path:
            acts = skeleton.import_animations(arm, vmo, context.scene, name)
            n_act += len(acts)
        if import_shared_animations:
            shared = skeleton.find_adult_anim(filepath)
            try:
                sv = vmofile.VMO.load(shared) if shared else None
            except Exception as e:
                sv = None
                print("v3o: cannot read %s: %s" % (shared, e))
            if sv is not None and skeleton.compatible([b.name for b in model.bones], None, sv):
                acts = skeleton.import_animations(arm, sv, context.scene, "adult_anim", shared=True)
                n_act += len(acts)
            elif sv is not None:
                self.report({'INFO'}, "%s: the shared person animations do not fit this skeleton" % name)
        print("v3o: %s - %d bones, %d actions" % (name, len(model.bones), n_act))
        obj.select_set(True)
        arm.select_set(True)
        context.view_layer.objects.active = obj
    return {'FINISHED'}
