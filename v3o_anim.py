# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
# ##### END GPL LICENSE BLOCK #####

# EM4 v3o importer/exporter by losiii - named v3o vertex animations ("muscle"
# animations) in Blender.
#
# A v3o file stores animations as keyframes:  M, <name><n>, <ms>  followed by
# A lines (vertex offsets from the rest pose). Frames whose name only differs
# in the trailing number form one animation (fly0, fly1, ... = "fly"); <ms> is
# the time the game takes to blend from THAT keyframe to the NEXT one (the last
# keyframe's <ms> is a hold, the game files use 1). Frame 0 is the pose the
# animation starts from. (Checked in game, 2026-12: before this the add-on read
# <ms> as the time to reach the keyframe, which shifted every timing one step.)
#
# In Blender every v3o keyframe is a shape key with the same name. Its value
# is keyed 0 -> 1 -> 0 around its time, so playing the timeline cross-fades
# from keyframe to keyframe exactly like the game blends vertices. A timeline
# marker named like the animation is placed just before its first keyframe:
#
#   marker "fly" at frame s, keyframes at s + (milliseconds * fps / 1000)
#
# The exporter writes one animation per marker: every keyframe time after the
# marker (and before the next marker) becomes one v3o keyframe, its <ms> taken
# from the time since the previous keyframe (the first one: since the marker).
# Its name comes from the shape key that is fully on at that time, so names and
# times survive import -> export unchanged.

import math
import re

import bpy

ZERO_PROP = "em4_zero_ms"
HOLD_MS = 1                             # <ms> of an animation's last frame (a hold)
HOLD_PROP = "em4_hold_ms"               # {animation: <ms> of its last frame} kept at import
_SUFFIX = re.compile(r"\.\d{3,}$")      # Blender's ".001" for duplicate names
_DIGITS = re.compile(r"\d+$")


def base_name(name):
    """'fly12' -> 'fly'; 'start99.001' -> 'start'."""
    return _DIGITS.sub("", _SUFFIX.sub("", name))


def fps_of(scene):
    return scene.render.fps / (scene.render.fps_base or 1.0)


# ---------------------------------------------------------------------------
# Animation data access (Blender 4.4+ slotted actions and older versions)
# ---------------------------------------------------------------------------

def fcurves_of(id_data):
    ad = getattr(id_data, "animation_data", None)
    if ad is None or ad.action is None:
        return []
    act = ad.action
    try:
        from bpy_extras.anim_utils import action_get_channelbag_for_slot
    except ImportError:
        return list(getattr(act, "fcurves", []))
    slot = getattr(ad, "action_slot", None)
    if slot is None:
        return list(getattr(act, "fcurves", []))
    cb = action_get_channelbag_for_slot(act, slot)
    return list(cb.fcurves) if cb is not None else []


def _animated_ids(obj):
    """Everything whose keyframes can move this object's vertices."""
    ids = []
    o = obj
    while o is not None:
        ids.append(o)
        if o.type == 'MESH' and o.data is not None:
            ids.append(o.data)
            if o.data.shape_keys is not None:
                ids.append(o.data.shape_keys)
        for m in getattr(o, "modifiers", []):
            arm = getattr(m, "object", None)
            if m.type == 'ARMATURE' and arm is not None:
                ids.append(arm)
        o = o.parent
    return ids


def is_animated(obj):
    """True if keyframes or drivers can move this object's vertices."""
    for id_data in _animated_ids(obj):
        ad = getattr(id_data, "animation_data", None)
        if ad is None:
            continue
        if fcurves_of(id_data) or len(ad.drivers) or len(ad.nla_tracks):
            return True
    return False


# ---------------------------------------------------------------------------
# Export: which keyframes to write
# ---------------------------------------------------------------------------

def export_plan(scene, objects):
    """[(animation name, [(frame, ms, keyframe name or None), ...]), ...] for
    the timeline markers, from the keyframes of the exported objects. Empty
    when there are no markers or no keyframes after them."""
    markers = sorted(scene.timeline_markers, key=lambda m: m.frame)
    if not markers:
        return []
    times = set()
    shape_curves = []           # (fcurve, key block name)
    seen = set()
    for obj in objects:
        for id_data in _animated_ids(obj):
            if id_data.as_pointer() in seen:
                continue
            seen.add(id_data.as_pointer())
            for fc in fcurves_of(id_data):
                for kp in fc.keyframe_points:
                    times.add(round(kp.co.x, 4))
                if isinstance(id_data, bpy.types.Key):
                    m = re.match(r'key_blocks\["(.+)"\]\.value$', fc.data_path)
                    if m:
                        shape_curves.append((fc, m.group(1).replace('\\"', '"')))
    times = sorted(times)
    fps = fps_of(scene)
    # keyframes the file gave 0 ms (still0 of the helicopters): the timeline
    # needs at least one millisecond, the file gets its 0 back
    zero = set()
    holds = {}
    for obj in objects:
        zero.update(obj.get(ZERO_PROP, ()) if hasattr(obj, "get") else ())
        h = obj.get(HOLD_PROP) if hasattr(obj, "get") else None
        if h is not None:
            holds.update({k: int(v) for k, v in h.items()})
    plan = []
    for i, mk in enumerate(markers):
        s = mk.frame
        e = markers[i + 1].frame if i + 1 < len(markers) else math.inf
        keys = [t for t in times if s + 1e-4 < t < e - 1e-4]
        if not keys and not any(abs(t - s) <= 1e-4 for t in times):
            continue
        # frame 0 = the pose at the marker (where the animation starts), then
        # every keyframe after it; <ms> of a frame = time to the next frame,
        # the last frame holds HOLD_MS. Names are always <marker><n> (the game
        # groups frames by name + number).
        pts = [float(s)] + keys
        out = []
        for n, t in enumerate(pts):
            kname = _key_name(shape_curves, t, mk.name)
            if n + 1 < len(pts):
                a = int(round((t - s) * 1000.0 / fps))
                b = int(round((pts[n + 1] - s) * 1000.0 / fps))
                dur = max(1, b - a)
                if dur == 1 and kname is not None and kname in zero:
                    dur = 0
            else:
                dur = holds.get(mk.name, HOLD_MS)     # an imported animation keeps its own
            # the file's own name when the frame has one with a number (also
            # liftcarebox020 of carebox01.v3o), else <marker><n>
            if kname is None or not _DIGITS.search(kname):
                kname = "%s%d" % (mk.name, n)
            out.append((t, dur, kname))
        plan.append((mk.name, out))
    return plan


def timing_plan(scene):
    """[(animation name, total ms)] of the scene's marker animations, taken
    from the keyframes of all objects in the scene. Used for models that do
    not move themselves but must carry the animation names and lengths, like
    the game's helicopter bodies (rhc.v3o: still/start/fly/stop without any
    vertex movement; the engine plays the vehicle's animation and its child
    objects - the rotor - play theirs alongside)."""
    plan = export_plan(scene, list(scene.objects))
    return [(name, sum(ms for _fr, ms, _kn in keys[:-1])) for name, keys in plan]


def timing_lines(timing):
    """M lines like the game's helicopter bodies: <name>0 lasting the
    animation, <name>1 one more millisecond (still0 0 / still1 1)."""
    out = []
    for name, total in timing:
        first = max(0, int(total) - 1)
        out.append("\nM, %s0, %d" % (name, first))
        out.append("\nM, %s1, 1" % name)
    return out


def _key_name(shape_curves, frame, anim_name):
    """Name of the shape key that is fully on at this frame (its exact v3o
    name), if it belongs to this animation."""
    on = [name for fc, name in shape_curves if fc.evaluate(frame) >= 0.999]
    if len(on) == 1:
        name = _SUFFIX.sub("", on[0])
        if base_name(name).lower() == anim_name.lower():
            return name
    return None


def set_frame(scene, frame):
    whole = math.floor(frame)
    scene.frame_set(int(whole), subframe=float(frame - whole))


# ---------------------------------------------------------------------------
# Building: shape keys + keyframes + markers
# ---------------------------------------------------------------------------

def group_keyframes(records):
    """[(name, ms), ...] in file order -> [(animation name, [index, ...])]:
    neighbours whose names only differ in the number form one animation."""
    groups = []
    for i, (name, _ms) in enumerate(records):
        b = base_name(name)
        if groups and groups[-1][0].lower() == b.lower():
            groups[-1][1].append(i)
        else:
            groups.append([b, [i]])
    return [(g[0], g[1]) for g in groups]


def clear(obj, scene, animation_names):
    """Remove shape keys, their keyframes and the markers of these animations."""
    names = {n.lower() for n in animation_names}
    key = obj.data.shape_keys if obj.type == 'MESH' else None
    if key is not None:
        drop = [kb for kb in key.key_blocks[1:] if base_name(kb.name).lower() in names]
        for fc in fcurves_of(key):
            m = re.match(r'key_blocks\["(.+)"\]\.value$', fc.data_path)
            if m and base_name(m.group(1)).lower() in names:
                fc.keyframe_points.clear()
        for kb in drop:
            obj.shape_key_remove(kb)
        key = obj.data.shape_keys
        if key is not None and len(key.key_blocks) == 1:
            obj.shape_key_clear()
    for mk in list(scene.timeline_markers):
        if mk.name.lower() in names:
            scene.timeline_markers.remove(mk)


def build(obj, scene, animations, start_frame=2):
    """animations: [(animation name, [(keyframe name, ms, coords), ...]), ...]
    coords: flat list (x, y, z per vertex, mesh space) or None for the rest
    pose. Returns the last frame used."""
    fps = fps_of(scene)
    me = obj.data
    if me.shape_keys is None:
        obj.shape_key_add(name="Basis", from_mix=False)
    root = bpy.context.preferences
    was_dirty = getattr(root, "is_dirty", None)
    prefs = root.edit
    old_interp = prefs.keyframe_new_interpolation_type
    old_needed = getattr(prefs, "use_keyframe_insert_needed", False)
    prefs.keyframe_new_interpolation_type = 'LINEAR'
    if hasattr(prefs, "use_keyframe_insert_needed"):
        prefs.use_keyframe_insert_needed = False
    try:
        # lay out the frames first
        # frame 0 sits on the marker; <ms> of a frame is the time to the next
        # one (the last frame's <ms> is a hold and takes no timeline time)
        layout = []
        s = int(start_frame)
        for anim_name, keys in animations:
            frames = []
            total = 0
            for _n, ms, _c in keys:
                frames.append(s + total * fps / 1000.0)
                total += max(1, int(ms))
            layout.append((anim_name, s, keys, frames))
            s = int(math.floor(frames[-1])) + 2 if frames else s + 1
        for gi, (anim_name, s, keys, frames) in enumerate(layout):
            scene.timeline_markers.new(anim_name, frame=s)
            next_s = layout[gi + 1][1] if gi + 1 < len(layout) else None
            for i, (kname, _ms, coords) in enumerate(keys):
                kb = obj.shape_key_add(name=kname, from_mix=False)
                if coords is not None:
                    kb.data.foreach_set("co", coords)
                f = frames[i]
                if i > 0:
                    before = frames[i - 1]
                elif gi > 0 and layout[gi - 1][3]:
                    before = layout[gi - 1][3][-1]     # a time the plan already has
                else:
                    before = s - 1                     # before the first marker
                after = frames[i + 1] if i + 1 < len(frames) else next_s
                kb.value = 0.0
                kb.keyframe_insert("value", frame=before)
                kb.value = 1.0
                kb.keyframe_insert("value", frame=f)
                if after is not None:
                    kb.value = 0.0
                    kb.keyframe_insert("value", frame=after)
                kb.value = 0.0
        # force LINEAR: Blender 5.x ignores keyframe_new_interpolation_type for keyframes
        # inserted from Python, so they came out Bezier. The game blends linearly.
        added = {kname for _a, keys in animations for kname, _ms, _c in keys}
        for fc in fcurves_of(me.shape_keys):
            m = re.match(r'key_blocks\["(.+)"\]\.value$', fc.data_path)
            if m and _SUFFIX.sub("", m.group(1).replace('\\"', '"')) in added:	# also "open0.001" 
                for kp in fc.keyframe_points:
                    kp.interpolation = 'LINEAR'
                fc.update()
        zero = [kname for _a, keys in animations for kname, ms, _c in keys if int(ms) <= 0]
        holds = {a: int(keys[-1][1]) for a, keys in animations if keys}
        if holds:
            obj[HOLD_PROP] = holds
        if zero:
            obj[ZERO_PROP] = zero
        last = layout[-1][3][-1] if layout and layout[-1][3] else start_frame
    finally:
        prefs.keyframe_new_interpolation_type = old_interp
        if hasattr(prefs, "use_keyframe_insert_needed"):
            prefs.use_keyframe_insert_needed = old_needed
        # the preferences are as they were: they need no saving
        if was_dirty is False:
            try:
                root.is_dirty = False
            except (AttributeError, TypeError):
                pass
    me.update()
    if scene.frame_end < math.ceil(last) + 1:
        scene.frame_end = int(math.ceil(last)) + 1
    return last
