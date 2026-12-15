"""End-to-end verification test for StellarMeshBridge.exe."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

BLENDER_EXE = Path(r"D:\WorkContent\blender_runtime\blender-4.5.17-windows-x64\blender.exe")
CONVERTER_EXE = Path(r"D:\WorkContent\StellarMeshBridge.exe")

GEN_GLB_CODE = r"""
import json
import sys
from pathlib import Path
import bpy

out_glb = Path(sys.argv[sys.argv.index("--") + 1])
out_stats = Path(sys.argv[sys.argv.index("--") + 2])

bpy.ops.wm.read_factory_settings(use_empty=True)

# 1. Create mesh
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.5))
mesh_obj = bpy.context.active_object
mesh_obj.name = "HeroMesh"

# 2. Add Shape Keys (Basis + Smile)
mesh_obj.shape_key_add(name="Basis", from_mix=False)
sk = mesh_obj.shape_key_add(name="Smile", from_mix=False)
for v in sk.data:
    if v.co.z > 0:
        v.co.z += 0.25

# 3. Create material + packed PNG texture
mat = bpy.data.materials.new(name="HeroMat")
mat.use_nodes = True
nodes = mat.node_tree.nodes
links = mat.node_tree.links
bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Metallic"].default_value = 0.35
bsdf.inputs["Roughness"].default_value = 0.60

img = bpy.data.images.new("HeroAlbedo", width=64, height=64, alpha=True)
pixels = []
for y in range(64):
    for x in range(64):
        c = 1.0 if ((x // 8 + y // 8) % 2 == 0) else 0.2
        pixels.extend([c, 0.4, 0.8, 1.0])
img.pixels[:] = pixels
img.pack()

tex_node = nodes.new("ShaderNodeTexImage")
tex_node.image = img
links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
mesh_obj.data.materials.append(mat)

# 4. Create 2-bone Armature
arm_data = bpy.data.armatures.new("HeroRig")
arm_obj = bpy.data.objects.new("HeroRig", arm_data)
bpy.context.collection.objects.link(arm_obj)
bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="EDIT")

b_root = arm_data.edit_bones.new("Root")
b_root.head = (0, 0, 0)
b_root.tail = (0, 0, 0.5)

b_head = arm_data.edit_bones.new("Head")
b_head.head = (0, 0, 0.5)
b_head.tail = (0, 0, 1.0)
b_head.parent = b_root
bpy.ops.object.mode_set(mode="OBJECT")

mesh_obj.parent = arm_obj
mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
mod.object = arm_obj

vg_root = mesh_obj.vertex_groups.new(name="Root")
vg_head = mesh_obj.vertex_groups.new(name="Head")
for v in mesh_obj.data.vertices:
    if v.co.z <= 0.0:
        vg_root.add([v.index], 1.0, "REPLACE")
    else:
        vg_head.add([v.index], 1.0, "REPLACE")

# 5. Create 2 Actions: Idle (1..20) and Wave (1..30)
arm_obj.animation_data_create()
pb_head = arm_obj.pose.bones["Head"]
pb_head.rotation_mode = "XYZ"

act_idle = bpy.data.actions.new(name="Idle")
arm_obj.animation_data.action = act_idle
pb_head.rotation_euler = (0.0, 0.0, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=1)
pb_head.rotation_euler = (0.2, 0.0, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=10)
pb_head.rotation_euler = (0.0, 0.0, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=20)
act_idle.use_fake_user = True

track1 = arm_obj.animation_data.nla_tracks.new()
track1.name = "Idle"
track1.strips.new("Idle", 1, act_idle)

act_wave = bpy.data.actions.new(name="Wave")
arm_obj.animation_data.action = act_wave
pb_head.rotation_euler = (0.0, 0.0, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=1)
pb_head.rotation_euler = (0.0, 0.5, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=15)
pb_head.rotation_euler = (0.0, 0.0, 0.0)
pb_head.keyframe_insert(data_path="rotation_euler", frame=30)
act_wave.use_fake_user = True

track2 = arm_obj.animation_data.nla_tracks.new()
track2.name = "Wave"
track2.strips.new("Wave", 1, act_wave)
arm_obj.animation_data.action = None

bpy.ops.export_scene.gltf(
    filepath=str(out_glb),
    export_format="GLB",
    export_animations=True,
    export_skins=True,
    export_morph=True,
)

# Re-import GLB to get baseline source stats (excluding glTF_not_exported helper meshes)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(out_glb))
helper_col = bpy.data.collections.get("glTF_not_exported")
helper_objs = set(helper_col.objects) if helper_col else set()
meshes = [o for o in bpy.data.objects if o.type == "MESH" and o not in helper_objs]
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
stats = {
    "meshes": len(meshes),
    "verts": sum(len(o.data.vertices) for o in meshes),
    "polys": sum(len(o.data.polygons) for o in meshes),
    "bones": [b.name for a in arms for b in a.data.bones],
    "shape_keys": [kb.name for o in meshes if o.data.shape_keys for kb in o.data.shape_keys.key_blocks[1:]],
    "actions": sorted([a.name for a in bpy.data.actions]),
    "materials": [m.name for m in bpy.data.materials],
    "images": [i.name for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")],
}
out_stats.write_text(json.dumps(stats, indent=2), encoding="utf-8")
"""

INSPECT_FBX_CODE = r"""
import json
import sys
from pathlib import Path
import bpy

in_fbx = Path(sys.argv[sys.argv.index("--") + 1])
out_stats = Path(sys.argv[sys.argv.index("--") + 2])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=str(in_fbx), use_anim=True)
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
stats = {
    "meshes": len(meshes),
    "verts": sum(len(o.data.vertices) for o in meshes),
    "polys": sum(len(o.data.polygons) for o in meshes),
    "bones": [b.name for a in arms for b in a.data.bones],
    "shape_keys": [kb.name for o in meshes if o.data.shape_keys for kb in o.data.shape_keys.key_blocks[1:]],
    "actions": sorted([a.name for a in bpy.data.actions]),
    "materials": [m.name for m in bpy.data.materials],
    "images": [i.name for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")],
}
out_stats.write_text(json.dumps(stats, indent=2), encoding="utf-8")
"""


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="mc_e2e_") as tmp:
        tmp_p = Path(tmp)
        gen_script = tmp_p / "make_glb.py"
        inspect_script = tmp_p / "inspect_fbx.py"
        glb_path = tmp_p / "test_rigged.glb"
        fbx_path = tmp_p / "out_unity" / "test_rigged.fbx"
        obj_path = tmp_p / "out_obj" / "test_rigged.obj"
        src_report = tmp_p / "src_stats.json"
        dst_report = tmp_p / "dst_stats.json"

        gen_script.write_text(GEN_GLB_CODE, encoding="utf-8")
        inspect_script.write_text(INSPECT_FBX_CODE, encoding="utf-8")

        print("=== 1. Generating rigged test GLB ===")
        r1 = subprocess.run(
            [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(gen_script), "--", str(glb_path), str(src_report)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if r1.returncode != 0:
            print(r1.stdout)
            print(r1.stderr, file=sys.stderr)
            return 1
        src_stats = json.loads(src_report.read_text(encoding="utf-8"))
        print(f"GLB size: {glb_path.stat().st_size} bytes")
        r2 = subprocess.run(
            [
                str(CONVERTER_EXE),
                "--cli",
                "-i",
                str(glb_path),
                "-o",
                str(fbx_path),
                "--preset",
                "unity",
                "--extract-textures",
                "--material-manifest",
            ],
            capture_output=True,
            text=True,
            errors="replace",
        )
        print(r2.stdout)
        if r2.stderr:
            print("STDERR:", r2.stderr)
        if r2.returncode != 0 or not fbx_path.exists():
            return 1

        print("=== 3. Re-importing FBX into Blender to verify fidelity ===")
        r3 = subprocess.run(
            [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(inspect_script), "--", str(fbx_path), str(dst_report)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if r3.returncode != 0:
            print(r3.stdout)
            print(r3.stderr, file=sys.stderr)
            return 1
        dst_stats = json.loads(dst_report.read_text(encoding="utf-8"))
        print("Output FBX stats:", json.dumps(dst_stats, ensure_ascii=False))

        tex_dir = fbx_path.parent / "test_rigged_textures"
        mat_json = fbx_path.parent / "test_rigged_materials.json"
        print("Extracted textures:", [p.name for p in tex_dir.glob("*")] if tex_dir.exists() else "NONE")
        if mat_json.exists():
            print("Material manifest:", mat_json.read_text(encoding="utf-8"))
        r4 = subprocess.run(
            [str(CONVERTER_EXE), "--cli", "-i", str(glb_path), "-o", str(obj_path), "--format", "obj"],
            capture_output=True,
            text=True,
            errors="replace",
        )
        print("OBJ exit code:", r4.returncode)
        print(r4.stdout)
        print("OBJ dir files:", [p.name for p in obj_path.parent.glob("*")] if obj_path.parent.exists() else "NONE")

        # Assertions
        assert src_stats["meshes"] == 1, f"unexpected source mesh count: {src_stats}"
        assert dst_stats["meshes"] == src_stats["meshes"], f"mesh count mismatch (stray helper mesh leaked?): {dst_stats} vs {src_stats}"
        assert dst_stats["verts"] == src_stats["verts"], f"vert count mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["polys"] == src_stats["polys"], f"poly count mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["bones"] == src_stats["bones"], f"bone mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["shape_keys"] == src_stats["shape_keys"], f"shape key mismatch: {dst_stats} vs {src_stats}"
        for act_name in src_stats["actions"]:
            assert any(a.endswith(f"|{act_name}") or a == act_name for a in dst_stats["actions"]), (
                f"missing action {act_name} in FBX actions: {dst_stats['actions']}"
            )
        assert len(dst_stats["images"]) >= 1, "embedded texture missing in FBX"
        assert tex_dir.exists() and any(tex_dir.glob("*.png")), "extracted PNG missing"
        assert mat_json.exists(), "materials.json missing"
        mat_data = json.loads(mat_json.read_text(encoding="utf-8"))
        assert len(mat_data) == 1 and abs(mat_data[0]["pbr"]["Metallic"] - 0.35) < 0.01, f"bad manifest: {mat_data}"
        assert r4.returncode == 0 and obj_path.exists(), "OBJ export failed"

        print("\nALL E2E ASSERTIONS PASSED!")
        return 0


if __name__ == "__main__":
    sys.exit(main())
