 ##### BEGIN GPL LICENSE BLOCK #####

  This program is free software; you can redistribute it and/or
  modify it under the terms of the GNU General Public License
  as published by the Free Software Foundation; either version 2
  of the License, or (at your option) any later version.

  This program is distributed in the hope that it will be useful,
  but WITHOUT ANY WARRANTY; without even the implied warranty of
  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
  GNU General Public License for more details.

  You should have received a copy of the GNU General Public License
  along with this program; if not, write to the Free Software Foundation,
  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.

 ##### END GPL LICENSE BLOCK #####

 ##### GENERAL INFORMATION #####

  EM4 v3o importer/exporter 1.5 by losiii - import and export of Emergency 4
  models (.v3o) in Blender, including persons and animals with their skeleton
  and animations (.vmo). Formerly called EM4 V3O Importer (up to 2.4). A
  Blender extension from 1.3 on.

  Author, maintainer and support: losiii.

  Published under the GNU General Public License version 2 (see License.txt).
  It is a derived work of earlier GPL v2 code, released with the original
  author's agreement: the io_scene_v3o add-on (Antiphon), the v3o script for
  Blender 2.7 (MedicalByte) and Blender's OBJ add-on (Campbell Barton, Bastien
  Montagne). They do not provide support for this add-on.

 ##### END OF GENERAL INFORMATION #####

 ##### INSTALLATION #####

  From 1.3 on the add-on is a Blender extension (Blender 4.2 or newer).

  1. Edit -> Preferences.. -> Add-ons: disable and remove the older versions
     first - EM4 v3o importer/exporter 1.0 - 1.2 and EM4 V3O Importer 2.x
     (module em4v3oimporter) and the old 'Emergency4 (.v3o)' add-on
     (io_scene_v3o). They all use the same menu entries, so only one may be
     enabled; 1.3 refuses to start while EM4 v3o importer/exporter 1.2 or
     older is enabled and says so. Restart Blender after removing them.
  2. Preferences -> Add-ons -> the arrow at the top right -> Install from
     Disk: choose 'EM4_v3o_importer_exporter_1.4.zip' and enable
     'EM4 v3o importer/exporter'. A later version installs over it the
     same way.

  Your .blend files keep their materials' EM4 Surface settings. Import and
  export are under

	File -> Import -> Emergency4 (.v3o)
	File -> Export -> Emergency4 (.v3o)

  Game files are packed: they can be imported straight from the game's Data
  folder, nothing needs unpacking first. A texture that is not next to the
  model is taken from the game's Data\basedata folder, as the game does.

 ##### END OF INSTALLATION #####

 ##### PERSONS AND ANIMALS (.vmo) #####

  A person or animal is two files: the model (name.v3o) and its skeleton with
  animations (name.vmo, next to it). Import reads both:

  - an armature with the exact bind pose of the .vmo, the mesh parented to it
    with an Armature modifier and one vertex group per bone (every bone of a
    vertex, up to 4, with its weight);
  - 'Person Animations': one action per animation of the model's own .vmo
    (e.g. the paramedic's stretcher animations), named <model>|<animation>;
  - 'Shared Person Animations' (off by default): the game's shared person
    animations (Models/Persons/adult_anim.vmo: walk, run, ...) as actions to
    preview them. They are never written into the model's .vmo.

  Export writes name.v3o and, with 'Write Skeleton (.vmo)', name.vmo next to it
  (an existing .vmo is backed up once as .vmo.bak):

  - the mesh is written in the rest pose, whatever pose the armature is in;
  - unchanged skeletons and animations are written byte for byte as imported;
    an edited action is written from its keyframes, a new action is added;
  - the game gives every person the animations of adult_anim.vmo only if its
    skeleton has the same bones; export warns when bones are missing.

  Persons are never merged on import ('Merge Vertices' is ignored for them):
  the vertices at a seam belong to different bones.

 ##### END OF PERSONS AND ANIMALS #####

 ##### EXPORT OPTIONS #####

 'Selection Only'	:	Only the selected objects will be included in the export

 Lights				:	Lights are never written into the v3o: objects in collections
						whose name starts with 'EXI' and lights of the EM4 Prototype Tool
						add-on (Light Settings enabled) are left out, whatever the options.
						They belong in the prototype (.e4p).

 'By Name'			:	This option can be used to export multiple objects at once.
						Every group of blender objects that is intended to be included
						into one v3o file, should be grouped into one collection.
						The collection should be named in the following fashion:

							[prefix]_[sufix]

						[suffix] is the file name extension to be used for this v3o file.
						[prefix] indicates the type of this object. The following prefixes
						can be used:

						EX 		For an object without animation.
						EXA		For an animated object, the animation name will be 'open'.
						EXR		For an animated object, the animation will be reversed
								and named 'close'.
						EXL		For an animated object, with forward and reverse animation.
								The animations will be named 'open' and 'close' respectively.
						EXC		For an object, whoose origin should be moved to the center of the v3o file

						Example: Consider the following Blender scene order, [C] stands for
						collection, [O] for object:

						[C] EX
							[O] Front
							[O] Back
						[C] EXL_door01
							[O] DoorFrontLeft
						[C] EXL_door02
							[O] DoorFrontRight

						If this scene is exported 'By Name' to 'truck.v3o', the following files
						will be created:

						- truck.v3o containing the objects 'Front' and 'Back' without animations
						- truck_door01.v3o containing the object 'DoorFontLeft' with two animations
						- truck_door02.v3o containing the object 'DoorFrontRight' with two animations

 'Center Objects'	:	This will move the objects to the center of the v3o file. Only usefull if
						single objects are exported or all objects share their origin.

 'Apply Modifiers'	:	This will apply all modifiers before exporting.

 'Scale'			:	The same number as 'Scale by 1/' on import (6000 is the usual one).
						100 - 100000.

 'Path Mode'		:	This determines the way the reference to the texture is treated in the v3o file.
						The options are as follows:

						Auto		Uses relative paths for files which are in a subdirectory of the
									exported location, absolute for any directories outside that.
						Absolute	Uses full paths.
						Relative	Uses relative paths in every case.
						Match		Uses relative / absolute paths based on the paths used in Blender.
						Strip Path	Only write the filename and omit the path component.
						Copy		Copy the file on exporting and reference it with a relative path.

 'Forward'			:	Determines the world forward direction.

 'Up'				:	Determines the world up direction.

 'Frame Time'		:	Determines the time that is used per animation frame.

 'Frame Step'		:	Additional time per frame, negative entries are allowed.

 'Forward Animation Name'	:	Name of the forward animation

 'Reverse Animation Name'	:	Name of the reverse animation

 'Add End States'	:	This will add the end state of animations as seperate animations, named opened
						and closed respectively

 'Forward Animation':	Determines whether a forward animation should be included. This takes no effect
						if 'By Name' is selected.

 'Reverse Animation':	Determines whether a reverse animation should be included. This takes no effect
						if 'By Name' is selected.

 'Marker Animations':	Writes one named animation per timeline marker (still, start, fly,
						stop, open, ...). The pose at the marker becomes the first v3o
						keyframe (<marker name>0, where the animation starts), then every
						keyframe after the marker (up to the next marker) one more
						(<marker name>1, 2, ...). A keyframe's time in ms is the time the
						game takes to blend from it to the NEXT keyframe; the last one
						holds 1 ms (imported animations keep their own). An animation
						that only holds one pose (closed, opened) is written as a single
						1 ms keyframe. Every keyframe that moves anything lists all
						vertices (still ones with 0 offset), as the game's own files do.
						Put hold animations first, like the game: closed, open, opened,
						close. Animations imported from a v3o are written back this way.
						While the scene has markers with keyframes after them,
						'Forward/Reverse Animation' are not used. Default on.

 'Write Skeleton (.vmo)': Persons and animals: write the skeleton and its animations as
						<name>.vmo next to the .v3o (see PERSONS AND ANIMALS). Default on.

 'Backface Culling'	:	(Surfaces) The sides field of every SRF line:
						'Off for All (Both Sides)' (default): 1 on every surface - no face
						goes missing when seen from behind.
						'From Material': each material's own Backface Culling checkbox -
						ticked = 0 (faces drawn from the front only), unticked = 1 (faces
						drawn from both sides).
						'On for All': 0 on every surface.
						Transparency is set per material, see SURFACES (SRF LINES).

 'Show Alpha in Blender': (Surfaces) After the export, every material written as
						semi-transparent (2) gets its texture's Alpha plugged into the shader,
						so Blender shows it see-through where the texture is clear, as the
						game does (Material Preview / Rendered view). Only the material nodes
						change; the file is the same either way. Default on.

 'Animation Normals':	If normals are distorted in an animated object, this might resolve the problem.
						Warning: This option drasticly increases the number of vertices and is gereally
						not necessary.

 ##### END OF EXPORT OPTIONS #####

 ##### SURFACES (SRF LINES) #####

  Every material becomes one SRF line, e.g.

	SRF, kme_engine, 0, 0, 0, kme_engine.png, 517, 2, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0

  Counted from the name (1), the fields the add-on sets are:
	5	the texture file
	7	transparency: 0 = opaque, 2 = semi-transparent (the texture's alpha is used:
		glass, lights, fences). 1 makes the alpha do nothing.
	12	sides: 0 = backface culling (front side only), 1 = both sides drawn

  Both are in the material's properties under 'EM4 Surface', which also shows what
  will be written:
  - 'EM4 Transparency': Semi-Transparent (2), Opaque (0) or Auto. Auto: an imported
    material keeps the value of its file; any other material is 2 when the texture's
    Alpha is plugged into the shader's Alpha (or Alpha is below 1, or the render
    method is Blended), else 0 (also 2 when the name contains 'tran', as before).
    A material whose texture has alpha but no Alpha link needs Semi-Transparent.
    Setting Semi-Transparent plugs the texture's Alpha into the shader, so Blender
    shows the surface see-through where the texture is clear (e.g. light bar
    lenses: the lamps inside show through, as in the game); Opaque unplugs it.
    The panel warns when a surface is clear in the game but solid in Blender, and
    'Show Alpha on All Semi-Transparent' fixes every such material at once.
    A material made in Blender (not imported) whose texture has clear parts is
    written opaque until it is set Semi-Transparent; the panel says how much of
    the texture is clear. It is not switched by the texture alone: many game
    textures of opaque surfaces have clear alpha that means something else
    (the police and ambulance persons' textures are 93-97% clear).
  - See-through in Blender: Material Preview and Rendered view draw each clear
    texel solid or see-through per sample and average the samples, so with
    Blender's 16 Viewport Samples a part-clear lens (e.g. a light bar at 42%)
    looks grainy. 'Smooth See-Through' (EM4 Surface panel, and the import
    option of the same name) raises the scene's Viewport Samples to 256, which
    is smooth; it never lowers them. Solid view draws fully clear texels clear
    but part-clear ones solid (a Blender limit): use Material Preview.
  - 'Backface Culling': Blender's own checkbox (Material > Settings) - ticked = 0,
    unticked = 1. The export option 'Backface Culling' can override it for all.
  Import sets both from the file. The other fields of an imported material are
  written back as they were; a new material gets 0 in all of them.

 ##### END OF SURFACES #####

 ##### IMPORT OPTIONS #####

 'Scale by 1/'		:	Blender size = game size x 100 / this number (6000 = 60 game units per
						Blender unit). Use the same number on export and as the EM4 Prototype
						Tool's Model Scale. 100 - 100000. Only the size in Blender changes:
						the file keeps its detail (1/100 game unit) at any number.

 'Use Existing Materials':	If this is checked, the importer will try to use existing blender materials.
						If unchecked, a new material will always be created.

 'Import Smoothing'	:	Whether Smooth faces should be imported. This is experimental. If results are not
						as expected, please report to losiii.

 'Forward'			:	Determines the world forward direction.

 'Up'				:	Determines the world up direction.

 'Apply Scaling'	:	Whether to apply scaling in blender.

 'Merge Vertices'	:	Merge vertices at the same place into one (easier editing). Off by
						default: off keeps every vertex of the file, so an unchanged model
						exports exactly as it was imported. Ignored for persons.

 'Import Animations':	Keeps the model's vertex animations (rotors, doors, ...). Every v3o
						keyframe becomes a shape key with the same name, keyed 0 -> 1 -> 0
						around its time, and every animation gets a timeline marker. Play the
						timeline to preview them; export with 'Marker Animations' writes the
						same names and times back. Default on.

 'Person Animations'	:	Persons and animals: one action per animation of the model's .vmo.
						Default on.

 'Shared Person Animations': Also load the game's shared person animations
						(adult_anim.vmo) as actions to preview. Default off.

 'Smooth See-Through':	When the model has semi-transparent surfaces (glass, light
						lenses), raise the scene's Viewport Samples to 256 (never lowers
						them), so Material Preview shows them smooth instead of grainy.
						The file is not affected. Default on.

 Textures			:	Looked for next to the model (or at the path the file gives), then
						in the game's Data\basedata folder - the game's own data directory,
						where it finds the textures of many of its models. A texture found
						nowhere is kept as a placeholder, so its name is written back.

 ##### END OF IMPORT OPTIONS #####

 ##### EXPORTED AS IMPORTED #####

  An imported model that is exported again without changes (with 'Backface
  Culling' set to 'From Material') gives the same file:
  tested on all 163 game persons with a .vmo and 132 other game models (vehicles,
  rotors, houses, objects): every D, BP, P, SRF, K, BOX/N/CBOX, M and A line is the
  same, and every .vmo is byte for byte the same. To make this possible, import
  keeps what Blender cannot hold itself (as mesh attributes / properties named
  em4_...): the exact normals, the file's vertex numbers and positions, the BP and
  K lines, the last D field, the bounds and the header style. They are only used
  for the parts of a model that are still unchanged; anything edited is written
  from Blender. Deleting these attributes is harmless.

  The last D field (em4_did) links a vertex to another one. When a model's vertex
  count changes, kept links can point past its vertices, which crashes the game
  and the editor: export then writes 0 for that object's links (with a warning).

 ##### END OF EXPORTED AS IMPORTED #####


 ##### CHANGES (2026-12-16, EM4 v3o importer/exporter 1.5) #####

  - Bug fix (crash): a vertex link (the last D field, kept from an imported
    file) that points past the model's vertices is written as 0. Such links
    made the game and the editor crash while loading the model
    (vision71.dll) once an imported model's vertex count had changed.
  - Bug fix (animation timing): the game blends from a keyframe to the NEXT
    one in that keyframe's time (the game's own files: gate12.v3o open0..5,
    the last frame 1 ms). Import and export used to read the time as the
    time taken to REACH a keyframe, which shifted every animation one step
    (e.g. a fast middle and a slow end). Import now puts keyframe 0 on the
    marker; export writes the pose at the marker as keyframe 0, a keyframe's
    time up to the next one, and the last keyframe as a 1 ms hold (an
    imported animation keeps its own). Models exported with 1.4 or older
    play with the old timing: export them again.
  - Keyframe names are always <marker name><n>: a shape key named like the
    animation (e.g. "open") no longer gives a keyframe without its number.
  - Every keyframe that moves anything lists all vertices, the still ones
    with 0 offset, as the game's own files do. Listing only the moved
    vertices made the editor show the rest pose for a moment when an
    animation started (a gate jumped shut, then open, on "close").
  - An animation that only holds one pose (closed, opened) is written as a
    single keyframe of 1 ms, like the game's files.
  - Import: imported keyframes are Linear (Blender 5.x ignores the
    preference for keyframes made by a script, so they came in Bezier).
  - Imported models exported again unchanged still give the file's own
    keyframe lines, names and times (also one-frame animations, holds over
    several frames and names ending in digits, e.g. liftcarebox020). Tested
    on all 132 animated game object models (Data\Models\Objects): every M,
    A, D and P line the same.


 ##### CHANGES (2026-12-02, EM4 v3o importer/exporter 1.4) #####

  - Export also leaves out the meshes that EM4 Prototype Tool 3.0's Make
    Part Prototype made a part of their own (a wheel, door, superstructure
    or child with its own model): written into the body too they would be
    a second, static copy of the part. Its Show Part Meshes shows them in
    Blender again; they stay out of the model.


 ##### CHANGES (2026-12-02, EM4 v3o importer/exporter 1.3) #####

  - A Blender extension (blender_manifest.toml) instead of a legacy add-on:
    install it with Install from Disk (see INSTALLATION). Disable the older
    version first; 1.3 will not start next to it.
  - Bug fix: export no longer writes the EM4 Prototype Tool's Prototype
    Parts into the model. With the parts shown (the models of the children,
    doors and wheels, and the physics shapes), exporting the whole scene
    wrote them into the vehicle's .v3o as static copies: a second set of
    wheels that never turned and stayed after the wheels were removed from
    the prototype, and every child twice. They are left out now, like the
    lights - also with By Name when the 'EM4 Parts' collection sits inside
    an EX collection - and so are the radiation planes. The export says
    how many objects it left out. A model exported before 1.3 with the
    parts shown keeps those copies until it is exported again.


 ##### CHANGES (2026-12-01, EM4 v3o importer/exporter 1.2) #####

  Clear (see-through) parts of textures show better in Blender:
  - Textures that are not next to the model are now found in the game's
    Data\basedata folder, as the game finds them (it is the game's own data
    directory). 1,407 of the 5,143 textured surfaces of the game's models
    name a texture that is only there - 448 of them semi-transparent (glass,
    fences, trees) - and came in as an empty placeholder with nothing clear
    about it. Now all but 40 are found (those 40 name .tif files in one
    dummy model). Mods' models find them too. Export still writes the bare
    texture name, so the file is the same.
  - 'Smooth See-Through' (import option, default on, and a button in the EM4
    Surface panel): raises the scene's Viewport Samples to 256 when the model
    has semi-transparent surfaces. With Blender's 16, a part-clear light bar
    lens is grainy in Material Preview; at 256 it is smooth and the lamps
    inside show through it. It never lowers the samples.
  - The EM4 Surface panel tells how much of the texture is clear when a
    material made in Blender would be written opaque, and that
    Semi-Transparent shows and writes it see-through. It is not switched on
    by the texture alone: 248 of the game's 3,514 textured opaque surfaces
    use a texture with clear texels (the police and ambulance persons'
    textures are 93-97% clear - their alpha means something else).
  - Checked and unchanged: Blender reads the clear of the game's DDS textures
    (DXT1 with its 1-bit alpha, DXT3, DXT5) as the files hold it (a game
    texture of each kind, texel for texel against a second decoder).


 ##### CHANGES (2026-11-29, EM4 v3o importer/exporter 1.1) #####

  - 'Scale by 1/' (import) and 'Scale' (export) now go from 100 to 100000
    (was 500 - 10000), the same range as the EM4 Prototype Tool's Model
    Scale, so a model at any of its scales imports to match the lights.
    The number only sets the size in Blender: a v3o stores its corners as
    whole 1/100 game units, so the file keeps the same detail at any scale
    (checked over all 34,509 models of the game and its mods).
  - Tooltips for both say what the number means.


 ##### CHANGES (2026-11-29, EM4 v3o importer/exporter 1.0) #####

  The add-on is renamed from EM4 V3O Importer to EM4 v3o importer/exporter,
  and its version starts again at 1.0 (it follows 2.4). Blender treats it as
  the same add-on, so installing it replaces 2.x.

  Bug fixes:
  - Import with the active collection inside a hidden or excluded
    collection, or in a collection that is not selectable, puts the model
    into the scene's own collection, so it is seen, selected and scaled.
  - Importing several files: a damaged file that fails with any error (not
    only a read error) is reported, and the others are still imported.
  - A .vmo with a bone matrix past the float range (e.g. a bone scaled to
    almost nothing) is written with the largest float instead of failing.
  - A negative Frame Step no longer writes negative keyframe times.
  - Importing vertex animations no longer marks Blender's preferences as
    changed (they were set and put back, but Blender would save them).
  - Tooltip typos.

 ##### CHANGES (2026-11-28, EM4 V3O Importer 2.4) #####

  Bug fixes (a full pass; every game .vmo still reads and writes byte for
  byte, every complete game .v3o reads and writes back the same):
  - A comma in a material, texture, bone or animation name no longer shifts
    the fields after it (the game splits lines at commas): it is written as
    '_' in material, texture and animation names. Bone names with a comma
    are refused with a message, and nothing is written.
  - Materials: Blender's '.001' ending is left out of the surface name when
    the rest is the file's own name. A second import reuses a material only
    when its surface line is the same; a surface with other settings gets
    its own material (before, it took the first one's settings).
  - Export restores the selection, the active object, the frame and the mode
    also when it fails (e.g. a folder that is not there), and reports the
    error.
  - Objects with a negative scale (mirrored with Ctrl+M) export with their
    normals facing out.
  - A damaged or cut-short .vmo gives a clear message instead of a Python
    error; skeletons that list a bone before its parent are read right;
    animations with fewer frames for a bone than the animation has no
    longer fail.
  - Short or damaged lines in a .v3o (P, K) are read with defaults.
  - Importing several files: each file that fails is reported and the
    others are still imported.
  - Import with the active collection hidden or excluded puts the model
    into the scene's own collection, so it is seen and scaled.

 ##### CHANGES (2026-11-28, EM4 V3O Importer 2.3) #####

  - Surfaces coloured by a number (SRF type 1 / 2 / 128: the texture field is
    an RGB555 colour, as the game reads it) import with that colour and export
    with the number kept. Before they came in untextured white.
  - Export warns about surfaces the game refuses in a model: sky surfaces
    (type 80 / 81, "Sky in models is not allowed") and lightmapped ones
    (lighting 4, "Lightmapping in models is not allowed").
  - Checked against the game's own model reader (vision71.dll) and ZModeler 3's
    Emergency filter: 34,528 game and mod files read without an error, 691
    unchanged round trips byte for byte.

  - Semi-transparent surfaces show their texture's alpha in Blender as in the game:
    on import (transparency 2), when EM4 Transparency is set to Semi-Transparent
    (Opaque takes it out again), after an export ('Show Alpha in Blender') and with
    'Show Alpha on All Semi-Transparent' in the EM4 Surface panel.
  - 'Backface Culling' export option: 'Off for All (Both Sides)' is the default.

 ##### CHANGES (2026-11-27, EM4 V3O Importer 2.2) #####

  - Export leaves out lights: objects in 'EXI' collections and lights of the EM4
    Blender Lights add-on. With 'By Name' off, 2.1 wrote them into the model as
    untextured faces (an extra 'None' / NoMaterialFound surface) that covered the
    lamps they were built from, e.g. the inside of a light bar.
  - Author and support: losiii.

 ##### CHANGES (2026-11-26, EM4 V3O Importer 2.1) #####

  - SRF lines: transparency (2 / 0) and sides (both sides 1 / backface culling 0)
    now come from the material: 'EM4 Surface' panel (EM4 Transparency) and the
    Backface Culling checkbox, plus the export option 'Backface Culling' (see
    SURFACES). 2.0 and io_scene_v3o set them for new materials from the name only
    ('tran', 'back'), so a material without those words lost its
    semi-transparency and was written with backface culling.
  - Import sets EM4 Transparency and Backface Culling from the file's SRF line.
  - Imported materials keep all their SRF fields. New ones write 0 in the field
    after the transparency, as the mod's and ZModeler's files (2.0 left it empty,
    io_scene_v3o 2.1.0 wrote 1).

 ##### CHANGES (2026-11-26, EM4 V3O Importer 2.0) #####

  New name and module (em4v3oimporter); the import/export code was rewritten.

  Persons and animals:
  - Import reads the .vmo next to the model (also VMOTA files and the game's
    packed files) and builds the armature in the exact bind pose; mirrored bones
    (birds, horses) included. Every bone of a vertex is kept (up to 4), not one.
  - Import of the .vmo animations as actions; export writes them back. Object
    .vmo files (radar, cranes, yachts) whose first animation is a real one, and
    animals whose pose is called 'BoneReference', are handled.
  - Export writes [SKELETAL]/[BLENDED], NUMBLENDVERTS, BP lines with the game's
    normals, real K boxes and weights summing to 1024; up to 4 bones per vertex
    (was 2); the rest pose is used even when the armature is posed. A person
    exports with its skeleton even when no .vmo lies at the export path.
  - Export writes the .vmo; the old writer added a byte before every frame's
    matrix, its reader misread VMOTA files and names of animations with a
    multiple of 256 frames.
  - The bounding boxes in the .vmo follow an edited mesh.

  All models:
  - Game files (packed) import directly, also the 3 that are cut short in the
    game (their readable part).
  - Positions, normals and texture coordinates are rounded, not cut off.
  - N (culling radius) is the radius of the bounds like the game's files (was
    always 100), BOX is rounded outward (was cut off).
  - Faces without a material get their own 'None' surface (they used surface 1).
  - Double-sided parts and faces that use a vertex twice are no longer lost on
    import (Blender cannot hold them as they are; they get a copy of a vertex,
    export joins it again).
  - Imported materials keep all their SRF fields (io_scene_v3o rewrote them).
  - First keyframes of 0 ms (still0) keep their 0 ms.
  - Export took the objects' positions before going to frame 1 when animating,
    so exporting with the timeline on another frame gave wrong offsets.
  - 'Merge Vertices' is off by default (see the option).

 ##### CHANGES (2026-11-25, old add-on io_scene_v3o 2.2.0) #####

  Animations:
  - Import keeps v3o animations as shape keys + timeline markers (Import Animations).
  - Export writes named animations from timeline markers with their own keyframe
    times (Marker Animations), so imported animations survive a re-export with the
    same names and times. Keyframes can sit between frames (sub-frame timing).
  - Fixed: exporting shape key animations shifted every shape key a little more
    each frame (the triangulation wrote back into the evaluated shape keys).
  - A model that does not move itself (e.g. a helicopter body) gets the scene's
    marker animations as timing only: "M, fly0, <length-1>" / "M, fly1, 1" and no
    vertex lines, like the game's rhc.v3o and the Northview helicopter. The engine
    plays the vehicle's animation (still/start/fly/stop) and its child objects
    (the rotor) play the animation of the same name; a vehicle model without them
    leaves the rotor standing still, and the editor drops the vehicle prototype's
    animation entries when it saves.
  - Animated files get [MUSCLE] / [MUSCLE_USE_NORMALS] and the real animation
    count in [NUMMUSCLEANIMS] like the game's own models (ZModeler files with 0
    there load fine too).
  - Export with many shape keys is fast again (a 289-keyframe rotor: ~4 s instead of
    over half a minute); objects that do not move are read only once.
  - The export dialog warns when 'Selection Only' is off while writing marker
    animations (the whole scene would go into the animated model).

 ##### CHANGES (2026-11-23, old add-on io_scene_v3o 2.1.0) #####

  Updated for Blender 5.x (tested with Blender 5.3):
  - Import/export options moved into the file dialog's own panels (layout.panel),
    the old FILE_PT_operator sub-panels no longer exist.
  - Export no longer fails with "Please enter Edit-Mode..." when the active object
    has no Edit Mode (empty, camera, light).
  - Import: file list uses OperatorFileListElement and falls back to the file path
    when called from a script; whole-file encoding detection (UTF-8 / Latin-1);
    fixed a crash in the error handling for unreadable files.
  - Material.use_nodes is only set on Blender < 5.0 (deprecated in 5.0).
  - VMO reader uses cp1252 instead of the Windows-only 'ansi' codec.
  Materials:
  - Export 'Path Mode' now defaults to 'Strip Path', so SRF lines contain only the
    texture file name (as Emergency 4 expects) instead of a full Windows path.
  - Export uses the image connected to the Principled BSDF 'Base Color' input, so
    extra image nodes (normal maps etc.) are no longer exported by mistake.
  - Import keeps the texture reference (as a placeholder image) when the texture
    file is not found, so the texture name survives a re-export instead of
    becoming 'NoImageFound'.
  - 'Use Existing Materials' now matches on the texture file name, so importing
    the same model twice reuses its materials instead of duplicating them.
  - (This SRF field 9 change was wrong; EM4 V3O Importer 2.1 writes 0, see above.)

 ##### END OF CHANGES #####
