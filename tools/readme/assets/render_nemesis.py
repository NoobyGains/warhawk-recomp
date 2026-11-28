"""Render the Nemesis airframe as a dark, sunset-rim-lit hero image with a transparent background.
blender -b --factory-startup -P render_nemesis.py -- <fbx> <out.png> <camx,camy,camz> <roll,pitch,yaw deg> <w>x<h> <samples> [lens]
Camera offset is relative to the model's centre; the nose points along -Y, up is +Z."""
import bpy, sys, math
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
fbx, out = argv[0], argv[1]
cam_off = Vector(tuple(float(v) for v in argv[2].split(",")))
roll, pitch, yaw = (math.radians(float(v)) for v in argv[3].split(","))
w, h = (int(v) for v in argv[4].split("x"))
samples = int(argv[5])
lens = float(argv[6]) if len(argv) > 6 else 70.0

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=fbx)
scene = bpy.context.scene
meshes = [o for o in scene.objects if o.type == "MESH"]

# in flight: no landing gear
for o in meshes:
    if o.name.startswith("Gear"):
        o.hide_render = True

hull = bpy.data.materials.new("hull"); hull.use_nodes = True
b = hull.node_tree.nodes["Principled BSDF"]
b.inputs["Base Color"].default_value = (0.020, 0.012, 0.040, 1)
b.inputs["Metallic"].default_value = 0.75
b.inputs["Roughness"].default_value = 0.32
glass = bpy.data.materials.new("glass"); glass.use_nodes = True
g = glass.node_tree.nodes["Principled BSDF"]
g.inputs["Base Color"].default_value = (0.05, 0.03, 0.10, 1)
g.inputs["Metallic"].default_value = 0.0
g.inputs["Roughness"].default_value = 0.04
g.inputs["Coat Weight"].default_value = 1.0
for o in meshes:
    mat = glass if ("Glass" in o.name or "Canopy" in o.name) else hull
    o.data.materials.clear()
    o.data.materials.append(mat)

# pivot everything around the model centre so roll/pitch/yaw act on the whole aircraft
lo = Vector((1e9, 1e9, 1e9)); hi = Vector((-1e9, -1e9, -1e9))
for o in meshes:
    if o.hide_render:
        continue
    for c in o.bound_box:
        wv = o.matrix_world @ Vector(c)
        lo = Vector(map(min, lo, wv)); hi = Vector(map(max, hi, wv))
center = (hi + lo) / 2
pivot = bpy.data.objects.new("pivot", None); scene.collection.objects.link(pivot)
pivot.location = center
for o in scene.objects:
    if o is not pivot and o.parent is None:
        o.parent = pivot
        o.matrix_parent_inverse = pivot.matrix_world.inverted()
pivot.rotation_euler = (pitch, roll, yaw)   # X = pitch (nose up when positive for a -Y nose), Y = roll, Z = yaw

world = bpy.data.worlds.new("w"); scene.world = world; world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs["Color"].default_value = (0.035, 0.015, 0.08, 1); bg.inputs["Strength"].default_value = 0.12

def area(name, loc, color, energy, size):
    ld = bpy.data.lights.new(name, "AREA"); ld.color = color; ld.energy = energy; ld.size = size
    lo_ = bpy.data.objects.new(name, ld); scene.collection.objects.link(lo_)
    lo_.location = center + Vector(loc)
    tr = lo_.constraints.new("TRACK_TO"); tr.target = pivot; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"

cdir = cam_off.normalized()
hdir = Vector((cam_off.x, cam_off.y, 0)).normalized()
side = hdir.cross(Vector((0, 0, 1))).normalized()
# rims graze across the top surface from the far side; key and fill come from the camera side
area("sunset_rim", tuple(-hdir * 15 + side * 6 + Vector((0, 0, 2.5))), (1.0, 0.42, 0.25), 42000, 6)
area("magenta_rim", tuple(-hdir * 13 - side * 7 + Vector((0, 0, 5))), (0.80, 0.28, 1.0), 26000, 6)
area("pink_key", tuple(cdir * 13 + side * 6), (1.0, 0.55, 0.72), 3200, 10)
area("violet_fill", tuple(hdir * 10 - side * 9 + Vector((0, 0, 8))), (0.45, 0.30, 1.0), 900, 12)

cd = bpy.data.cameras.new("cam"); cd.lens = lens
cam = bpy.data.objects.new("cam", cd); scene.collection.objects.link(cam); scene.camera = cam
cam.location = center + cam_off
tr = cam.constraints.new("TRACK_TO"); tr.target = pivot; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
try:
    prefs.compute_device_type = "OPTIX"; prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == "OPTIX"
    scene.cycles.device = "GPU"
except Exception as e:
    print("GPU setup failed, CPU render:", e)
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.resolution_x, scene.render.resolution_y = w, h
scene.render.image_settings.file_format = "PNG"; scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "AgX"; scene.view_settings.look = "AgX - Punchy"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print("RENDERED", out)
