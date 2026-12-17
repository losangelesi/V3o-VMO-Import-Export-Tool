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

# ##### BEGIN GENERAL INFORMATION #####
#
# EM4 v3o importer/exporter by losiii - import / export of Emergency 4 .v3o models
# and .vmo skeletons in Blender. Maintained and supported by losiii. A Blender
# extension from 1.3 on: name, version and licence are in blender_manifest.toml.
#
# Published under the GNU General Public License version 2 (see License.txt).
# It is a derived work of earlier GPL v2 code: the io_scene_v3o add-on
# (Antiphon), the v3o script for Blender 2.7 (MedicalByte) and Blender's OBJ
# add-on (Campbell Barton, Bastien Montagne).
#
# ##### END GENERAL INFORMATION #####

# <pep8-80 compliant>

if "bpy" in locals():
    import importlib
    if "import_v3o" in locals():
        importlib.reload(import_v3o)
    if "export_v3o" in locals():
        importlib.reload(export_v3o)
    for _m in ("v3ofile", "vmofile", "skeleton", "v3o_anim"):
        if _m in locals():
            importlib.reload(locals()[_m])


import bpy
import os
from bpy.props import (
    BoolProperty,
    StringProperty,
    IntProperty,
    CollectionProperty,
    EnumProperty,
)
from bpy_extras.io_utils import (
    ImportHelper,
    ExportHelper,
    orientation_helper,
    path_reference_mode,
    axis_conversion,
)

### IMPORT ###
@orientation_helper(axis_forward='-Y', axis_up='Z')
class ImportV3O(bpy.types.Operator, ImportHelper):
    """Load an Emergency 4 v3o file"""
    bl_idname = "import_scene.v3o"
    bl_label = "Import V3O"
    bl_options = {'PRESET', 'UNDO'}

    filename_ext = ".v3o"

    # Selected files
    files: CollectionProperty(
        type=bpy.types.OperatorFileListElement,
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    directory: StringProperty(
        subtype='DIR_PATH',
        options={'HIDDEN', 'SKIP_SAVE'},
    )

    filter_glob: StringProperty(
        default="*.v3o;*.V3O",
        options={'HIDDEN'},
    )
    inverse_scale: IntProperty(
        name="Scale by 1/",
        description="Blender size = game size x 100 / this (6000: 60 game units per Blender "
                    "unit). Use the same value on export and as the EM4 Prototype Tool's "
                    "Model Scale. Only Blender's size changes - the file keeps its detail",
        min=100, max=100000,
        default=6000,
    )
    use_materials: BoolProperty(
        name="Use Existing Materials",
        description="Do not create a new material, if one exists by the current Name",
        default=True,
    )
    use_shading: BoolProperty(
        name="Import Smoothing",
        description="Try to import smooth faces",
        default=True,
    )
    apply_scale: BoolProperty(
        name="Apply Scaling",
        description="Scaling will be applied",
        default=True,
    )
    merge_vertices: BoolProperty(
        name="Merge Vertices",
        description="Merge vertices at the same place into one (easier editing). Off keeps every "
                    "vertex of the file, so an unchanged model exports exactly as imported",
        default=False,
    )
    import_animations: BoolProperty(
        name="Import Animations",
        description="Keep the model's vertex animations (doors, rotors, ...): one shape key per "
                    "keyframe and a timeline marker per animation. Export writes them back",
        default=True,
    )
    import_bone_animations: BoolProperty(
        name="Person Animations",
        description="Persons and animals: one action per animation of the model's own .vmo "
                    "(e.g. the paramedic's stretcher animations). Export writes them back",
        default=True,
    )
    import_shared_animations: BoolProperty(
        name="Shared Person Animations",
        description="Also load the game's shared person animations (Models/Persons/adult_anim.vmo, "
                    "187 animations: walk, run, ...) as actions to preview them. They are not "
                    "written into the model's .vmo",
        default=False,
    )
    smooth_see_through: BoolProperty(
        name="Smooth See-Through",
        description="When the model has semi-transparent surfaces (glass, light lenses), raise the "
                    "scene's Viewport Samples to 256 (never lowers them), so Material Preview "
                    "shows them smooth instead of grainy. The file is not affected",
        default=True,
    )

    def execute(self, context):
        from . import import_v3o
        from . import export_v3o
        from mathutils import Matrix

        keywords = self.as_keywords(
            ignore=(
                "axis_forward",
                "axis_up",
                "inverse_scale",
                "filter_glob",
                "files",
                "directory",
                "smooth_see_through",
            ),
        )
        # generate inverse axis
        global_matrix = (
            Matrix.Scale(1 / float(self.inverse_scale), 4) @
            axis_conversion(
                to_forward=self.axis_forward,
                to_up=self.axis_up,
            ).to_4x4()
        )
        keywords["global_matrix"] = global_matrix
        if bpy.data.is_saved and context.preferences.filepaths.use_relative_paths:
            keywords["relpath"] = os.path.dirname(bpy.data.filepath)

        # collect the selected files (falls back to filepath, e.g. when run from a script)
        folder = self.directory or os.path.dirname(self.filepath)
        paths = [os.path.join(folder, f.name) for f in self.files if f.name]
        if not paths:
            paths = [self.filepath]
        done = 0
        before = set(bpy.data.objects)
        for path in paths:
            keywords['filepath'] = path
            try:
                if 'FINISHED' in import_v3o.load(self, context, **keywords):
                    done += 1
            except Exception as e:
                # one bad file does not stop the others (a damaged file can
                # raise anything the parser meets: IndexError, struct.error...)
                import traceback
                print("v3o import failed:", path)
                traceback.print_exc()
                self.report({'ERROR'}, "Import failed: %s (%s)" % (os.path.basename(path), e))
        if done and self.smooth_see_through:
            mats = {s.material for o in bpy.data.objects if o not in before and o.type == 'MESH'
                    for s in o.material_slots if s.material is not None}
            if any(export_v3o.shows_see_through(m) for m in mats):
                old = export_v3o.smooth_see_through(context.scene)
                if old is not None:
                    self.report({'INFO'}, "Viewport Samples %d -> %d: semi-transparent surfaces "
                                "(glass, lenses) look smooth in Material Preview, not grainy"
                                % (old, context.scene.eevee.taa_samples))
        return {'FINISHED'} if done else {'CANCELLED'}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False  # No animation.

        header, body = layout.panel("V3O_import_options", default_closed=False)
        header.label(text="Options")
        if body:
            body.prop(self, 'inverse_scale')
            body.prop(self, 'apply_scale')
            body.prop(self, "axis_forward")
            body.prop(self, "axis_up")
            body.prop(self, 'use_materials')
            body.prop(self, 'use_shading')
            body.prop(self, 'merge_vertices')
            body.prop(self, 'import_animations')
            body.prop(self, 'import_bone_animations')
            body.prop(self, 'import_shared_animations')
            body.prop(self, 'smooth_see_through')


### EXPORT ###
@orientation_helper(axis_forward='-Y', axis_up='Z')
class ExportV3O(bpy.types.Operator, ExportHelper):
    """Save an Emergency 4 v3o file"""

    bl_idname = "export_scene.v3o"
    bl_label = 'Export V3O'
    bl_options = {'PRESET'}

    filename_ext = ".v3o"
    filter_glob: StringProperty(
        default="*.v3o",
        options={'HIDDEN'},
    )
    # selection group
    use_selection: BoolProperty(
        name="Selection Only",
        description="Export selected objects only",
        default= False,
    )
    use_naming: BoolProperty(
        name="By Name",
        description="Export by named scene collections. Use the following prefixes: \n 'EX' for default objects \n 'EXA' for animated objects \n 'EXR' for reverse animated objects \n 'EXL' for normal and reverse animated objects \n use [prefix]_[name] to export multiple objects",
        default=False,
    )
    # transformation group
    use_mesh_modifiers: BoolProperty(
        name="Apply Modifiers",
        description="Apply modifiers",
        default=True,
    )
    global_scale: IntProperty(
        name="Scale",
        description="The same value as 'Scale by 1/' on import (6000: 60 game units per "
                    "Blender unit)",
        min=100, max=100000,
        default=6000,
    )
    center_objects: BoolProperty(
        name="Center Objects",
        description="Objects will be moved to the world origin before exporting",
        default=False,
    )
    # animation group
    frame_time: IntProperty(
        name="Frame Time",
        description="Time per animation frame",
        min=0, max=1000000,
        default=250,
    )
    frame_step: IntProperty(
        name= "Frame Step",
        description="The time which should be added to the frame time each frame",
        default = 0
    )
    end_state_anim: BoolProperty(
        name="Add End States",
        description="Should end-state animations be included",
        default=True,
    )
    use_animation_forward: BoolProperty(
        name="Forward Animation",
        description="Write out animations. Has no effect if 'By Name' is checked",
        default=False,
    )
    use_animation_backward: BoolProperty(
        name="Reverse Animation",
        description="Write out reverse animations. Has no effect if 'By Name' is checked",
        default=False,
    )
    use_animation_normals: BoolProperty(
        name="Animation Normals",
        description="Calculate separate normals for all vertices per face. This option might help if normals are not displayed correctly in an animation. Warning: this can increase the model size drastically and is generally not necessary",
        default=False,
    )
    forward_animation_name: StringProperty(
        name="Forward Animation Name",
        default = "open"
    )
    reverse_animation_name: StringProperty(
        name="Reverse Animation Name",
        default="close"
    )
    write_vmo: BoolProperty(
        name="Write Skeleton (.vmo)",
        description="Persons and animals: write the skeleton and its animations as <name>.vmo "
                    "next to the .v3o (an existing one is backed up once as .vmo.bak). Unchanged "
                    "skeletons and animations are written byte for byte as imported",
        default=True,
    )
    backface_culling: EnumProperty(
        name="Backface Culling",
        description="SRF sides field: 0 = backface culling (faces drawn from the front only), "
                    "1 = faces drawn from both sides",
        items=(
            ('MATERIAL', "From Material",
             "Each material's own Backface Culling checkbox (Material > Settings): ticked = culling "
             "(0), unticked = both sides (1). Imported materials are set from their file"),
            ('ON', "On for All", "Every surface front side only (0)"),
            ('OFF', "Off for All (Both Sides)", "Every surface drawn from both sides (1)"),
        ),
        default='OFF',
    )
    show_alpha: BoolProperty(
        name="Show Alpha in Blender",
        description="After the export, materials written as semi-transparent (2) get their "
                    "texture's Alpha plugged into the shader, so Blender (Material Preview / "
                    "Rendered) shows them see-through where the texture is clear, as the game "
                    "does. Only the material nodes change, the file is the same either way",
        default=True,
    )
    use_marker_animations: BoolProperty(
        name="Marker Animations",
        description="Write one named animation per timeline marker (e.g. still, start, fly, stop): "
                    "every keyframe after the marker becomes a v3o keyframe with its real timing. "
                    "Imported v3o animations are kept this way. While the scene has markers with "
                    "keyframes after them, Forward/Reverse Animation are not used. Exported models "
                    "that do not move (a helicopter body) get the same animation names and lengths "
                    "as timing only, which the game needs so the child objects (rotor) animate",
        default=True,
    )
    

    # Emergency 4 resolves textures relative to the model, so write only the
    # file name by default instead of a full (machine-specific) path.
    path_mode: EnumProperty(
        name=path_reference_mode.keywords.get("name", "Path Mode"),
        description=path_reference_mode.keywords.get("description", ""),
        items=path_reference_mode.keywords["items"],
        default='STRIP',
    )

    check_extension = True

    def execute(self, context):
        from . import export_v3o

        from mathutils import Matrix
        keywords = self.as_keywords(
            ignore=(
                "axis_forward",
                "axis_up",
                "global_scale",
                "check_existing",
                "filter_glob",
            ),
        )

        global_matrix = (
            Matrix.Scale(self.global_scale, 4) @
            axis_conversion(
                to_forward=self.axis_forward,
                to_up=self.axis_up,
            ).to_4x4()
        )

        keywords["global_matrix"] = global_matrix
        return export_v3o.save(self, context, **keywords)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        header, body = layout.panel("V3O_export_include", default_closed=False)
        header.label(text="Export Settings")
        if body:
            body.prop(self, 'use_selection')
            body.prop(self, 'use_naming')
            body.label(text="Lights (EXI collections) are left out", icon='LIGHT')
            body.label(text="Prototype Parts and radiation planes too", icon='OBJECT_DATA')

        header, body = layout.panel("V3O_export_transform", default_closed=False)
        header.label(text="Transform")
        if body:
            body.prop(self, 'center_objects')
            body.prop(self, 'use_mesh_modifiers')
            body.separator()
            body.prop(self, 'global_scale')
            body.prop(self, 'path_mode')
            body.prop(self, 'axis_forward')
            body.prop(self, 'axis_up')

        header, body = layout.panel("V3O_export_surfaces", default_closed=False)
        header.label(text="Surfaces")
        if body:
            body.prop(self, 'backface_culling')
            body.prop(self, 'show_alpha')
            body.label(text="Transparency: Material > EM4 Surface", icon='MATERIAL')

        header, body = layout.panel("V3O_export_animation", default_closed=False)
        header.label(text="Animation")
        if body:
            body.prop(self, 'use_marker_animations')
            markers = len(context.scene.timeline_markers)
            if self.use_marker_animations and markers:
                body.label(text="%d markers: named animations are written" % markers, icon='MARKER_HLT')
                body.label(text="Models that do not move get them as timing only")
                if not self.use_selection:
                    body.label(text="Selection Only is off: the whole scene goes in", icon='ERROR')
            body.separator()
            body.prop(self, 'frame_time')
            body.prop(self, 'frame_step')
            body.separator()
            body.prop(self, 'forward_animation_name')
            body.prop(self, 'reverse_animation_name')
            body.separator()
            body.prop(self, 'end_state_anim')
            body.separator()
            body.label(text="For Export NOT 'By Name':")
            body.prop(self, 'use_animation_forward')
            body.prop(self, 'use_animation_backward')
            body.separator()
            body.prop(self, 'use_animation_normals')

        header, body = layout.panel("V3O_export_persons", default_closed=False)
        header.label(text="Persons & Animals")
        if body:
            body.prop(self, 'write_vmo')
            body.label(text="Meshes with an Armature modifier are written", icon='ARMATURE_DATA')
            body.label(text="in the rest pose with their bones")


def menu_func_import(self, context):
    self.layout.operator(ImportV3O.bl_idname, text="Emergency4 (.v3o)")

def menu_func_export(self, context):
    self.layout.operator(ExportV3O.bl_idname, text="Emergency4 (.v3o)")


class MATERIAL_PT_em4_surface(bpy.types.Panel):
    """What the material's SRF line in a v3o will say"""
    bl_label = "EM4 Surface"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return context.material is not None

    def draw(self, context):
        from . import export_v3o
        mat = context.material
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(mat, "em4_transparency")
        layout.prop(mat, "use_backface_culling", text="Backface Culling")
        stored_t, stored_s = export_v3o.stored_srf(mat)
        t = export_v3o.srf_transparency(mat, stored_t)
        sd = export_v3o.srf_sides(mat, 'MATERIAL', stored_s)
        col = layout.column(align=True)
        col.label(text="Writes transparency %s (%s)" % (t, {'2': "semi-transparent", '0': "opaque"}.get(t, "as imported")))
        col.label(text="and sides %s (%s)" % (sd, "both sides" if sd == '1' else "backface culling"))
        shown = export_v3o.texture_alpha_shown(mat)
        if t == '2' and shown is False:
            col = layout.column(align=True)
            col.alert = True
            col.label(text="Clear in game, but Blender draws it solid", icon='ERROR')
            layout.operator("material.em4_show_alpha", icon='TEXTURE').all_materials = False
        elif t == '2' and shown:
            layout.label(text="Texture alpha shown see-through", icon='CHECKMARK')
            if export_v3o.see_through_grainy(context.scene):
                col = layout.column(align=True)
                col.label(text="Grainy in Material Preview: Viewport Samples %d"
                          % context.scene.eevee.taa_samples, icon='INFO')
                col.operator("material.em4_smooth_see_through", icon='SHADING_RENDERED')
        elif t == '0' and shown:
            layout.label(text="Blender shows alpha, the game will not", icon='INFO')
        elif t == '0' and stored_t is None and mat.em4_transparency == 'AUTO':
            # made in Blender: hint when its texture has clear parts (never
            # decided by the texture alone, see export_v3o.CLEAR_HINT)
            clear, partly = export_v3o.texture_alpha_shares(export_v3o.material_texture_image(mat))
            if clear + partly >= export_v3o.CLEAR_HINT:
                col = layout.column(align=True)
                col.label(text="The texture is %d%% clear (alpha)" % max(1, round(100 * (clear + partly))),
                          icon='INFO')
                col.label(text="Semi-Transparent shows and writes it see-through")
        layout.operator("material.em4_show_alpha", text="Show Alpha on All Semi-Transparent",
                        icon='MATERIAL').all_materials = True


class MATERIAL_OT_em4_show_alpha(bpy.types.Operator):
    """Plug the texture's Alpha into the shader so Blender shows the surface see-through where the texture is clear, as the game does with transparency 2 (Material Preview / Rendered view)"""
    bl_idname = "material.em4_show_alpha"
    bl_label = "Show Texture Alpha"
    bl_options = {'REGISTER', 'UNDO'}

    all_materials: BoolProperty(
        name="All Materials", default=False,
        description="Every material that is written semi-transparent (2), not just this one")

    def execute(self, context):
        from . import export_v3o
        if self.all_materials:
            mats = [m for m in bpy.data.materials if m.library is None]
        else:
            mats = [context.material] if getattr(context, "material", None) else []
        done = [m.name for m in mats
                if export_v3o.game_transparency(m) == '2' and export_v3o.show_texture_alpha(m, True)]
        if done:
            self.report({'INFO'}, "Texture alpha shown on %d material(s): %s" % (
                len(done), ", ".join(done[:6]) + (" ..." if len(done) > 6 else "")))
        else:
            self.report({'INFO'}, "Nothing to change (no semi-transparent material with a "
                                  "texture and an unplugged Alpha)")
        return {'FINISHED'}


class MATERIAL_OT_em4_smooth_see_through(bpy.types.Operator):
    """Raise the scene's Viewport Samples to 256 (never lowers them): Material Preview draws each see-through texel solid or clear per sample, and too few samples leave glass and light lenses grainy"""
    bl_idname = "material.em4_smooth_see_through"
    bl_label = "Smooth See-Through"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import export_v3o
        old = export_v3o.smooth_see_through(context.scene)
        if old is None:
            self.report({'INFO'}, "Viewport Samples already %d" % context.scene.eevee.taa_samples)
        else:
            self.report({'INFO'}, "Viewport Samples %d -> %d" % (old, context.scene.eevee.taa_samples))
        return {'FINISHED'}


def _transparency_update(mat, context):
    """Changing EM4 Transparency changes what Blender shows: Semi-Transparent
    plugs the texture's Alpha in, Opaque takes it out again (Auto: as the
    file it was imported from, else the nodes are left as they are)."""
    from . import export_v3o
    mode = mat.em4_transparency
    if mode == 'SEMI':
        export_v3o.show_texture_alpha(mat, True)
    elif mode == 'OPAQUE':
        export_v3o.show_texture_alpha(mat, False)
    else:
        stored = export_v3o.stored_srf(mat)[0]
        if stored in ('0', '2'):
            export_v3o.show_texture_alpha(mat, stored == '2')


TRANSPARENCY_ITEMS = (
    ('AUTO', "Auto",
     "Imported materials keep the value of their file; others are semi-transparent (2) when the "
     "texture's alpha is plugged into the shader's Alpha (or Alpha < 1 / Blended), else opaque (0)"),
    ('OPAQUE', "Opaque (0)", "SRF transparency 0: the texture's alpha is ignored (Blender stops "
     "showing it too)"),
    ('SEMI', "Semi-Transparent (2)", "SRF transparency 2: the texture's alpha makes the surface "
     "(semi-)transparent - glass, lights, fences. Blender shows it see-through too (the texture's "
     "Alpha is plugged into the shader)"),
)


classes = (
    ImportV3O,
    ExportV3O,
    MATERIAL_OT_em4_show_alpha,
    MATERIAL_OT_em4_smooth_see_through,
    MATERIAL_PT_em4_surface,
)


# the older versions, installed as legacy add-ons: EM4 v3o importer/exporter
# 1.0 - 1.2 and EM4 V3O Importer 2.x (both em4v3oimporter). They register the
# same menu entries, tools and material setting, so only one may run
_OLD_MODULES = ("em4v3oimporter",)


def old_versions_enabled():
    addons = bpy.context.preferences.addons
    return [m for m in _OLD_MODULES if m != __package__ and m in addons]


def register():
    old = old_versions_enabled()
    if old:
        raise RuntimeError(
            "EM4 v3o importer/exporter: disable the older version first - the add-on "
            "'EM4 v3o importer/exporter' 1.2 or older (module %s) in Preferences > Add-ons, "
            "then enable this one again. Both use the same menu entries and settings, so they "
            "cannot run together; your .blend files keep their materials' settings"
            % ", ".join(old))
    if "io_scene_v3o" in bpy.context.preferences.addons:
        print("EM4 v3o importer/exporter: the old 'Emergency4 (.v3o)' add-on is enabled - "
              "disable it, both use the same menu entries")
    bpy.types.Material.em4_transparency = EnumProperty(
        name="EM4 Transparency",
        description="Transparency field of the material's SRF line in a v3o",
        items=TRANSPARENCY_ITEMS,
        default='AUTO',
        update=_transparency_update,
    )
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Material.em4_transparency


if __name__ == "__main__":
    register()
