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

# EM4 v3o importer/exporter by losiii - v3o export.
#
# One v3o vertex holds one normal and one texture coordinate, so a Blender
# vertex whose faces disagree on them is written once per combination (the
# copies follow the object's own vertices). Persons and animals (meshes with an
# Armature modifier) are written in the bind pose: every vertex in the space of
# its lowest-numbered bone (D line), its other bones (up to 4 in all) as blend
# points (BP lines), the bones as K lines - and the skeleton with its
# animations as a .vmo next to the .v3o.

import array
import json
import math
import os
import re
import shutil

import bpy
from mathutils import Matrix, Vector
from bpy_extras import io_utils, node_shader_utils
from bpy_extras.wm_utils.progress_report import ProgressReport

from . import skeleton
from . import v3o_anim
from . import v3ofile
from . import vmofile

MAX_BONES_PER_VERTEX = 4


def material_texture_image(mat):
    """The image of the material's colour (Base Color), else its first image."""
    if mat is None or mat.node_tree is None:
        return None
    try:
        wrap = node_shader_utils.PrincipledBSDFWrapper(mat, is_readonly=True)
        tex = wrap.base_color_texture
        if tex is not None and tex.image is not None:
            return tex.image
    except Exception:
        pass
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None:
            return node.image
    return None


def mesh_for_export(ob_for_convert, depsgraph):
    """(mesh, is_temp_datablock). Objects with shape keys get a copy without
    them: to_mesh() keeps a link to the shape keys, and triangulating
    (bm.to_mesh) would write into them."""
    data = getattr(ob_for_convert, "data", None)
    if ob_for_convert.type == 'MESH' and data is not None and data.shape_keys is not None:
        if ob_for_convert.is_evaluated:
            me = bpy.data.meshes.new_from_object(ob_for_convert, preserve_all_data_layers=True, depsgraph=depsgraph)
        else:
            me = bpy.data.meshes.new_from_object(ob_for_convert)
        return me, True
    return ob_for_convert.to_mesh(), False


def free_export_mesh(ob_for_convert, me, is_temp):
    if is_temp:
        bpy.data.meshes.remove(me)
    else:
        ob_for_convert.to_mesh_clear()


def mesh_triangulate(me):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()


def is_light_object(ob, light_cols=None):
    """Lights of the EM4 Prototype Tool add-on (Light Settings enabled) and
    everything in a collection named 'EXI...': they belong in the prototype
    (.e4p), not in the model - written into the .v3o they become untextured
    faces over the lamps they were made from."""
    ls = getattr(ob, "light_settings", None)
    if ls is not None and getattr(ls, "enable", False):
        return True
    return light_cols is not None and ob in light_cols


def light_collection_objects():
    """Objects in collections whose prefix starts with 'EXI' (the lights)."""
    out = set()
    for col in bpy.data.collections:
        if col.name.split('_', 1)[0].startswith('EXI'):
            out.update(col.all_objects)
    return out


def is_helper_object(ob):
    """An object of the EM4 Prototype Tool that is no part of the model: its
    Prototype Parts (the markers of children, doors, wheels and
    superstructures, the models loaded to show them, the physics shapes,
    the hinge and steering helpers) and its radiation planes. The children
    are prototypes of their own with their own models: written into the
    vehicle's model they were static copies of them (wheels that never turn
    and stay when the wheels are removed, every child twice; 1.3). 1.4: also
    the meshes Make Part Prototype made a part ('em4_part_source': written
    as their own model, they are no longer part of the body)."""
    try:
        return ("em4_part" in ob or "em4_part_model" in ob
                or bool(ob.get("em4_part_hinge")) or bool(ob.get("em4_radiation_of"))
                or bool(ob.get("em4_part_source")))
    except (TypeError, AttributeError):
        return False


def leave_out(objects):
    """(object lists without the light objects and the Prototype Tool's
    helper objects, names of the lights left out, names of the helpers)."""
    light_cols = light_collection_objects()
    lights, helpers = [], []
    out = []
    for obs in objects:
        keep = []
        for ob in obs:
            if is_light_object(ob, light_cols):
                if ob.name not in lights:
                    lights.append(ob.name)
            elif is_helper_object(ob):
                if ob.name not in helpers:
                    helpers.append(ob.name)
            else:
                keep.append(ob)
        out.append(keep)
    return out, lights, helpers


def toggle_edit_mode():
    """Enter and leave Edit Mode on the active object to flush pending
    updates. Objects without an Edit Mode are skipped."""
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.object.mode_set(mode='OBJECT')
        return True
    except RuntimeError:
        return False


def _r(x):
    return int(math.floor(x + 0.5))


# SRF fields (0-based after "SRF"), as used by the game's 5,144 surfaces
# (see v3ofile.py for what the engine reads):
#   0 name, 4 texture (or the colour number of a coloured surface), 5 517,
#   6 transparency: 0 = opaque, 2 = semi-transparent (texture alpha); 1 makes
#     the alpha do nothing
#   9 empty or 0 in the game's files (0 in ZModeler/mod files)
#  11 sides: 0 = backface culling (front side only), 1 = both sides drawn
SRF_TRANSPARENCY = 6
SRF_SIDES = 11


def material_transparent(mat):
    """True if the material shows its texture's alpha in Blender: something
    plugged into the shader's Alpha, Alpha below 1, or Blended render mode."""
    if mat is None:
        return False
    if getattr(mat, "surface_render_method", "") == 'BLENDED':
        return True
    if mat.node_tree is not None:
        for n in mat.node_tree.nodes:
            a = n.inputs.get("Alpha") if n.type == 'BSDF_PRINCIPLED' else None
            if a is None:
                continue
            if a.is_linked or a.default_value < 0.999:
                return True
    return False


def srf_transparency(mat, stored=None):
    """'2' or '0': the material's EM4 Transparency setting; Auto: the imported
    value, else what the material shows in Blender (or 'tran' in the name, as
    the old add-on did)."""
    mode = getattr(mat, "em4_transparency", 'AUTO') if mat is not None else 'AUTO'
    if mode == 'SEMI':
        return '2'
    if mode == 'OPAQUE':
        return '0'
    if stored:
        return stored               # imported value (also unusual ones, kept as read)
    if mat is not None and (material_transparent(mat) or 'tran' in mat.name.lower()):
        return '2'
    return '0'


def stored_srf(mat):
    """(transparency, sides) of the SRF line a material was imported with,
    or (None, None)."""
    try:
        srf = json.loads(mat["em4_srf"]) if mat is not None and mat.get("em4_srf") else None
    except (ValueError, TypeError):
        srf = None
    if srf and len(srf) >= 18:
        return str(srf[SRF_TRANSPARENCY]).strip(), str(srf[SRF_SIDES]).strip()
    return None, None


def game_transparency(mat):
    """The SRF transparency the export writes for this material ('2' = the
    texture's alpha is see-through in the game)."""
    return srf_transparency(mat, stored_srf(mat)[0])


def _principled(mat):
    """The Principled BSDF that makes the material's surface, or None."""
    nt = mat.node_tree
    if nt is None:
        return None
    out = None
    try:
        out = nt.get_output_node('ALL')
    except (AttributeError, TypeError):
        pass
    if out is None:
        out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    surf = out.inputs.get("Surface") if out is not None else None
    if surf is not None and surf.is_linked and surf.links[0].from_node.type == 'BSDF_PRINCIPLED':
        return surf.links[0].from_node
    return next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)


def _colour_image_node(mat, bsdf):
    """The Image Texture node giving the material its colour, else its first one."""
    base = bsdf.inputs.get("Base Color") if bsdf is not None else None
    if base is not None and base.is_linked:
        n = base.links[0].from_node
        if n.type == 'TEX_IMAGE' and n.image is not None:
            return n
    return next((n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None),
                None)


def texture_alpha_shown(mat):
    """True / False: the texture's alpha is plugged into the shader's Alpha
    (Blender shows it see-through); None: no texture / shader to tell."""
    if mat is None or mat.node_tree is None:
        return None
    bsdf = _principled(mat)
    tex = _colour_image_node(mat, bsdf) if bsdf is not None else None
    alpha = bsdf.inputs.get("Alpha") if bsdf is not None else None
    if tex is None or alpha is None:
        return None
    return any(l.from_node == tex for l in alpha.links)


def show_texture_alpha(mat, on=True):
    """Show the material's texture alpha in Blender the way the game does
    with transparency 2: on = the image's Alpha plugged into the shader's
    Alpha (clear where the texture is clear), off = unplugged again. An
    Alpha the material gets from anything else (its own set-up) is left
    alone. Returns True when something changed."""
    if mat is None or mat.node_tree is None:
        return False
    bsdf = _principled(mat)
    if bsdf is None:
        return False
    tex = _colour_image_node(mat, bsdf)
    alpha = bsdf.inputs.get("Alpha")
    if tex is None or alpha is None or "Alpha" not in tex.outputs:
        return False
    links = mat.node_tree.links
    changed = False
    if on:
        if not alpha.is_linked:
            links.new(tex.outputs["Alpha"], alpha)
            changed = True
        elif not any(l.from_node == tex for l in alpha.links):
            return False
        if tex.image.alpha_mode == 'NONE':
            tex.image.alpha_mode = 'STRAIGHT'
            changed = True
        # Blender 4.2+: Dithered and Blended both show the alpha; older
        # versions need a blend mode other than Opaque
        if not hasattr(mat, "surface_render_method") and getattr(mat, "blend_method", "") == 'OPAQUE':
            mat.blend_method = 'HASHED'
            changed = True
    else:
        for l in list(alpha.links):
            if l.from_node == tex:
                links.remove(l)
                changed = True
    return changed


# Material Preview draws a see-through texel solid or clear on each sample
# (render method Dithered) and averages the samples: with Blender's 16
# viewport samples a 42% clear light bar lens stays grainy, 128 leaves a
# little grain, 256 is smooth. (Blended would be smooth at once, but it
# sorts whole objects, not faces: on a model that shares one material the
# insides then draw over the doors - so it is not used.)
SMOOTH_SAMPLES = 256


def shows_see_through(mat):
    """True: the material is written semi-transparent and Blender shows its
    texture's alpha (a texture that was found, not a placeholder)."""
    if game_transparency(mat) != '2' or not texture_alpha_shown(mat):
        return False
    image = _colour_image_node(mat, _principled(mat)).image
    return bool(image.size[0] and image.size[1])


def see_through_grainy(scene):
    """True when the scene's viewport samples stop before see-through
    texels average out (0 = unlimited is fine)."""
    n = getattr(getattr(scene, "eevee", None), "taa_samples", 0)
    return 0 < n < SMOOTH_SAMPLES


def smooth_see_through(scene):
    """Raise the scene's viewport samples to SMOOTH_SAMPLES (never lowers
    them). Returns the old number when it changed, else None."""
    if not see_through_grainy(scene):
        return None
    old = scene.eevee.taa_samples
    scene.eevee.taa_samples = SMOOTH_SAMPLES
    return old


# A material made in Blender (not imported) is written opaque until its
# texture's alpha is plugged in or it is set Semi-Transparent: the panel
# only hints when the texture has clear parts. Not decided by the texture
# alone: 248 of the game's 3,514 textured opaque (0) SRF lines use a
# texture with clear texels (the alpha means something else there: the
# police and ambulance persons' textures are 93-97% clear), against 1,366
# of its 1,589 semi-transparent (2) ones (em4tests/em4re/alphastats.py).
CLEAR_HINT = 0.01
_ALPHA_SHARES = {}


def texture_alpha_shares(image):
    """(clear, partly clear) share of the image's texels: alpha below 0.5/255,
    and between that and 254.5/255. (0, 0) without an alpha channel or
    pixels. Cached per image (name, file, size, edited)."""
    if image is None:
        return 0.0, 0.0
    try:
        size = tuple(image.size)
        key = (image.name_full, image.filepath_raw, size, image.is_dirty, image.channels)
    except (AttributeError, ReferenceError):
        return 0.0, 0.0
    if key in _ALPHA_SHARES:
        return _ALPHA_SHARES[key]
    shares = (0.0, 0.0)
    n = size[0] * size[1]
    if n and image.channels == 4:
        try:
            import numpy as np
            px = np.empty(n * 4, dtype=np.float32)
            image.pixels.foreach_get(px)
            a = px[3::4]
            clear = float(np.count_nonzero(a < 0.5 / 255.0)) / n
            partly = float(np.count_nonzero(a <= 254.5 / 255.0)) / n - clear
            shares = (clear, partly)
        except (RuntimeError, ValueError, ImportError):
            pass
    if len(_ALPHA_SHARES) > 256:
        _ALPHA_SHARES.clear()
    _ALPHA_SHARES[key] = shares
    return shares


def srf_sides(mat, mode='MATERIAL', stored=None):
    """'1' (both sides) or '0' (backface culling). mode: MATERIAL = the
    material's own Backface Culling checkbox, ON = culling on every surface,
    OFF = every surface drawn from both sides."""
    if mode == 'ON':
        return '0'
    if mode == 'OFF':
        return '1'
    if mat is None:
        return '0'
    if stored in ('0', '1') and not mat.get(SIDES_SET_PROP):
        return stored               # imported before the checkbox was set from the file
    return '0' if mat.use_backface_culling else '1'


SIDES_SET_PROP = "em4_sides_set"


def clean_field(text):
    """A text that fits one comma separated v3o field (no commas, no line
    breaks): a comma would shift every field after it."""
    return str(text).replace(",", "_").replace("\r", " ").replace("\n", " ").strip()


_BLENDER_SUFFIX = re.compile(r"\.\d{3,}$")      # Blender's ".001" for a second "glass"


def surface_name(mat):
    """The SRF name written for a material: the name it was imported with
    while it is still called that (Blender adds '.001' to a second material
    of the same name), else the material's own name."""
    try:
        stored = json.loads(mat["em4_srf"])[0] if mat.get("em4_srf") else None
    except (ValueError, TypeError, IndexError, KeyError):
        stored = None
    if stored is not None and str(stored) == _BLENDER_SUFFIX.sub("", mat.name):
        return clean_field(stored)
    return clean_field(mat.name)


def _srf_fields(mat, name, texture, sides_mode='MATERIAL'):
    """SRF fields: the material's own as imported (texture, transparency and
    sides from the material's current settings), else the game's layout."""
    name, texture = clean_field(name), clean_field(texture)
    srf = None
    if mat is not None and mat.get("em4_srf"):
        try:
            srf = [str(x) for x in json.loads(mat["em4_srf"])]
        except ValueError:
            srf = None
    stored_t = stored_s = None
    if srf and len(srf) >= 18:
        stored_t, stored_s = srf[SRF_TRANSPARENCY].strip(), srf[SRF_SIDES].strip()
    else:
        srf = [name, '0', '0', '0', texture, '517', '0', '0', '0', '0',
               '0', '0', '0', '0', '0', '0', '0', '0']
    srf[0] = name
    if not (texture in ("", "NoImageFound") and v3ofile.srf_colour(srf) is not None):
        srf[4] = texture            # (a coloured surface keeps its colour number)
    srf[SRF_TRANSPARENCY] = srf_transparency(mat, stored_t)
    srf[SRF_SIDES] = srf_sides(mat, sides_mode, stored_s)
    return srf


class _Obj:
    """One exported mesh object: where its vertices went in the file."""
    pass


def _read_mesh(ob, ob_mat, depsgraph, gm, center, use_modifiers):
    """(mesh, temp, eval object) transformed into export space and triangulated."""
    ob_for_convert = ob.evaluated_get(depsgraph) if use_modifiers else ob.original
    try:
        me, temp = mesh_for_export(ob_for_convert, depsgraph)
    except RuntimeError:
        return None, None, None, None
    if me is None:
        return None, None, None, None
    mesh_triangulate(me)
    # for the imported normals (see _corner_normals): which vertices are still
    # where they were imported
    nv = len(me.vertices)
    still = None
    att = me.attributes.get(POSITION_ATTR)
    if nv and att is not None and att.domain == 'POINT' and att.data_type == 'FLOAT_VECTOR':
        co = array.array('f', bytes(12 * nv))
        me.vertices.foreach_get("co", co)
        org = array.array('f', bytes(12 * nv))
        att.data.foreach_get("vector", org)
        still = [all(abs(co[j] - org[j]) <= 1e-5 * (1.0 + abs(org[j])) for j in range(3 * i, 3 * i + 3))
                 for i in range(nv)]
    full = gm @ ob_mat
    me.transform(full)
    if full.determinant() < 0.0:          # mirrored: the faces would point inward
        me.flip_normals()
    return me, temp, ob_for_convert, (full.to_3x3().inverted_safe().transposed(), still)


def _positions(me, origin):
    nv = len(me.vertices)
    co = array.array('f', bytes(12 * nv))
    me.vertices.foreach_get("co", co)
    ox, oy, oz = (origin.x, origin.y, origin.z) if origin is not None else (0.0, 0.0, 0.0)
    # export space -> game: (x, y, z) = (vy, -vx, vz)
    return [(co[3 * i + 1] - oy, -(co[3 * i] - ox), co[3 * i + 2] - oz) for i in range(nv)]


NORMAL_ATTR = "em4_normal"
POSITION_ATTR = "em4_co"
VID_ATTR = "em4_vid"
BP_PROP = "em4_bp"
K_PROP = "em4_k"
DID_ATTR = "em4_did"
BOUNDS_PROP = "em4_bounds"
HEADER_PROP = "em4_header"
ALINES_PROP = "em4_alines"
_KEEP_COS = math.cos(math.radians(3.0))


def _corner_normals(me, info):
    """Per corner: (game normal x256 as ints, exact, as floats). Imported meshes carry the
    file's normals (em4_normal); they are written back as long as Blender's
    face has not been moved (em4_co) or Blender's normal still points the
    same way (within 3 degrees), so unchanged models keep their normals to the
    last digit - Blender averages custom normals around a vertex and cannot
    always hold them."""
    nl = len(me.loops)
    cn = array.array('f', bytes(12 * nl))
    if nl:
        me.corner_normals.foreach_get("vector", cn)
    att = me.attributes.get(NORMAL_ATTR)
    M, still = info
    av = None
    if nl and att is not None and att.domain == 'CORNER' and att.data_type == 'FLOAT_VECTOR':
        av = array.array('f', bytes(12 * nl))
        att.data.foreach_get("vector", av)
        kept = [False] * nl
        if still is not None:
            lv = array.array('i', bytes(4 * nl))
            me.loops.foreach_get("vertex_index", lv)
            for p in me.polygons:
                r = range(p.loop_start, p.loop_start + p.loop_total)
                if all(still[lv[li]] for li in r):
                    for li in r:
                        kept[li] = True
    out = []
    for i in range(nl):
        x, y, z = cn[3 * i], cn[3 * i + 1], cn[3 * i + 2]
        if av is not None:
            a = Vector((av[3 * i], av[3 * i + 1], av[3 * i + 2]))
            ln = a.length
            b = M @ a
            if kept[i] and (ln < 1e-9 or b.length < 1e-9):
                out.append(((0, 0, 0), True, (0.0, 0.0, 0.0)))      # the file's zero normal
                continue
            if ln > 1e-9 and b.length > 1e-9:
                b.normalize()
                d = b.x * x + b.y * y + b.z * z
                # untouched faces keep any normal the file had (some point
                # away from their face), edited ones while it still fits
                if kept[i] or (ln > 0.5 and d >= _KEEP_COS):
                    b *= 256.0 * ln
                    g = (b.y, -b.x, b.z)
                    out.append(((_r(g[0]), _r(g[1]), _r(g[2])), True, g))
                    continue
        g = (y * 256.0, -x * 256.0, z * 256.0)
        out.append(((_r(g[0]), _r(g[1]), _r(g[2])), False, g))
    return out


def _untouched(o, nverts=None):
    """True if every vertex of the object is still where it was imported and
    all of the file's vertices are there (nverts: their number)."""
    if o.vid is None or o.still is None or not all(o.still):
        return False
    ids = set(o.vid)
    return nverts is None or (len(ids) == nverts and min(ids) == 1 and max(ids) == nverts)


def _kept_bounds(objs, world, bind_kept=True):
    """The imported BOX / N / CBOX lines while they still describe the model:
    they hold the modelling tool's unrounded bounds. Kept as they are for an
    untouched model, else while BOX is the same and CBOX within one game unit.
    [] = compute them."""
    if len(objs) != 1 or not objs[0].bounds:
        return []
    try:
        old = json.loads(objs[0].bounds)
        nfile = json.loads(objs[0].header).get("nverts") if objs[0].header else None
        if bind_kept and nfile and _untouched(objs[0], nfile):
            return [l.strip() for l in old]
        new = v3ofile.bounds_lines(world)
        f = lambda line: [float(x) for x in line.split(",")[1:]]
        ob = next(l for l in old if l.strip().upper().startswith("BOX"))
        oc = next(l for l in old if l.strip().upper().startswith("CBOX"))
        if f(ob) != f(new[0]):
            return []
        if any(abs(a - b) > 0.0101 for a, b in zip(f(oc), f(new[2]))) or len(f(oc)) != 6:
            return []
        return [l.strip() for l in old]
    except (ValueError, StopIteration, TypeError):
        return []


def _keep_k_weights(model, objs, sk, verts, source, work_to_obj):
    """Bones whose weights are those imported (same vertices, each within 2
    of 1024) keep the file's own list: its order and its totals of 1022/1023."""
    if not sk.kept_bind:
        return
    owners = [o for o in objs if o.kw and o.vid is not None]
    if len(owners) != 1:
        return
    o = owners[0]
    try:
        stored = json.loads(o.kw)
    except ValueError:
        return
    vid_to_vi = {}
    for vi in range(len(verts)):
        wi, bvi = source[vi]
        if work_to_obj.get(wi) is not o or not o.still[bvi]:
            continue
        v = o.vid[bvi]
        vid_to_vi[v] = None if v in vid_to_vi else vi + 1     # None: split on export
    for b in model.bones:
        lst = stored.get(b.name)
        if not lst:
            continue
        cur = dict(b.weights)
        mapped = [(vid_to_vi.get(v), w) for v, w in lst]
        if any(v is None for v, _w in mapped) or len(mapped) != len(cur):
            continue
        if {v for v, _w in mapped} != set(cur) or any(abs(cur[v] - w) > 2 for v, w in mapped):
            continue
        b.weights = mapped


def write_file(filepath, objects, depsgraph, scene,
               EXPORT_APPLY_MODIFIERS=True,
               EXPORT_ANIMATION=False,
               EXPORT_ANIMATION_REVERSE=False,
               EXPORT_FNAME='open',
               EXPORT_RNAME='close',
               EXPORT_FRAME_TIME=250,
               EXPORT_FRAME_STEP=0,
               EXPORT_END_STATE_ANIM=True,
               EXPORT_CENTER_OBJECTS=False,
               EXPORT_GLOBAL_MATRIX=None,
               EXPORT_USE_ANIMATION_NORMALS=False,
               EXPORT_PATH_MODE='AUTO',
               progress=None,
               EXPORT_MARKER_ANIMS=True,
               EXPORT_VMO=True,
               operator=None,
               EXPORT_SIDES='MATERIAL',
               EXPORT_ALPHA_MATS=None,
               ):
    def report(kind, msg):
        print("v3o:", msg)
        if operator is not None:
            operator.report({kind}, msg)

    gm = EXPORT_GLOBAL_MATRIX if EXPORT_GLOBAL_MATRIX is not None else Matrix()
    copy_set = set()

    # -- what is exported --------------------------------------------------
    work = []           # (index in objects, ob, ob_mat)
    for i, ob_main in enumerate(objects):
        if ob_main.type == 'ARMATURE':
            continue
        if ob_main.parent and ob_main.parent.instance_type in {'VERTS', 'FACES'}:
            continue
        obs = [(ob_main, ob_main.matrix_world.copy())]
        if ob_main.is_instancer:
            obs += [(dup.instance_object.original, dup.matrix_world.copy())
                    for dup in depsgraph.object_instances
                    if dup.parent and dup.parent.original == ob_main]
        for k, (ob, mat) in enumerate(obs):
            work.append(((i, k), ob, mat))

    arms = []
    for _key, ob, _m in work:
        a = skeleton.armature_of(ob) if ob.type == 'MESH' else None
        if a is not None and len(ob.vertex_groups) and a not in arms:
            arms.append(a)
    arm = arms[0] if arms else None
    if len(arms) > 1:
        report('WARNING', "%s: meshes of %d armatures - only %s is written as skeleton"
               % (os.path.basename(filepath), len(arms), arm.name))
    saved_pose = None
    if arm is not None:
        saved_pose = arm.data.pose_position
        arm.data.pose_position = 'REST'
        depsgraph.update()

    # -- animations (vertex animations; persons use their skeleton instead) --
    marker_plan = []
    if arm is None and EXPORT_MARKER_ANIMS:
        marker_plan = v3o_anim.export_plan(scene, objects)
    if arm is not None:
        EXPORT_ANIMATION = EXPORT_ANIMATION_REVERSE = False
    if marker_plan:
        EXPORT_ANIMATION = EXPORT_ANIMATION_REVERSE = False
        scene_frames = [fr for _name, keys in marker_plan for fr, _ms, _kn in keys]
    elif EXPORT_ANIMATION or EXPORT_ANIMATION_REVERSE:
        scene_frames = list(range(scene.frame_start, scene.frame_end + 1))
    else:
        scene_frames = []
    animating = bool(scene_frames)
    moving = {o.name for o in objects if v3o_anim.is_animated(o)} if marker_plan else None

    # -- base pose -----------------------------------------------------------
    try:
        if animating:
            v3o_anim.set_frame(scene, 1)
            depsgraph.update()

        model = v3ofile.Model()
        surfaces = []           # [(name, srf fields)]
        surf_index = {}
        verts = []              # [game position (float), normal (int3), uv (int2)]
        source = []             # per v3o vertex: (object number, blender vertex)
        polys = []              # [(a, b, c, surface name)]
        objs = []
        source_dir = os.path.dirname(bpy.data.filepath)
        dest_dir = os.path.dirname(filepath)

        def surface(mat, slot_missing=False):
            if mat is None:
                name, key, tex = 'None', None, 'NoMaterialFound'
            else:
                name, key = surface_name(mat), mat.name
                image = material_texture_image(mat)
                if image is not None and image.filepath:
                    tex = io_utils.path_reference(image.filepath, source_dir, dest_dir,
                                                  EXPORT_PATH_MODE, "", copy_set, image.library)
                else:
                    tex = 'NoImageFound'
            if key not in surf_index:
                surf_index[key] = len(surfaces) + 1
                srf = _srf_fields(mat, name, tex, EXPORT_SIDES)
                surfaces.append(srf)
                if "," in tex:
                    report('WARNING', "Surface '%s': the texture name '%s' has a comma, which a v3o "
                           "cannot hold - written as '%s'; rename the file to that"
                           % (name, os.path.basename(tex), os.path.basename(srf[4])))
                ty, lighting = v3ofile.srf_type(srf)
                if ty in (80, 81) or lighting == 4:
                    report('WARNING', "Surface '%s': %s - the game refuses it in models (type "
                           "field %s)" % (name, "sky" if ty in (80, 81) else "lightmapping", srf[5]))
                if EXPORT_ALPHA_MATS is not None and mat is not None and srf[SRF_TRANSPARENCY] == '2':
                    EXPORT_ALPHA_MATS.append(mat)     # see-through in game: show it so in Blender
            return surf_index[key]

        for oi, (key, ob, ob_mat) in enumerate(work):
            if key[1] == 0:
                ob_mat = ob.matrix_world.copy()     # at frame 1 when animating
            origin = (gm @ ob.location) if EXPORT_CENTER_OBJECTS else None
            me, temp, ob_eval, info = _read_mesh(ob, ob_mat, depsgraph, gm, EXPORT_CENTER_OBJECTS,
                                                 EXPORT_APPLY_MODIFIERS or bool(marker_plan) or arm is not None)
            if me is None:
                continue
            try:
                if not (len(me.vertices) + len(me.loops)):
                    continue
                o = _Obj()
                o.key = key
                o.ob = ob
                o.first = len(verts)
                o.nverts = len(me.vertices)
                o.nloops = len(me.loops)
                pos = _positions(me, origin)
                cn = _corner_normals(me, info)
                uvl = me.uv_layers.active
                uv = array.array('f', bytes(8 * len(me.loops)))
                if uvl is not None and len(me.loops):
                    uvl.data.foreach_get("uv", uv)
                lv = array.array('i', bytes(4 * len(me.loops)))
                me.loops.foreach_get("vertex_index", lv)
                mats = [s.material for s in ob.material_slots] if ob.material_slots else []
                if not mats:
                    mats = list(getattr(ob.data, "materials", []))
                # vertices numbered like the file they came from (em4_vid):
                # copies the importer made for double-sided or degenerate
                # faces are joined again while they are not moved
                o.still = info[1]
                o.vid = None
                va = me.attributes.get(VID_ATTR)
                if o.still is not None and va is not None and va.domain == 'POINT' and va.data_type == 'INT':
                    o.vid = array.array('i', bytes(4 * len(me.vertices)))
                    va.data.foreach_get("value", o.vid)
                # this object's vertices first (in Blender's order), copies after
                o.slot = [0] * len(pos)
                first_of = {}
                for i, p in enumerate(pos):
                    if o.vid is not None and o.still[i] and o.vid[i] > 0:
                        if o.vid[i] in first_of:
                            o.slot[i] = first_of[o.vid[i]]
                            continue
                        first_of[o.vid[i]] = len(verts)
                    o.slot[i] = len(verts)
                    verts.append([p, None, None, None])
                    source.append((oi, i))
                copies = {}                     # v3o vertex -> [v3o copies]
                o.loop_map = [0] * len(me.loops)
                for li in range(len(me.loops)):
                    vi = lv[li]
                    n, exact, nf = cn[li]
                    t = (_r(uv[2 * li] * 1024), _r((1.0 - uv[2 * li + 1]) * 1024)) if uvl is not None else (0, 0)
                    base = o.slot[vi]
                    target = None
                    if verts[base][1] is None:
                        verts[base][1], verts[base][2], verts[base][3] = n, t, nf
                        target = base
                    elif not EXPORT_USE_ANIMATION_NORMALS:
                        # Blender's own normals of one smooth vertex can differ
                        # in the last digit from corner to corner
                        slack = 0 if exact else 1
                        for c in [base] + copies.get(base, []):
                            if verts[c][2] == t and all(abs(verts[c][1][j] - n[j]) <= slack for j in range(3)):
                                target = c
                                break
                    if target is None:
                        verts.append([pos[vi], n, t, nf])
                        source.append((oi, vi))
                        target = len(verts) - 1
                        copies.setdefault(base, []).append(target)
                    o.loop_map[li] = target
                o.copies = copies
                for p in me.polygons:
                    li = p.loop_start
                    mi = p.material_index
                    mat = mats[mi] if 0 <= mi < len(mats) else (mats[-1] if mats else None)
                    polys.append((o.loop_map[li] + 1, o.loop_map[li + 1] + 1, o.loop_map[li + 2] + 1, surface(mat)))
                o.did = None
                da = me.attributes.get(DID_ATTR)
                if da is not None and da.domain == 'POINT' and da.data_type == 'INT':
                    o.did = array.array('i', bytes(4 * len(me.vertices)))
                    da.data.foreach_get("value", o.did)
                # what the file had, for the parts still as imported
                src = ob.data if ob.type == 'MESH' else None
                o.bounds = src.get(BOUNDS_PROP) if src is not None else None
                o.kw = src.get(K_PROP) if src is not None else None
                o.header = src.get(HEADER_PROP) if src is not None else None
                o.alines = src.get(ALINES_PROP) if src is not None else None
                o.bp = {}
                if arm is not None:
                    names = [g.name for g in ob.vertex_groups]
                    vw = []
                    for v in me.vertices:
                        vw.append([(names[g.group], g.weight) for g in v.groups
                                   if g.group < len(names) and g.weight > 1e-5])
                    o.vweights = vw
                    raw = src.get(BP_PROP) if src is not None else None
                    if o.vid is not None and raw:
                        try:
                            o.bp = json.loads(raw)
                        except ValueError:
                            o.bp = {}
                objs.append(o)
            finally:
                free_export_mesh(ob_eval, me, temp)

        if not surfaces:
            surface(None)
        # vertices without faces keep a neutral normal / texture coordinate
        for v in verts:
            if v[1] is None:
                v[1], v[2], v[3] = (0, 0, 0), (0, 0), (0.0, 0.0, 0.0)

        # -- animation frames (vertex animations) ----------------------------
        frame_pos = {}      # frame -> {v3o index: (x, y, z) ints}
        frame_nor = {}
        if animating:
            by_key = {o.key: o for o in objs}
            for frame in scene_frames:
                v3o_anim.set_frame(scene, frame)
                if not marker_plan:
                    toggle_edit_mode()
                depsgraph = bpy.context.evaluated_depsgraph_get()
                fp = {}
                fn = {}
                for oi, (key, ob, ob_mat) in enumerate(work):
                    o = by_key.get(key)
                    if o is None:
                        continue
                    if moving is not None and ob.name not in moving:
                        continue
                    origin = (gm @ ob.location) if EXPORT_CENTER_OBJECTS else None
                    me, temp, ob_eval, info = _read_mesh(ob, ob.matrix_world.copy() if key[1] == 0 else ob_mat,
                                                   depsgraph, gm, EXPORT_CENTER_OBJECTS, True)
                    if me is None:
                        continue
                    try:
                        if len(me.vertices) != o.nverts or len(me.loops) != o.nloops:
                            report('WARNING', "%s changes its mesh during the animation - frame %s skipped"
                                   % (ob.name, frame))
                            continue
                        pos = _positions(me, origin)
                        cn = _corner_normals(me, info)
                        for vi, p in enumerate(pos):
                            q = (_r(p[0]), _r(p[1]), _r(p[2]))
                            fp[o.slot[vi]] = q
                            for c in o.copies.get(o.slot[vi], []):
                                fp[c] = q
                        for li, t in enumerate(o.loop_map):
                            fn[t] = cn[li][0]
                    finally:
                        free_export_mesh(ob_eval, me, temp)
                frame_pos[frame] = fp
                frame_nor[frame] = fn
            v3o_anim.set_frame(scene, 1)
    finally:
        if arm is not None:
            arm.data.pose_position = saved_pose

    # -- vertices / skeleton -----------------------------------------------
    world = [v[0] for v in verts]                       # bind pose positions (game)
    base_int = [(_r(p[0]), _r(p[1]), _r(p[2])) for p in world]
    model.surfaces = surfaces
    model.polys = [([a, b, c], s, None) for a, b, c, s in polys]
    vmo_out = None
    # source[] holds the work index; map it to the _Obj
    work_to_obj = {}
    for o in objs:
        for wi, (key, _ob, _m) in enumerate(work):
            if key == o.key:
                work_to_obj[wi] = o

    # the last D field links a vertex to another one (1-based); the engine looks
    # it up in a table of the model's vertices without a check, so a link past the
    # end crashes the game and the editor (vision71.dll, 2026-12). Links kept from
    # an imported file are only valid while the vertex count fits them.
    for o in objs:
        if o.did is not None and any(x < 0 or x > len(verts) for x in o.did):
            report('WARNING', "%s: vertex links (em4_did) point past the %d vertices - written "
                   "as 0 (the game crashes on them)" % (o.ob.name, len(verts)))
            o.did = None

    def did(vi):
        wi, bvi = source[vi]
        o = work_to_obj.get(wi)
        return o.did[bvi] if o is not None and o.did is not None else 0

    if arm is None:
        model.verts = [[*base_int[i], *v[1], *v[2], 0, 0, 0, did(i)] for i, v in enumerate(verts)]
    else:
        sk = skeleton.SkeletonExport(arm, gm, scene)
        bad = [n for n in sk.names if "," in n or "\n" in n]
        if bad:
            # the K line and the .vmo must name a bone the same way
            raise ValueError("Bone names with a comma cannot be written into a v3o: %s - rename "
                             "them (nothing was written)" % ", ".join("'%s'" % n for n in bad[:6]))
        index = {n: i for i, n in enumerate(sk.names)}
        unbound = 0
        dropped = 0
        bone_w = [[] for _n in sk.names]          # per bone [(vertex, weight, local position)]
        model.verts = []
        blend = []
        for vi, v in enumerate(verts):
            wi, bvi = source[vi]
            o = work_to_obj.get(wi)
            ws = [(n, w) for n, w in (o.vweights[bvi] if o is not None else []) if n in index]
            if not ws:
                unbound += 1
                ws = [(sk.names[0], 1.0)]
            ws.sort(key=lambda x: -x[1])
            if len(ws) > MAX_BONES_PER_VERTEX:
                dropped += 1
                ws = ws[:MAX_BONES_PER_VERTEX]
            tot = sum(w for _n, w in ws) or 1.0
            raw = [(n, w / tot * 1024.0) for n, w in ws]
            ints = [int(math.floor(x)) for _n, x in raw]
            rest = 1024 - sum(ints)
            order = sorted(range(len(raw)), key=lambda i: -(raw[i][1] - ints[i]))
            for i in order[:rest]:
                ints[i] += 1
            pairs = sorted(((index[n], iw) for (n, _x), iw in zip(raw, ints) if iw > 0), key=lambda x: x[0])
            if not pairs:
                pairs = [(index[raw[0][0]], 1024)]
            p = Vector(world[vi])
            # the normal lives in the space of the vertex's first bone; the
            # game files repeat that same normal on every BP line
            ln = sk.inv[sk.names[pairs[0][0]]].to_3x3() @ Vector(v[3])
            lni = (_r(ln.x), _r(ln.y), _r(ln.z))
            kept = None
            if sk.kept_bind and o is not None and o.vid is not None and o.still[bvi]:
                kept = o.bp.get(str(o.vid[bvi]))
            for k, (bi, iw) in enumerate(pairs):
                lp = sk.inv[sk.names[bi]] @ p
                lpi = (_r(lp.x), _r(lp.y), _r(lp.z))
                if k and kept and sk.names[bi] in kept:
                    q = kept[sk.names[bi]]
                    if max(abs(q[j] - lpi[j]) for j in range(3)) <= 3:
                        lpi = tuple(q)
                bone_w[bi].append((vi + 1, iw, lpi))
                if k == 0:
                    model.verts.append([*lpi, *lni, *v[2], 0, 0, 0, did(vi)])
                else:
                    blend.append([*lpi, *lni, vi + 1, bi + 1])
        model.blend = blend
        # bones
        for bi, n in enumerate(sk.names):
            b = v3ofile.Bone(n)
            p = sk.parent[n]
            b.parent = index[p] + 1 if p else 0
            kids = [j for j, m in enumerate(sk.names) if sk.parent[m] == n]
            b.child = kids[0] + 1 if kids else 0
            sibs = [j for j, m in enumerate(sk.names) if sk.parent[m] == p and j > bi]
            b.sibling = sibs[0] + 1 if sibs else 0
            pts = [lp for _v, _w, lp in bone_w[bi]]
            if pts:
                b.box = [min(q[0] for q in pts), min(q[1] for q in pts), min(q[2] for q in pts),
                         max(q[0] for q in pts), max(q[1] for q in pts), max(q[2] for q in pts)]
            ex = sk.extra.get(n)
            if ex and len(ex) == 8:
                b.extra = list(ex)
            b.weights = [(v, w) for v, w, _lp in bone_w[bi]]
            model.bones.append(b)
        _keep_k_weights(model, objs, sk, verts, source, work_to_obj)
        model.flags = ['SKELETAL'] + (['BLENDED'] if blend else [])
        if unbound:
            report('WARNING', "%d vertices have no bone weight - bound to %s" % (unbound, sk.names[0]))
        if dropped:
            report('WARNING', "%d vertices had more than %d bones - the weakest were left out"
                   % (dropped, MAX_BONES_PER_VERTEX))
        if EXPORT_VMO:
            untouched = False
            if len(objs) == 1 and objs[0].header:
                try:
                    untouched = _untouched(objs[0], json.loads(objs[0].header).get("nverts"))
                except ValueError:
                    pass
            vmo_out = _build_vmo(sk, world, model, report, refresh_bbox=not untouched)
        _check_compatible(sk, report)

    # -- vertex animations -------------------------------------------------
    # the file's A lines (one imported object): file vertex -> v3o vertex
    stored_a, a_map = {}, {}
    if len(objs) == 1 and objs[0].alines and objs[0].vid is not None:
        o = objs[0]
        try:
            stored_a = json.loads(o.alines)
        except ValueError:
            stored_a = {}
        seen = {}
        for vi in range(len(verts)):
            wi, bvi = source[vi]
            if work_to_obj.get(wi) is o and o.still[bvi]:
                v = o.vid[bvi]
                seen[v] = None if v in seen else vi + 1
        a_map = {v: t for v, t in seen.items() if t is not None}

    file_frames = set()     # frames written exactly as the imported file had them

    def a_lines(frame, kname=None):
        out = {}
        fp = frame_pos.get(frame, {})
        fn = frame_nor.get(frame, {})
        for vi in sorted(fp):
            q = fp[vi]
            b = base_int[vi]
            n = fn.get(vi, verts[vi][1])
            if q != b or n != verts[vi][1]:
                out[vi + 1] = (q[0] - b[0], q[1] - b[1], q[2] - b[2], n[0], n[1], n[2])
        flat = stored_a.get(kname) if kname else None
        if flat and a_map:
            # where the offsets are the file's, so are the normals (Blender
            # computes the normals of a moved mesh slightly differently)
            st = {}
            for i in range(0, len(flat) - 6, 7):
                t = a_map.get(flat[i])
                if t is not None:
                    st[t] = tuple(flat[i + 1:i + 7])
            mapped = set(a_map.values())
            for t, line in st.items():
                cur = out.get(t)
                if (cur[:3] if cur else (0, 0, 0)) == line[:3]:
                    out[t] = line
            for t in list(out):
                if t in mapped and t not in st and out[t][:3] == (0, 0, 0):
                    del out[t]
            # the file's order first
            out = {**{t: out[t] for t in st if t in out}, **{t: out[t] for t in sorted(out) if t not in st}}
            if st and set(out) == set(st) and all(out[t] == st[t] for t in st):
                file_frames.add(kname)
        # a frame that moves anything lists EVERY vertex (still ones with 0 offset), as
        # the game's own files do: with only the moved vertices the editor showed the
        # model's rest pose for a moment when an animation started (gate, 2026-12)
        if out and kname not in file_frames:
            for vi in range(len(verts)):
                if vi + 1 not in out:
                    n = fn.get(vi, verts[vi][1])
                    out[vi + 1] = (0, 0, 0, n[0], n[1], n[2])
            out = dict(sorted(out.items()))
        return out

    keys = []
    anim_count = 0
    if marker_plan:
        moved = False
        tmp = []
        # frames that are shape keys of their own came from a file (import makes
        # one per v3o keyframe): never merged, even when they hold one pose
        frame_keys = set()
        for o in objs:
            sk = getattr(o.ob.data, "shape_keys", None) if getattr(o.ob, "type", "") == 'MESH' else None
            if sk is not None:
                frame_keys.update(v3o_anim._SUFFIX.sub("", kb.name) for kb in sk.key_blocks)
        for anim_name, mkeys in marker_plan:
            group = []
            for n, (fr, ms, kname) in enumerate(mkeys):
                offs = a_lines(fr, kname)
                moved = moved or bool(offs)
                group.append((kname or ("%s%d" % (anim_name, n)), ms, offs))
            # a hold (every frame the same pose, e.g. "closed" / "opened") is one
            # frame of HOLD_MS, as in the game's own files (gate12.v3o: closed0, 1)
            if (len(group) > 1 and not any(g[0] in stored_a or g[0] in frame_keys for g in group)
                    and all(g[2] == group[0][2] for g in group[1:])):
                group = [(group[0][0], v3o_anim.HOLD_MS, group[0][2])]
            tmp.extend(group)
        # also when nothing moves: the frames keep their names and times (a
        # one-frame animation of a still part, e.g. crane02.v3o rope0)
        keys = tmp
        anim_count = len(marker_plan)
    if (EXPORT_MARKER_ANIMS and arm is None and not keys
            and not (EXPORT_ANIMATION or EXPORT_ANIMATION_REVERSE)):
        timing = v3o_anim.timing_plan(scene)
        for name, total in timing:
            keys.append(("%s0" % name, max(0, int(total) - 1), {}))
            keys.append(("%s1" % name, 1, {}))
        anim_count = len(timing)
    if EXPORT_ANIMATION and frame_pos:
        frames = scene_frames
        last = len(frames)
        for i, fr in enumerate(frames):
            offs = a_lines(fr) if fr != 1 else {}
            # a negative Frame Step can shorten the frames, not reverse time
            keys.append(("%s%d" % (EXPORT_FNAME, i), max(0, EXPORT_FRAME_TIME + i * EXPORT_FRAME_STEP), offs))
            if EXPORT_END_STATE_ANIM and fr >= last:
                keys.append(("%sed0" % EXPORT_FNAME, EXPORT_FRAME_TIME, offs))
        anim_count += 1
        if EXPORT_END_STATE_ANIM and any(fr >= last for fr in frames):
            anim_count += 1
    if EXPORT_ANIMATION_REVERSE and frame_pos:
        frames = scene_frames
        total = len(frames)
        for i, fr in enumerate(reversed(frames)):
            offs = a_lines(fr) if fr != 1 else {}
            keys.append(("%s%d" % (EXPORT_RNAME, i), max(0, EXPORT_FRAME_TIME + (total - i) * EXPORT_FRAME_STEP), offs))
        if EXPORT_END_STATE_ANIM:
            keys.append(("%sd0" % EXPORT_RNAME, EXPORT_FRAME_TIME, {}))
        anim_count += 2 if EXPORT_END_STATE_ANIM else 1
    model.keys = keys
    model.values['NUMMUSCLEANIMS'] = anim_count
    if anim_count and keys:
        model.flags = ['MUSCLE', 'MUSCLE_USE_NORMALS'] + model.flags

    # -- write ---------------------------------------------------------------
    model.bounds = _kept_bounds(objs, world, arm is None or sk.kept_bind)
    if len(objs) == 1 and objs[0].header:
        try:
            h = json.loads(objs[0].header)
            model.vnum = str(h.get("vnum", model.vnum))
            model.num_lines = bool(h.get("nums", True))
            # flags the file had on top (one game person carries MUSCLE tags)
            old = [f for f in h.get("flags", [])]
            if set(model.flags) <= set(old) and all(f in model.flags or f.startswith("MUSCLE") for f in old):
                model.flags = old
        except ValueError:
            pass
    text = v3ofile.write(model, points=world)
    with open(filepath, "w", encoding="latin-1", errors="replace", newline="") as f:
        f.write(text)
    io_utils.path_reference_copy(copy_set)
    if vmo_out is not None:
        vpath = os.path.splitext(filepath)[0] + ".vmo"
        found = skeleton.find_vmo(filepath)
        if found:
            vpath = found
        data = vmo_out.to_bytes()
        old = None
        if os.path.isfile(vpath):
            with open(vpath, 'rb') as f:
                old = f.read()
            if old != data and not os.path.isfile(vpath + ".bak"):
                shutil.copyfile(vpath, vpath + ".bak")
        if old != data:
            with open(vpath, 'wb') as f:
                f.write(data)
        report('INFO', "%s: %d vertices, %d bones, %d blend points; %s %s"
               % (os.path.basename(filepath), len(model.verts), len(model.bones), len(model.blend),
                  os.path.basename(vpath), "unchanged" if old == data else "written"))
    return model


def _skin_bbox(sk, world, model, frames_world):
    """VMO bounding box of the posed model (game units / 100, toward zero)."""
    mats = {}
    for n in sk.names:
        mats[n] = frames_world[n] @ sk.inv[n]
    pts = []
    vw = {}
    for bi, b in enumerate(model.bones):
        for v, w in b.weights:
            vw.setdefault(v, []).append((b.name, w / 1024.0))
    for v, lst in vw.items():
        p = Vector(world[v - 1])
        acc = Vector((0, 0, 0))
        for n, w in lst:
            acc += (mats[n] @ p) * w
        pts.append(acc)
    if not pts:
        return (0, 0, 0, 0, 0, 0)
    return tuple(int(min(p[i] for p in pts) / 100.0) for i in range(3)) + \
        tuple(int(max(p[i] for p in pts) / 100.0) for i in range(3))


def _build_vmo(sk, world, model, report, refresh_bbox=False):
    orig = skeleton.original_vmo(sk.info)
    out = vmofile.VMO(orig.magic if orig is not None else b'VMOTC')
    if orig is not None:
        out.version = orig.version
    names = sk.names

    def from_original(a):
        """The original animation for this skeleton (bones in file order)."""
        if [n for n, _m in a.bones] == names and not refresh_bbox:
            return a
        c = vmofile.Animation(a.name, a.frames)
        c.extra, c.bbox, c.ms, c.tail = a.extra, a.bbox, a.ms, a.tail
        for n in names:
            m = a.bone(n)
            c.bones.append((n, m if m is not None else [sk.local[n]] * a.frames))
        if refresh_bbox:
            # the mesh was edited: the posed model's boxes follow it
            mats = dict(c.bones)
            boxes = []
            for f in range(c.frames):
                Wf = {}
                for n in names:
                    L = skeleton.m4(vmofile.to_game(mats[n][f]))
                    p = sk.parent[n]
                    Wf[n] = Wf[p] @ L if p else L
                boxes.append(_skin_bbox(sk, world, model, Wf))
            c.bbox = boxes
        return c

    # bind pose
    bind = vmofile.Animation("BindPose", 1)
    bind.bones = [(n, [sk.local[n]]) for n in names]
    box = _skin_bbox(sk, world, model, sk.world)
    ob = orig.bind if orig is not None else None
    if orig is not None and not orig.has_pose:
        bind = None                 # object .vmo: no separate pose, see below
    elif ob is not None and sk.kept_bind and [n for n, _m in ob.bones] == names:
        bind = vmofile.Animation(ob.name, 1)
        bind.extra, bind.ms, bind.tail, bind.bones = ob.extra, ob.ms, ob.tail, ob.bones
        bind.bbox = ob.bbox if all(abs(a - b) <= 1 for a, b in zip(ob.bbox[0], box)) else [box]
    else:
        bind.bbox = [box]
    if bind is not None:
        out.anims.append(bind)

    # animations: the original ones in their order (edited actions replace
    # them), then new actions
    acts = {name: (act, same) for name, act, same in sk.actions()}
    done = set()
    order = [a.name for a in (orig.anims[1:] if orig.has_pose else orig.anims)] if orig is not None else []
    order += [n for n in acts if n not in order]
    for name in order:
        if name in done:
            continue
        done.add(name)
        oa = orig.anim(name) if orig is not None else None
        act, same = acts.get(name, (None, False))
        if oa is not None and (act is None or (same and sk.kept_bind)):
            out.anims.append(from_original(oa))
            continue
        if act is None:
            continue
        frames = sk.pose_frames(act)
        if not frames:
            continue
        a = vmofile.Animation(name, len(frames))
        a.bones = [(n, [f[1][n] for f in frames]) for n in names]
        scene = sk.scene
        fps = scene.render.fps / (scene.render.fps_base or 1.0)
        ms = []
        for i in range(len(frames) - 1):
            ms.append(max(1, int(round((frames[i + 1][0] - frames[i][0]) * 1000.0 / fps))))
        ms.append(int(act.get("em4_last_ms", 1)))
        a.ms = ms
        a.bbox = [_skin_bbox(sk, world, model, f[2]) for f in frames]
        out.anims.append(a)
    return out


def _check_compatible(sk, report):
    """The game gives every person the animations of Models/Persons/
    adult_anim.vmo - only if the skeleton has its bones ("incompatible bone
    structure" otherwise)."""
    try:
        ref = vmofile.VMO.load(skeleton.BUNDLED_ADULT).bone_names()
    except Exception:
        return
    have = set(sk.names)
    common = [n for n in ref if n in have]
    if len(common) >= len(ref) // 2 and len(common) < len(ref):
        missing = [n for n in ref if n not in have]
        report('WARNING', "The skeleton misses %s of the game's person skeleton - the game's person "
               "animations (adult_anim.vmo) will not play on it" % ", ".join(missing[:6]))


def _write(self, context, filepath,
           EXPORT_APPLY_MODIFIERS,
           EXPORT_SEL_ONLY,
           EXPORT_ANIMATION,
           EXPORT_FNAME,
           EXPORT_RNAME,
           EXPORT_ANIMATION_REVERSE,
           EXPORT_FRAME_TIME,
           EXPORT_FRAME_STEP,
           EXPORT_END_STATE_ANIM,
           EXPORT_GLOBAL_MATRIX,
           EXPORT_CENTER_OBJECTS,
           EXPORT_USE_NAMING,
           EXPORT_USE_ANIMATION_NORMALS,
           EXPORT_PATH_MODE,
           EXPORT_MARKER_ANIMS=True,
           EXPORT_VMO=True,
           EXPORT_SIDES='MATERIAL',
           EXPORT_SHOW_ALPHA=True,
           ):
    alpha_mats = [] if EXPORT_SHOW_ALPHA else None
    with ProgressReport(context.window_manager) as progress:
        base_name, ext = os.path.splitext(filepath)
        depsgraph = context.evaluated_depsgraph_get()
        scene = context.scene
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            try:
                context.view_layer.objects.active = scene.objects[0]
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                self.report({"ERROR"}, "Export failed: No Object found.")
                return {"CANCELLED"}
        orig_frame = scene.frame_current
        prev_selected = [o for o in context.selected_objects]
        prev_active = context.view_layer.objects.active
        Modes = []
        Names = []
        if EXPORT_USE_NAMING:
            objects = []
            for collection in bpy.data.collections:
                prefix = collection.name.split('_', 1)[0]
                if prefix.startswith('EX'):
                    objects.append(list(collection.all_objects))
                    mode = 'd'
                    if prefix.startswith('EXA'):
                        mode = 'a'
                    if prefix.startswith('EXR'):
                        mode = 'r'
                    if prefix.startswith('EXL'):
                        mode = 'l'
                    if prefix.startswith('EXC'):
                        mode = 'c'
                    if prefix.startswith('EXI'):
                        mode = 'i'
                    Modes.append(mode)
                    parts = collection.name.split('_', 1)
                    Names.append(parts[1] if len(parts) > 1 else '')
        else:
            objects = [list(scene.objects)]
        if EXPORT_SEL_ONLY:
            sel = set(context.selected_objects)
            objects = [[ob for ob in obs if ob in sel] for obs in objects]
        visible = set(context.view_layer.objects.values())
        objects = [[ob for ob in obs if ob in visible and ob.visible_get()] for obs in objects]
        objects, lights, helpers = leave_out(objects)
        if lights:
            self.report({'INFO'}, "%d light object(s) left out of the v3o (lights go into the .e4p): %s"
                        % (len(lights), ", ".join(lights[:6]) + (" ..." if len(lights) > 6 else "")))
        if helpers:
            self.report({'INFO'}, "%d Prototype Parts / radiation object(s) left out of the v3o "
                        "(children, doors and wheels are prototypes of their own): %s"
                        % (len(helpers), ", ".join(helpers[:6]) + (" ..." if len(helpers) > 6 else "")))
        for obs in objects:
            for o in obs:
                o.select_set(True)
                if o.type == 'MESH':
                    context.view_layer.objects.active = o
        toggle_edit_mode()
        try:
            failed = _write_all(self, objects, Modes, Names, base_name, ext, depsgraph, scene,
                                progress, alpha_mats, EXPORT_USE_NAMING, EXPORT_CENTER_OBJECTS,
                                EXPORT_ANIMATION, EXPORT_ANIMATION_REVERSE, dict(
                                    EXPORT_APPLY_MODIFIERS=EXPORT_APPLY_MODIFIERS,
                                    EXPORT_FNAME=EXPORT_FNAME,
                                    EXPORT_RNAME=EXPORT_RNAME,
                                    EXPORT_FRAME_TIME=EXPORT_FRAME_TIME,
                                    EXPORT_FRAME_STEP=EXPORT_FRAME_STEP,
                                    EXPORT_END_STATE_ANIM=EXPORT_END_STATE_ANIM,
                                    EXPORT_GLOBAL_MATRIX=EXPORT_GLOBAL_MATRIX,
                                    EXPORT_USE_ANIMATION_NORMALS=EXPORT_USE_ANIMATION_NORMALS,
                                    EXPORT_PATH_MODE=EXPORT_PATH_MODE,
                                    EXPORT_MARKER_ANIMS=EXPORT_MARKER_ANIMS,
                                    EXPORT_VMO=EXPORT_VMO,
                                    EXPORT_SIDES=EXPORT_SIDES))
        finally:
            # the scene as it was: frame, Edit Mode flushed, the selection
            scene.frame_set(orig_frame, subframe=0.0)
            toggle_edit_mode()
            for o in list(context.selected_objects):
                if o not in prev_selected:
                    try:
                        o.select_set(False)
                    except (ReferenceError, RuntimeError):
                        pass
            for o in prev_selected:
                try:
                    o.select_set(True)
                except (ReferenceError, RuntimeError):
                    pass
            try:
                context.view_layer.objects.active = prev_active
            except (ReferenceError, RuntimeError):
                pass
    if failed:
        return {'CANCELLED'}
    # after writing (the meshes are done with): semi-transparent surfaces show
    # their texture's alpha in Blender as they will in the game
    if alpha_mats:
        shown = []
        for mat in dict.fromkeys(alpha_mats):
            if show_texture_alpha(mat, True):
                shown.append(mat.name)
        if shown:
            self.report({'INFO'}, "Texture alpha now shown in Blender on %d semi-transparent "
                        "material(s): %s" % (len(shown), ", ".join(shown[:6])
                                             + (" ..." if len(shown) > 6 else "")))


def _write_all(self, objects, Modes, Names, base_name, ext, depsgraph, scene, progress,
               alpha_mats, EXPORT_USE_NAMING, EXPORT_CENTER_OBJECTS, EXPORT_ANIMATION,
               EXPORT_ANIMATION_REVERSE, kw):
    """Write every file; True if one could not be written (reported)."""
    for index, obs in enumerate(objects):
        if not obs:
            continue
        center = EXPORT_CENTER_OBJECTS
        anim_f, anim_r = EXPORT_ANIMATION, EXPORT_ANIMATION_REVERSE
        path = base_name + ext
        if EXPORT_USE_NAMING:
            if Modes[index] == 'i':
                continue
            anim_f = Modes[index] in ('a', 'l')
            anim_r = Modes[index] in ('r', 'l')
            center = Modes[index] == 'c' or EXPORT_CENTER_OBJECTS
            if Names[index]:
                path = "%s_%s%s" % (base_name, Names[index], ext)
        try:
            write_file(path, obs, depsgraph, scene,
                       EXPORT_ANIMATION=anim_f,
                       EXPORT_ANIMATION_REVERSE=anim_r,
                       EXPORT_CENTER_OBJECTS=center,
                       progress=progress,
                       EXPORT_ALPHA_MATS=alpha_mats,
                       operator=self, **kw)
        except (OSError, ValueError) as exc:
            self.report({'ERROR'}, "Export of %s failed: %s" % (os.path.basename(path), exc))
            return True
        # the meshes now belong to this file (New Prototype in the EM4
        # Prototype Tool fills in the ModelName from it)
        for o in obs:
            if o.type == 'MESH':
                try:
                    o["em4_v3o_file"] = os.path.abspath(path)
                except (TypeError, AttributeError, RuntimeError):
                    pass
    return False


def save(self, context,
         filepath,
         *,
         use_selection=False,
         use_naming=False,
         use_mesh_modifiers=True,
         center_objects=False,
         frame_time=250,
         frame_step=0,
         end_state_anim=True,
         use_animation_forward=False,
         forward_animation_name='open',
         reverse_animation_name='close',
         use_animation_backward=False,
         global_matrix=None,
         use_animation_normals=False,
         path_mode='STRIP',
         use_marker_animations=True,
         write_vmo=True,
         backface_culling='OFF',
         show_alpha=True,
         **_unused,
         ):
    result = _write(self, context, filepath,
                    EXPORT_APPLY_MODIFIERS=use_mesh_modifiers,
                    EXPORT_SEL_ONLY=use_selection,
                    EXPORT_ANIMATION=use_animation_forward,
                    EXPORT_ANIMATION_REVERSE=use_animation_backward,
                    EXPORT_FNAME=forward_animation_name,
                    EXPORT_RNAME=reverse_animation_name,
                    EXPORT_FRAME_STEP=frame_step,
                    EXPORT_FRAME_TIME=frame_time,
                    EXPORT_END_STATE_ANIM=end_state_anim,
                    EXPORT_GLOBAL_MATRIX=global_matrix,
                    EXPORT_CENTER_OBJECTS=center_objects,
                    EXPORT_USE_NAMING=use_naming,
                    EXPORT_USE_ANIMATION_NORMALS=use_animation_normals,
                    EXPORT_PATH_MODE=path_mode,
                    EXPORT_MARKER_ANIMS=use_marker_animations,
                    EXPORT_VMO=write_vmo,
                    EXPORT_SIDES=backface_culling,
                    EXPORT_SHOW_ALPHA=show_alpha,
                    )
    if result is not None:
        return result
    return {'FINISHED'}
