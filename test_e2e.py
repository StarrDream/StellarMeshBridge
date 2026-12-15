"""End-to-end verification test for StellarMeshBridge.exe (v1.7.0)."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

BLENDER_EXE = Path(r"D:\WorkContent\blender_runtime\blender-4.5.17-windows-x64\blender.exe")
_DIST_EXE = Path(__file__).resolve().parent / "dist" / "StellarMeshBridge.exe"
_PARENT_EXE = Path(r"D:\WorkContent\StellarMeshBridge.exe")
CONVERTER_EXE = _DIST_EXE if _DIST_EXE.is_file() else _PARENT_EXE

GEN_GLB_CODE = r"""
import json
import sys
from pathlib import Path
import bpy

out_glb = Path(sys.argv[sys.argv.index("--") + 1])
out_stats = Path(sys.argv[sys.argv.index("--") + 2])

bpy.ops.wm.read_factory_settings(use_empty=True)

# 1. Create cube mesh with 3 material slots assigned to distinct faces
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.5))
mesh_obj = bpy.context.active_object
mesh_obj.name = "HeroMesh"

# 2. Add Shape Keys (Basis + Smile)
mesh_obj.shape_key_add(name="Basis", from_mix=False)
sk = mesh_obj.shape_key_add(name="Smile", from_mix=False)
for v in sk.data:
    if v.co.z > 0:
        v.co.z += 0.25


def make_checker_image(name: str, rgb_a, rgb_b):
    img = bpy.data.images.new(name, width=64, height=64, alpha=True)
    pixels = []
    for y in range(64):
        for x in range(64):
            c = rgb_a if ((x // 8 + y // 8) % 2 == 0) else rgb_b
            pixels.extend([c[0], c[1], c[2], 1.0])
    img.pixels[:] = pixels
    img.pack()
    return img


# 3a. Material 0: Untinted Base Color texture (should export DiffuseColor = 1,1,1)
mat0 = bpy.data.materials.new(name="Mat_Untinted")
mat0.use_nodes = True
n0, l0 = mat0.node_tree.nodes, mat0.node_tree.links
bsdf0 = next(n for n in n0 if n.type == "BSDF_PRINCIPLED")
bsdf0.inputs["Metallic"].default_value = 0.35
bsdf0.inputs["Roughness"].default_value = 0.60
img0 = make_checker_image("Tex_Body", (0.9, 0.2, 0.2), (0.2, 0.2, 0.2))
tn0 = n0.new("ShaderNodeTexImage")
tn0.image = img0
l0.new(tn0.outputs["Color"], bsdf0.inputs["Base Color"])

# 3b. Material 1: Second untinted texture (verifies multi-texture no .fbm collision)
mat1 = bpy.data.materials.new(name="Mat_Hat")
mat1.use_nodes = True
n1, l1 = mat1.node_tree.nodes, mat1.node_tree.links
bsdf1 = next(n for n in n1 if n.type == "BSDF_PRINCIPLED")
bsdf1.inputs["Metallic"].default_value = 0.10
bsdf1.inputs["Roughness"].default_value = 0.80
img1 = make_checker_image("Tex_Hat", (0.2, 0.8, 0.3), (0.1, 0.3, 0.1))
tn1 = n1.new("ShaderNodeTexImage")
tn1.image = img1
l1.new(tn1.outputs["Color"], bsdf1.inputs["Base Color"])

# 3c. Material 2: Tinted texture (glTF exports baseColorTexture + baseColorFactor -> Mix MULTIPLY on re-import)
mat2 = bpy.data.materials.new(name="Mat_Tinted")
mat2.use_nodes = True
n2, l2 = mat2.node_tree.nodes, mat2.node_tree.links
bsdf2 = next(n for n in n2 if n.type == "BSDF_PRINCIPLED")
bsdf2.inputs["Metallic"].default_value = 0.0
bsdf2.inputs["Roughness"].default_value = 0.5
img2 = make_checker_image("Tex_Boots", (0.9, 0.9, 0.9), (0.4, 0.4, 0.4))
tn2 = n2.new("ShaderNodeTexImage")
tn2.image = img2
mix2 = n2.new("ShaderNodeMix")
mix2.data_type = "RGBA"
mix2.blend_type = "MULTIPLY"
mix2.inputs["Factor"].default_value = 1.0
mix2.inputs[7].default_value = (0.5, 0.25, 0.75, 1.0)
l2.new(tn2.outputs["Color"], mix2.inputs[6])
l2.new(mix2.outputs[2], bsdf2.inputs["Base Color"])

mesh_obj.data.materials.append(mat0)
mesh_obj.data.materials.append(mat1)
mesh_obj.data.materials.append(mat2)
for idx, poly in enumerate(mesh_obj.data.polygons):
    poly.material_index = idx % 3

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
    "materials": sorted([m.name for m in bpy.data.materials]),
    "images": sorted([i.name for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")]),
}
out_stats.write_text(json.dumps(stats, indent=2), encoding="utf-8")
"""

INSPECT_FBX_CODE = r"""
import json
import sys
from pathlib import Path
import bpy
from io_scene_fbx import parse_fbx

in_fbx = Path(sys.argv[sys.argv.index("--") + 1])
out_stats = Path(sys.argv[sys.argv.index("--") + 2])


def decode_str(val) -> str:
    if isinstance(val, (bytes, bytearray)):
        return val.decode("utf-8", errors="replace")
    return str(val)


def parse_binary_fbx(fbx_path: Path) -> dict:
    root, version = parse_fbx.parse(str(fbx_path), use_namedtuple=True)
    textures = []
    videos = []
    materials = {}

    objects_elem = next((e for e in root.elems if e.id == b"Objects"), None)
    if objects_elem:
        for obj in objects_elem.elems:
            if obj.id == b"Texture":
                fn = ""
                rel = ""
                for ch in obj.elems:
                    if ch.id == b"FileName" and ch.props:
                        fn = decode_str(ch.props[0])
                    elif ch.id == b"RelativeFilename" and ch.props:
                        rel = decode_str(ch.props[0])
                textures.append({"file_name": fn, "relative_filename": rel})
            elif obj.id == b"Video":
                fn = ""
                rel = ""
                content_len = 0
                is_png = False
                for ch in obj.elems:
                    if ch.id == b"Filename" and ch.props:
                        fn = decode_str(ch.props[0])
                    elif ch.id == b"RelativeFilename" and ch.props:
                        rel = decode_str(ch.props[0])
                    elif ch.id == b"Content" and ch.props:
                        raw = bytes(ch.props[0])
                        content_len = len(raw)
                        is_png = raw.startswith(b"\x89PNG\r\n\x1a\n")
                videos.append({
                    "file_name": fn,
                    "relative_filename": rel,
                    "content_len": content_len,
                    "is_png": is_png,
                })
            elif obj.id == b"Material":
                mat_name = decode_str(obj.props[1]).split("\x00")[0] if len(obj.props) > 1 else ""
                diffuse = None
                for ch in obj.elems:
                    if ch.id == b"Properties70":
                        for p in ch.elems:
                            if p.id == b"P" and p.props and p.props[0] == b"DiffuseColor" and len(p.props) >= 7:
                                diffuse = [round(float(p.props[4]), 4), round(float(p.props[5]), 4), round(float(p.props[6]), 4)]
                materials[mat_name] = {"diffuse_color": diffuse}

    return {
        "fbx_version": version,
        "textures": textures,
        "videos": videos,
        "materials": materials,
    }


binary_info = parse_binary_fbx(in_fbx)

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
    "materials": sorted([m.name for m in bpy.data.materials]),
    "images": sorted([i.name for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")]),
    "binary_fbx": binary_info,
}
out_stats.write_text(json.dumps(stats, indent=2), encoding="utf-8")
"""


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="smb_e2e_") as tmp:
        tmp_p = Path(tmp)
        gen_script = tmp_p / "make_glb.py"
        inspect_script = tmp_p / "inspect_fbx.py"
        glb_path = tmp_p / "test_rigged.glb"
        fbx_embed_path = tmp_p / "out_unity_embed" / "test_rigged.fbx"
        fbx_rel_path = tmp_p / "out_unity_rel" / "test_rigged.fbx"
        obj_path = tmp_p / "out_obj" / "test_rigged.obj"
        src_report = tmp_p / "src_stats.json"
        dst_embed_report = tmp_p / "dst_embed_stats.json"
        dst_rel_report = tmp_p / "dst_rel_stats.json"

        gen_script.write_text(GEN_GLB_CODE, encoding="utf-8")
        inspect_script.write_text(INSPECT_FBX_CODE, encoding="utf-8")

        print("=== 1. Generating multi-texture rigged test GLB ===")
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
        print(f"GLB size: {glb_path.stat().st_size} bytes | images={src_stats['images']} | mats={src_stats['materials']}")
        assert len(src_stats["images"]) == 3, f"expected 3 packed textures in source GLB: {src_stats}"

        print("\n=== 2. Running StellarMeshBridge.exe (GLB -> Unity FBX, embedded + extracted) ===")
        r2 = subprocess.run(
            [
                str(CONVERTER_EXE),
                "--cli",
                "--blender",
                str(BLENDER_EXE),
                "-i",
                str(glb_path),
                "-o",
                str(fbx_embed_path),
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
        assert r2.returncode == 0 and fbx_embed_path.exists(), "Embedded FBX conversion failed"

        print("=== 3. Inspecting binary FBX structure & re-importing into Blender ===")
        r3 = subprocess.run(
            [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(inspect_script), "--", str(fbx_embed_path), str(dst_embed_report)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if r3.returncode != 0:
            print(r3.stdout)
            print(r3.stderr, file=sys.stderr)
            return 1
        dst_stats = json.loads(dst_embed_report.read_text(encoding="utf-8"))
        bin_fbx = dst_stats["binary_fbx"]
        print("Binary FBX Textures:", json.dumps(bin_fbx["textures"], ensure_ascii=False))
        print("Binary FBX Videos:", json.dumps(bin_fbx["videos"], ensure_ascii=False))
        print("Binary FBX Materials:", json.dumps(bin_fbx["materials"], ensure_ascii=False))

        # Core geometry / rig / animation assertions
        assert src_stats["meshes"] == 1, f"unexpected source mesh count: {src_stats}"
        assert dst_stats["meshes"] == src_stats["meshes"], f"mesh count mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["verts"] == src_stats["verts"], f"vert count mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["polys"] == src_stats["polys"], f"poly count mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["bones"] == src_stats["bones"], f"bone mismatch: {dst_stats} vs {src_stats}"
        assert dst_stats["shape_keys"] == src_stats["shape_keys"], f"shape key mismatch: {dst_stats} vs {src_stats}"
        for act_name in src_stats["actions"]:
            assert any(a.endswith(f"|{act_name}") or a == act_name for a in dst_stats["actions"]), (
                f"missing action {act_name}: {dst_stats['actions']}"
            )

        # Hard binary FBX assertions (preventing bare .fbm / dropped textures / 0.8 gray DiffuseColor)
        assert len(bin_fbx["textures"]) == 3, f"expected 3 Texture nodes in FBX, got: {bin_fbx['textures']}"
        assert len(bin_fbx["videos"]) == 3, f"expected 3 Video nodes in FBX, got: {bin_fbx['videos']}"
        seen_rel = set()
        for tex in bin_fbx["textures"]:
            assert tex["file_name"].lower().endswith(".png"), f"Texture FileName missing .png: {tex}"
            assert tex["relative_filename"].lower().endswith(".png"), f"Texture RelativeFilename missing .png: {tex}"
            assert not tex["relative_filename"].lower().endswith(".fbm"), f"Bare .fbm path leaked: {tex}"
            seen_rel.add(tex["relative_filename"].lower())
        assert len(seen_rel) == 3, f"Texture paths collided: {bin_fbx['textures']}"

        for vid in bin_fbx["videos"]:
            assert vid["file_name"].lower().endswith(".png"), f"Video Filename missing .png: {vid}"
            assert vid["relative_filename"].lower().endswith(".png"), f"Video RelativeFilename missing .png: {vid}"
            assert vid["content_len"] > 100 and vid["is_png"], f"Video missing embedded PNG content: {vid}"

        untinted_diff = bin_fbx["materials"]["Mat_Untinted"]["diffuse_color"]
        assert untinted_diff == [1.0, 1.0, 1.0], f"Untinted textured material should have DiffuseColor (1,1,1), got {untinted_diff}"
        hat_diff = bin_fbx["materials"]["Mat_Hat"]["diffuse_color"]
        assert hat_diff == [1.0, 1.0, 1.0], f"Mat_Hat should have DiffuseColor (1,1,1), got {hat_diff}"
        tinted_diff = bin_fbx["materials"]["Mat_Tinted"]["diffuse_color"]
        assert tinted_diff is not None and tinted_diff[0] < 0.9 and tinted_diff[2] > tinted_diff[1], (
            f"Mat_Tinted should preserve non-white tint factor, got {tinted_diff}"
        )

        # Extracted textures + manifest checks
        tex_dir = fbx_embed_path.parent / "test_rigged_textures"
        extracted_pngs = sorted(p.name for p in tex_dir.glob("*.png")) if tex_dir.exists() else []
        print("Extracted textures:", extracted_pngs)
        assert len(extracted_pngs) == 3, f"expected 3 extracted PNGs, got {extracted_pngs}"
        mat_json = fbx_embed_path.parent / "test_rigged_materials.json"
        assert mat_json.exists(), "materials.json missing"
        mat_data = json.loads(mat_json.read_text(encoding="utf-8"))
        assert len(mat_data) == 3, f"expected 3 materials in manifest: {mat_data}"

        print("\n=== 4. Running StellarMeshBridge.exe (--no-embed-textures --extract-textures) ===")
        r4 = subprocess.run(
            [
                str(CONVERTER_EXE),
                "--cli",
                "--blender",
                str(BLENDER_EXE),
                "-i",
                str(glb_path),
                "-o",
                str(fbx_rel_path),
                "--preset",
                "unity",
                "--no-embed-textures",
                "--extract-textures",
            ],
            capture_output=True,
            text=True,
            errors="replace",
        )
        print(r4.stdout)
        assert r4.returncode == 0 and fbx_rel_path.exists(), "Relative-path FBX conversion failed"

        r4_ins = subprocess.run(
            [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(inspect_script), "--", str(fbx_rel_path), str(dst_rel_report)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert r4_ins.returncode == 0, f"Relative FBX inspect failed: {r4_ins.stderr}"
        rel_bin = json.loads(dst_rel_report.read_text(encoding="utf-8"))["binary_fbx"]
        print("Relative FBX Textures:", json.dumps(rel_bin["textures"], ensure_ascii=False))
        assert len(rel_bin["textures"]) == 3
        for tex in rel_bin["textures"]:
            norm_rel = tex["relative_filename"].replace("\\", "/")
            assert "test_rigged_textures/" in norm_rel and norm_rel.endswith(".png"), (
                f"Expected relative path to test_rigged_textures/*.png, got {tex}"
            )
        for vid in rel_bin["videos"]:
            assert vid["content_len"] == 0, f"Expected no embedded bytes when --no-embed-textures, got {vid}"

        print("\n=== 5. Running StellarMeshBridge.exe (GLB -> OBJ + MTL map_Kd check) ===")
        r5 = subprocess.run(
            [str(CONVERTER_EXE), "--cli", "--blender", str(BLENDER_EXE), "-i", str(glb_path), "-o", str(obj_path), "--format", "obj"],
            capture_output=True,
            text=True,
            errors="replace",
        )
        print(r5.stdout)
        mtl_path = obj_path.with_suffix(".mtl")
        assert r5.returncode == 0 and obj_path.exists() and mtl_path.exists(), "OBJ/MTL export failed"
        mtl_text = mtl_path.read_text(encoding="utf-8", errors="replace")
        map_kd_lines = [l.strip() for l in mtl_text.splitlines() if l.strip().startswith("map_Kd ")]
        print("MTL map_Kd lines:", map_kd_lines)
        assert len(map_kd_lines) == 3 and all(l.lower().endswith(".png") for l in map_kd_lines), (
            f"Expected 3 .png map_Kd entries in MTL, got: {map_kd_lines}"
        )

        print("\n=== 6. Testing native Win32 WM_DROPFILES drag-and-drop ===")
        verify_win_dnd()

        print("\n=== 7. Testing Three.js multi-node unrigged animations (chest: Open/Close/Idle_Open) ===")
        verify_multinode_threejs_animations(tmp_p)

        print("\n=== 8. Testing stylized Three.js flame VFX (Morph Target + TRS + Emissive) ===")
        verify_stylized_flame_vfx(tmp_p)

        print("\n=== 9. Testing CLI --version (1.7.0) and --print-prompt ===")
        verify_cli_prompt_and_version()

        print("\n=== 10. Testing vertexColors + map coin texture & transparent emissive VFX ray ===")
        verify_vertex_color_and_transparent_vfx(tmp_p, inspect_script)

        print("\n=== 11. Testing full PBR ORM repacking (MetallicSmoothness + AO + UV Tiling + NormalScale) ===")
        verify_full_pbr_orm_repacking(tmp_p)

        print("\nALL E2E ASSERTIONS PASSED!")
        return 0


def verify_win_dnd() -> None:
    import ctypes
    from ctypes import wintypes
    import threading
    import time
    import tkinter as tk

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from win_dnd import WM_DROPFILES, WinDropTarget

    class DROPFILES(ctypes.Structure):
        _fields_ = [
            ("pFiles", wintypes.DWORD),
            ("pt", wintypes.POINT),
            ("fNC", wintypes.BOOL),
            ("fWide", wintypes.BOOL),
        ]

    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.PostMessageW.restype = wintypes.BOOL

    def make_hdrop(paths: list[str]) -> int:
        joined = "\x00".join(paths) + "\x00\x00"
        wide_bytes = joined.encode("utf-16-le")
        hdr = DROPFILES()
        hdr.pFiles = ctypes.sizeof(DROPFILES)
        hdr.fWide = 1
        total = ctypes.sizeof(DROPFILES) + len(wide_bytes)
        hmem = kernel32.GlobalAlloc(0x0042, total)
        ptr = kernel32.GlobalLock(hmem)
        ctypes.memmove(ptr, ctypes.byref(hdr), ctypes.sizeof(DROPFILES))
        ctypes.memmove(ptr + ctypes.sizeof(DROPFILES), wide_bytes, len(wide_bytes))
        kernel32.GlobalUnlock(hmem)
        return hmem

    received: list[Path] = []
    root = tk.Tk()
    root.geometry("320x200")
    root.withdraw()

    expected_batch_1 = [r"D:\测试模型\角色_Hero.glb", r"D:\WorkContent\模型目录"]
    expected_batch_2 = [r"C:\Users\Administrator\Downloads\western_cowboy.glb"]
    expected_all = expected_batch_1 + expected_batch_2

    def on_drop(ps: list[Path]) -> None:
        received.extend(ps)
        if len(received) >= len(expected_all):
            root.after(100, root.destroy)

    dt = WinDropTarget(root, on_drop, poll_ms=30)
    assert dt.enabled and dt.hwnd, "WinDropTarget failed to attach"

    ex_style = user32.GetWindowLongW(dt.hwnd, -20)
    assert ex_style & 0x10, "WS_EX_ACCEPTFILES not set on top-level HWND"

    # Post real WM_DROPFILES while root.mainloop() is actively running (reproduces real Explorer drop)
    def _post_drops() -> None:
        time.sleep(0.25)
        user32.PostMessageW(dt.hwnd, WM_DROPFILES, make_hdrop(expected_batch_1), 0)
        time.sleep(0.15)
        user32.PostMessageW(dt.hwnd, WM_DROPFILES, make_hdrop(expected_batch_2), 0)

    threading.Thread(target=_post_drops, daemon=True).start()
    root.after(4000, root.destroy)
    root.mainloop()

    assert [str(p) for p in received] == expected_all, f"DnD mismatch: {received}"
    assert not dt.enabled, "WinDropTarget did not detach cleanly on WM_DESTROY"
    print(f"Win32 WM_DROPFILES inside mainloop() verified (HWND={hex(dt.hwnd)}, paths={len(received)}, Unicode OK, clean WM_DESTROY detach OK)")


def _build_threejs_chest_glb(out_path: Path) -> None:
    """Synthesize a glTF 2.0 binary matching the Three.js DarkTreasureChest hierarchy & 3 clips."""
    positions = [0.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.0, 0.4, 0.1]
    buf_chunks = bytearray()
    buffer_views = []
    accessors = []

    def add_accessor(fmt, values, comp_type, acc_type, target=None, min_max=False):
        while len(buf_chunks) % 4 != 0:
            buf_chunks.append(0)
        offset = len(buf_chunks)
        data = struct.pack("<" + fmt * len(values), *values)
        buf_chunks.extend(data)
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target is not None:
            bv["target"] = target
        bv_idx = len(buffer_views)
        buffer_views.append(bv)
        cp = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc_type]
        acc = {
            "bufferView": bv_idx,
            "componentType": comp_type,
            "count": len(values) // cp,
            "type": acc_type,
        }
        if min_max:
            acc["min"] = [min(values[i::cp]) for i in range(cp)]
            acc["max"] = [max(values[i::cp]) for i in range(cp)]
        idx = len(accessors)
        accessors.append(acc)
        return idx

    pos_acc = add_accessor("f", positions, 5126, "VEC3", target=34962, min_max=True)

    def e2q(dx, dy, dz):
        rx, ry, rz = math.radians(dx) / 2, math.radians(dy) / 2, math.radians(dz) / 2
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        return [
            sx * cy * cz + cx * sy * sz,
            cx * sy * cz - sx * cy * sz,
            cx * cy * sz + sx * sy * cz,
            cx * cy * cz - sx * sy * sz,
        ]

    nodes = [
        {"name": "DarkTreasureChest", "children": [1, 5]},
        {"name": "ChestBase", "children": [2, 3, 4, 7]},
        {"name": "LeftHandlePivot", "translation": [-0.628, 0.2952, 0.0], "mesh": 0},
        {"name": "RightHandlePivot", "translation": [0.628, 0.2952, 0.0], "mesh": 0},
        {"name": "RelicPivot", "translation": [0.0, 0.37, 0.02], "mesh": 0},
        {"name": "LidPivot", "translation": [0.0, 0.48, -0.36], "children": [6, 8]},
        {"name": "LatchPivot", "translation": [0.0, 0.012, 0.756], "mesh": 0},
        {"name": "BaseWoodFloor", "translation": [0.0, 0.085, 0.0], "mesh": 0},
        {"name": "LidStave_0", "translation": [0.0, 0.35, 0.37], "mesh": 0},
    ]

    def build_anim(name, tracks):
        samplers, channels = [], []
        for nidx, path, times, vals in tracks:
            in_acc = add_accessor("f", times, 5126, "SCALAR", min_max=True)
            flat = [c for e in vals for c in (e2q(*e) if path == "rotation" else e)]
            out_acc = add_accessor("f", flat, 5126, "VEC4" if path == "rotation" else "VEC3")
            s_idx = len(samplers)
            samplers.append({"input": in_acc, "interpolation": "LINEAR", "output": out_acc})
            channels.append({"sampler": s_idx, "target": {"node": nidx, "path": path}})
        return {"name": name, "samplers": samplers, "channels": channels}

    rX, rY, rZ = 0.0, 0.37, 0.02
    # Put Close first to explicitly test rest-pose recovery when Clip #0 starts open
    animations = [
        build_anim(
            "Close",
            [
                (5, "rotation", [0.0, 0.55, 0.82, 1.5], [[-99, 0, 0], [-48, 0, 0], [0, 0, 0], [0, 0, 0]]),
                (6, "rotation", [0.0, 0.95, 1.18, 1.5], [[-68, 0, 0], [-68, 0, 0], [0, 0, 0], [0, 0, 0]]),
                (2, "rotation", [0.0, 0.80, 0.96, 1.5], [[0, 0, 0], [0, 0, 0], [0, 0, -14], [0, 0, 0]]),
                (3, "rotation", [0.0, 0.80, 0.96, 1.5], [[0, 0, 0], [0, 0, 0], [0, 0, 14], [0, 0, 0]]),
                (4, "translation", [0.0, 0.35, 1.5], [[rX, rY + 0.035, rZ], [rX, rY, rZ], [rX, rY, rZ]]),
                (4, "rotation", [0.0, 0.45, 1.5], [[0, 35, 0], [0, 0, 0], [0, 0, 0]]),
            ],
        ),
        build_anim(
            "Open",
            [
                (6, "rotation", [0.0, 0.35, 2.2], [[0, 0, 0], [-68, 0, 0], [-68, 0, 0]]),
                (5, "rotation", [0.0, 0.85, 1.55, 2.2], [[0, 0, 0], [-52, 0, 0], [-104, 0, 0], [-99, 0, 0]]),
                (2, "rotation", [0.0, 0.55, 1.15, 2.2], [[0, 0, 0], [0, 0, -10], [0, 0, 4], [0, 0, 0]]),
                (3, "rotation", [0.0, 0.55, 1.15, 2.2], [[0, 0, 0], [0, 0, 10], [0, 0, -4], [0, 0, 0]]),
                (4, "translation", [0.0, 1.1, 1.75, 2.2], [[rX, rY, rZ], [rX, rY, rZ], [rX, rY + 0.038, rZ], [rX, rY + 0.035, rZ]]),
                (4, "rotation", [0.0, 1.1, 2.2], [[0, 0, 0], [0, 0, 0], [0, 35, 0]]),
            ],
        ),
        build_anim(
            "Idle_Open",
            [
                (5, "rotation", [0.0, 3.2], [[-99, 0, 0], [-99, 0, 0]]),
                (6, "rotation", [0.0, 3.2], [[-68, 0, 0], [-68, 0, 0]]),
                (4, "translation", [0.0, 0.8, 1.6, 2.4, 3.2], [[rX, rY + 0.035, rZ], [rX, rY + 0.052, rZ], [rX, rY + 0.035, rZ], [rX, rY + 0.022, rZ], [rX, rY + 0.035, rZ]]),
                (4, "rotation", [0.0, 0.8, 1.6, 2.4, 3.2], [[0, 0, 0], [0, 90, 0], [0, 180, 0], [0, 270, 0], [0, 360, 0]]),
            ],
        ),
    ]
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": [{"primitives": [{"attributes": {"POSITION": pos_acc}}]}],
        "animations": animations,
        "buffers": [{"byteLength": len(buf_chunks)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4 != 0:
        jb += b" "
    while len(buf_chunks) % 4 != 0:
        buf_chunks.append(0)
    glb = bytearray()
    glb.extend(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(buf_chunks)))
    glb.extend(struct.pack("<II", len(jb), 0x4E4F534A))
    glb.extend(jb)
    glb.extend(struct.pack("<II", len(buf_chunks), 0x004E4942))
    glb.extend(buf_chunks)
    out_path.write_bytes(glb)


VERIFY_CHEST_CODE = r"""
import json, math, sys
from pathlib import Path
import bpy
from mathutils import Vector
from io_scene_fbx import parse_fbx

glb_path = Path(sys.argv[sys.argv.index("--") + 1])
fbx_path = Path(sys.argv[sys.argv.index("--") + 2])
out_json = Path(sys.argv[sys.argv.index("--") + 3])

# 1. Inspect binary FBX AnimationStacks & rest transforms
root, _ = parse_fbx.parse(str(fbx_path), use_namedtuple=True)
objs_el = next(e for e in root.elems if e.id == b"Objects")
stacks = sorted(e.props[1].decode("utf-8", "replace").split("\x00")[0] for e in objs_el.elems if e.id == b"AnimationStack")
model_rest = {}
for e in objs_el.elems:
    if e.id == b"Model":
        nm = e.props[1].decode("utf-8", "replace").split("\x00")[0]
        props = {}
        for ch in e.elems:
            if ch.id == b"Properties70":
                for p in ch.elems:
                    if p.id == b"P" and p.props[0] in (b"Lcl Translation", b"Lcl Rotation"):
                        props[p.props[0].decode()] = [round(float(x), 4) for x in p.props[4:7]]
        model_rest[nm] = props

# 2. Sample ground truth world-space transforms from GLB at 30fps
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.fps = 30
bpy.context.scene.frame_set(0)
bpy.ops.import_scene.gltf(filepath=str(glb_path), merge_vertices=False, import_shading="NORMALS", bone_heuristic="BLENDER")

check_nodes = ("DarkTreasureChest", "LidPivot", "LatchPivot", "LeftHandlePivot", "RightHandlePivot", "RelicPivot", "LidStave_0")
clip_frames = {"Open": [0, 30, 66], "Close": [0, 22, 45], "Idle_Open": [0, 24, 48, 96]}

def sample_glb(clip_name, frames):
    act = bpy.data.actions[clip_name]
    slots = list(getattr(act, "slots", []))
    for ob in bpy.data.objects:
        if ob.animation_data:
            ob.animation_data.action = None
            for tr in ob.animation_data.nla_tracks:
                tr.mute = True
            for sl in slots:
                if sl.target_id_type == "OBJECT" and sl.name_display == ob.name:
                    ob.animation_data.action = act
                    ob.animation_data.action_slot = sl
                    break
    # Reset non-animated in this clip back to clean rest
    if clip_name == "Idle_Open":
        for nm in ("LeftHandlePivot", "RightHandlePivot"):
            bpy.data.objects[nm].rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    res = {}
    for f in frames:
        bpy.context.scene.frame_set(f, subframe=0.0)
        frame_data = {}
        for nm in check_nodes:
            ob = bpy.data.objects[nm]
            pts = [list(ob.matrix_world @ v.co) for v in ob.data.vertices] if ob.type == "MESH" else []
            frame_data[nm] = (list(ob.matrix_world.to_translation()), pts)
        res[f] = frame_data
    return res

gt = {c: sample_glb(c, fs) for c, fs in clip_frames.items()}

# 3. Re-import FBX and compare world-space node origins & mesh vertex positions across ALL 3 clips
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.fps = 30
bpy.ops.import_scene.fbx(filepath=str(fbx_path), use_anim=True)

errors = {}
for clip_name, frames in clip_frames.items():
    f0 = None
    for ob in bpy.data.objects:
        if ob.animation_data:
            ob.animation_data.action = None
        match = bpy.data.actions.get(f"{ob.name}|{clip_name}")
        if match:
            if not ob.animation_data:
                ob.animation_data_create()
            ob.animation_data.action = match
            if getattr(match, "slots", None) and len(match.slots) > 0:
                ob.animation_data.action_slot = match.slots[0]
            if f0 is None:
                f0 = match.frame_range[0]
    max_pos = 0.0
    max_vert = 0.0
    for f in frames:
        bpy.context.scene.frame_set(int(f0 + f), subframe=0.0)
        for nm in check_nodes:
            gt_p, gt_pts = gt[clip_name][f][nm]
            ob = bpy.data.objects[nm]
            p = ob.matrix_world.to_translation()
            perr = (p - Vector(gt_p)).length
            max_pos = max(max_pos, perr)
            if ob.type == "MESH" and gt_pts:
                for v, gvp in zip(ob.data.vertices, gt_pts):
                    verr = ((ob.matrix_world @ v.co) - Vector(gvp)).length
                    max_vert = max(max_vert, verr)
    errors[clip_name] = {"max_pos_err": round(max_pos, 6), "max_vert_err": round(max_vert, 6)}

out_json.write_text(json.dumps({"stacks": stacks, "model_rest": model_rest, "errors": errors}, indent=2), encoding="utf-8")
"""


def verify_multinode_threejs_animations(tmp_p: Path) -> None:
    chest_glb = tmp_p / "dark_treasure_chest.glb"
    chest_out_root = tmp_p / "out_chest"
    # Default per-model subfolder wrapping places output under out_chest/dark_treasure_chest/
    chest_fbx = chest_out_root / "dark_treasure_chest" / "dark_treasure_chest.fbx"
    unity_script = chest_out_root / "dark_treasure_chest" / "Editor" / "dark_treasure_chest_AutoAnimator.cs"
    verify_script = tmp_p / "verify_chest.py"
    report_json = tmp_p / "chest_verify.json"

    _build_threejs_chest_glb(chest_glb)
    verify_script.write_text(VERIFY_CHEST_CODE, encoding="utf-8")

    r_conv = subprocess.run(
        [
            str(CONVERTER_EXE),
            "--cli",
            "--blender",
            str(BLENDER_EXE),
            "-i",
            str(chest_glb),
            "-o",
            str(chest_out_root),
            "--preset",
            "unity",
            "--unity-animator",
        ],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print(r_conv.stdout)
    assert r_conv.returncode == 0 and chest_fbx.exists(), f"Chest FBX conversion or subfolder packaging failed: {r_conv.stderr}"
    assert unity_script.exists(), f"Unity Auto-Animator Editor script missing: {unity_script}"
    cs_text = unity_script.read_text(encoding="utf-8")
    assert (
        "#if UNITY_EDITOR" in cs_text
        and "OnPreprocessAnimation" in cs_text
        and "loopTime = true" in cs_text
        and "InitializeOnLoadMethod" in cs_text
        and "AnimatorController.CreateAnimatorControllerAtPath" in cs_text
        and "dark_treasure_chest.fbx" in cs_text
        and "AssetDatabase.DeleteAsset(controllerPath)" not in cs_text
    ), "Generated Unity Auto-Animator C# script missing expected constructs or deletes controller GUID"

    r_ver = subprocess.run(
        [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(verify_script), "--", str(chest_glb), str(chest_fbx), str(report_json)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r_ver.returncode == 0, f"Chest verify script failed: {r_ver.stderr}\n{r_ver.stdout}"

    data = json.loads(report_json.read_text(encoding="utf-8"))
    print("Chest FBX AnimationStacks:", data["stacks"])
    print("Chest Native Y-Up Root Rest:", data["model_rest"].get("DarkTreasureChest"))
    print("Chest LidPivot Rest:", data["model_rest"].get("LidPivot"))
    print("Chest RelicPivot Rest:", data["model_rest"].get("RelicPivot"))
    print("Chest World-Space Errors:", json.dumps(data["errors"], ensure_ascii=False))
    assert data["stacks"] == ["Close", "Idle_Open", "Open"], (
        f"Expected exactly 3 unified AnimationStacks ['Close', 'Idle_Open', 'Open'], got {data['stacks']}"
    )
    # Verify native Y-Up export: root DarkTreasureChest has ZERO -90 X rotation!
    root_rot = data["model_rest"]["DarkTreasureChest"].get("Lcl Rotation", [0.0, 0.0, 0.0])
    assert max(abs(x) for x in root_rot) < 1e-2, f"Root DarkTreasureChest should have zero rotation (native Y-Up), got {root_rot}"

    # Verify exact closed rest pose in native Y-Up (LidPivot=[0, 0.48, -0.36], RelicPivot=[0, 0.37, 0.02])
    lid_rest_t = data["model_rest"]["LidPivot"].get("Lcl Translation")
    assert lid_rest_t is not None and abs(lid_rest_t[1] - 0.48) < 1e-3 and abs(lid_rest_t[2] - (-0.36)) < 1e-3, (
        f"LidPivot rest translation should be native Y-Up [0, 0.48, -0.36], got {lid_rest_t}"
    )
    relic_rest_t = data["model_rest"]["RelicPivot"].get("Lcl Translation")
    assert relic_rest_t is not None and abs(relic_rest_t[1] - 0.37) < 1e-3 and abs(relic_rest_t[2] - 0.02) < 1e-3, (
        f"RelicPivot rest translation should be native Y-Up [0, 0.37, 0.02], got {relic_rest_t}"
    )
    lid_rest_r = data["model_rest"]["LidPivot"].get("Lcl Rotation", [0.0, 0.0, 0.0])
    assert max(abs(x) for x in lid_rest_r) < 1e-2, f"LidPivot rest rotation should be closed (0,0,0), got {lid_rest_r}"

    for clip_name, err in data["errors"].items():
        assert err["max_pos_err"] < 1e-3, f"{clip_name} node position error too large: {err}"
        assert err["max_vert_err"] < 1e-3, f"{clip_name} world vertex error too large: {err}"


GEN_AND_CHECK_FLAME_CODE = r"""
import json, sys
from pathlib import Path
import bpy
from io_scene_fbx import parse_fbx

mode = sys.argv[sys.argv.index("--") + 1]
target_path = Path(sys.argv[sys.argv.index("--") + 2])

if mode == "gen":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 30
    bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.18, depth=0.55, location=(0, 0, 0.275))
    flame = bpy.context.active_object
    flame.name = "VFX_FlameOuter"
    flame.shape_key_add(name="Basis", from_mix=False)
    sk = flame.shape_key_add(name="FlameFlicker", from_mix=False)
    for v in sk.data:
        if v.co.z > 0:
            v.co.z += 0.22
            v.co.x += 0.06

    mat = bpy.data.materials.new("VFX_FlameMat")
    mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (1.0, 0.4, 0.05, 1.0)
    bsdf.inputs["Emission Color"].default_value = (1.0, 0.5, 0.08, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 2.5
    flame.data.materials.append(mat)

    flame.scale = (1.0, 1.0, 1.0); flame.keyframe_insert("scale", frame=0)
    flame.scale = (1.05, 1.05, 1.25); flame.keyframe_insert("scale", frame=15)
    flame.scale = (1.0, 1.0, 1.0); flame.keyframe_insert("scale", frame=30)
    sk.value = 0.0; sk.keyframe_insert("value", frame=0)
    sk.value = 1.0; sk.keyframe_insert("value", frame=15)
    sk.value = 0.0; sk.keyframe_insert("value", frame=30)

    bpy.ops.export_scene.gltf(filepath=str(target_path), export_format="GLB", export_animations=True, export_morph=True)
else:
    out_json = Path(sys.argv[sys.argv.index("--") + 3])
    root, _ = parse_fbx.parse(str(target_path), use_namedtuple=True)
    objs_el = next(e for e in root.elems if e.id == b"Objects")
    conns_el = next(e for e in root.elems if e.id == b"Connections")
    stacks = [e.props[1].decode("utf-8", "replace").split("\x00")[0] for e in objs_el.elems if e.id == b"AnimationStack"]
    curve_nodes = {e.props[0]: e.props[1].decode("utf-8", "replace").split("\x00")[0] for e in objs_el.elems if e.id == b"AnimationCurveNode"}
    has_deform_percent = False
    for c in conns_el.elems:
        if len(c.props) > 3 and c.props[3] == b"DeformPercent" and c.props[1] in curve_nodes:
            has_deform_percent = True
    out_json.write_text(json.dumps({"stacks": stacks, "has_deform_percent": has_deform_percent}, indent=2), encoding="utf-8")
"""


def verify_stylized_flame_vfx(tmp_p: Path) -> None:
    flame_script = tmp_p / "flame_vfx.py"
    flame_glb = tmp_p / "stylized_flame.glb"
    flame_fbx = tmp_p / "out_flame" / "stylized_flame.fbx"
    flame_report = tmp_p / "flame_report.json"

    flame_script.write_text(GEN_AND_CHECK_FLAME_CODE, encoding="utf-8")

    r_gen = subprocess.run(
        [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(flame_script), "--", "gen", str(flame_glb)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r_gen.returncode == 0 and flame_glb.exists(), f"Flame GLB gen failed: {r_gen.stderr}"

    r_conv = subprocess.run(
        [str(CONVERTER_EXE), "--cli", "--blender", str(BLENDER_EXE), "-i", str(flame_glb), "-o", str(flame_fbx), "--preset", "unity", "--material-manifest"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print(r_conv.stdout)
    assert r_conv.returncode == 0 and flame_fbx.exists(), f"Flame FBX conv failed: {r_conv.stderr}"

    r_chk = subprocess.run(
        [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(flame_script), "--", "check", str(flame_fbx), str(flame_report)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r_chk.returncode == 0, f"Flame FBX check failed: {r_chk.stderr}"
    fdata = json.loads(flame_report.read_text(encoding="utf-8"))
    print("Flame FBX Check:", json.dumps(fdata, ensure_ascii=False))
    assert len(fdata["stacks"]) == 1, f"Expected 1 unified AnimationStack for flame VFX, got {fdata['stacks']}"
    assert fdata["has_deform_percent"], "Expected BlendShape/MorphTarget DeformPercent animation curve in flame FBX"


def verify_cli_prompt_and_version() -> None:
    r_ver = subprocess.run([str(CONVERTER_EXE), "--version"], capture_output=True, text=True, errors="replace")
    print("CLI --version:", r_ver.stdout.strip())
    assert r_ver.returncode == 0 and "1.7.0" in r_ver.stdout, f"Unexpected --version output: {r_ver.stdout}"

    r_pr = subprocess.run([str(CONVERTER_EXE), "--print-prompt"], capture_output=True, text=True, errors="replace")
    assert (
        r_pr.returncode == 0
        and "GLTFExporter" in r_pr.stdout
        and "morphTargetInfluences" in r_pr.stdout
        and "Anti-Clipping" in r_pr.stdout
        and "Z-Fighting" in r_pr.stdout
        and "VFX_FireSocket" in r_pr.stdout
    ), f"Unexpected --print-prompt output (code={r_pr.returncode}, len={len(r_pr.stdout)})"
    print(f"CLI --print-prompt verified ({len(r_pr.stdout)} chars)")


def _make_tiny_png(rgba: tuple[int, int, int, int]) -> bytes:
    w, h = 4, 4
    raw = b"".join(b"\x00" + bytes(rgba) * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def verify_vertex_color_and_transparent_vfx(tmp_p: Path, inspect_script: Path) -> None:
    """
    Regression test for:
      1) Three.js `vertexColors: true` + `map` + tint (`Mat_Coin3D`) not dropping its texture in FBX.
      2) Three.js transparent emissive double-sided VFX (`Mat_VFXRay`) exporting accurate metadata
         and Unity Auto-Material restoration C# specs (Transparent + Cull Off + HDR Emission).
    """
    glb_path = tmp_p / "coins_and_vfx.glb"
    out_root = tmp_p / "out_coins_vfx"
    fbx_path = out_root / "coins_and_vfx" / "coins_and_vfx.fbx"
    mat_json = out_root / "coins_and_vfx" / "coins_and_vfx_materials.json"
    unity_cs = out_root / "coins_and_vfx" / "Editor" / "coins_and_vfx_AutoAnimator.cs"
    ins_report = tmp_p / "coins_vfx_inspect.json"

    pos = [0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.5, 0.0]
    uv = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0]
    col = [0.6, 0.5, 0.4, 0.8, 0.7, 0.6, 1.0, 0.9, 0.8]
    png_gold = _make_tiny_png((215, 165, 65, 255))
    png_ray = _make_tiny_png((255, 220, 120, 140))

    buf = bytearray()
    bvs = []
    accs = []

    def add_bv(data: bytes, tgt=None) -> int:
        while len(buf) % 4:
            buf.append(0)
        off = len(buf)
        buf.extend(data)
        bv = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if tgt is not None:
            bv["target"] = tgt
        bvs.append(bv)
        return len(bvs) - 1

    def add_acc(vals: list[float], at: str, tgt=None, mm=False) -> int:
        bvi = add_bv(struct.pack("<" + "f" * len(vals), *vals), tgt)
        cp = {"VEC2": 2, "VEC3": 3}[at]
        a = {"bufferView": bvi, "componentType": 5126, "count": len(vals) // cp, "type": at}
        if mm:
            a["min"] = [min(vals[i::cp]) for i in range(cp)]
            a["max"] = [max(vals[i::cp]) for i in range(cp)]
        accs.append(a)
        return len(accs) - 1

    pa = add_acc(pos, "VEC3", 34962, True)
    ua = add_acc(uv, "VEC2", 34962)
    ca = add_acc(col, "VEC3", 34962)
    bv_gold = add_bv(png_gold)
    bv_ray = add_bv(png_ray)

    gltf = {
        "asset": {"version": "2.0"},
        "extensionsUsed": ["KHR_materials_emissive_strength"],
        "scene": 0,
        "scenes": [{"nodes": [0, 1, 2]}],
        "nodes": [
            {"name": "Treasure_Coins3D", "mesh": 0},
            {"name": "VFX_RayMesh_0", "mesh": 1},
            {"name": "Treasure_SolidGoldCoins", "mesh": 2},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": pa, "TEXCOORD_0": ua, "COLOR_0": ca}, "material": 0}]},
            {"primitives": [{"attributes": {"POSITION": pa, "TEXCOORD_0": ua}, "material": 1}]},
            {"primitives": [{"attributes": {"POSITION": pa, "TEXCOORD_0": ua, "COLOR_0": ca}, "material": 2}]},
        ],
        "images": [
            {"name": "GoldCoinTex", "bufferView": bv_gold, "mimeType": "image/png"},
            {"name": "LightRayTex", "bufferView": bv_ray, "mimeType": "image/png"},
        ],
        "textures": [{"source": 0}, {"source": 1}],
        "materials": [
            {
                "name": "Mat_Coin3D",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "baseColorFactor": [1.0, 0.88, 0.47, 1.0],
                    "metallicFactor": 0.96,
                    "roughnessFactor": 0.22,
                },
            },
            {
                "name": "Mat_VFXRay",
                "alphaMode": "BLEND",
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 1},
                    "baseColorFactor": [1.0, 1.0, 1.0, 0.58],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.2,
                },
                "emissiveTexture": {"index": 1},
                "emissiveFactor": [1.0, 0.81, 0.36],
                "extensions": {"KHR_materials_emissive_strength": {"emissiveStrength": 1.85}},
            },
            {
                "name": "Mat_SolidVertexColorGold",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.93, 0.58, 0.065, 1.0],
                    "metallicFactor": 0.96,
                    "roughnessFactor": 0.22,
                },
            },
        ],
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": bvs,
        "accessors": accs,
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    while len(buf) % 4:
        buf.append(0)
    glb_path.write_bytes(
        struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(buf))
        + struct.pack("<II", len(jb), 0x4E4F534A)
        + jb
        + struct.pack("<II", len(buf), 0x004E4942)
        + buf
    )

    r_conv = subprocess.run(
        [
            str(CONVERTER_EXE),
            "--cli",
            "--blender",
            str(BLENDER_EXE),
            "-i",
            str(glb_path),
            "-o",
            str(out_root),
            "--preset",
            "unity",
            "--extract-textures",
            "--material-manifest",
            "--unity-animator",
        ],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print(r_conv.stdout)
    assert r_conv.returncode == 0 and fbx_path.exists(), f"Coins/VFX conversion failed: {r_conv.stderr}"

    r_ins = subprocess.run(
        [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(inspect_script), "--", str(fbx_path), str(ins_report)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r_ins.returncode == 0, f"Coins/VFX inspect failed: {r_ins.stderr}"
    bin_fbx = json.loads(ins_report.read_text(encoding="utf-8"))["binary_fbx"]
    tex_names = sorted(Path(t["relative_filename"]).name for t in bin_fbx["textures"])
    print("Coins/VFX FBX Embedded Textures:", tex_names)
    assert "GoldCoinTex.png" in tex_names, f"Vertex-colored Mat_Coin3D dropped its GoldCoinTex in FBX! Got: {tex_names}"
    assert "LightRayTex.png" in tex_names, f"Mat_VFXRay dropped its LightRayTex in FBX! Got: {tex_names}"

    # Verify materials.json captured real tint, solid vertex-color gold (NOT 0.8 gray!), alpha=0.58, emission
    mats_by_name = {m["name"]: m for m in json.loads(mat_json.read_text(encoding="utf-8"))}
    coin_m = mats_by_name["Mat_Coin3D"]
    solid_vc_m = mats_by_name["Mat_SolidVertexColorGold"]
    vfx_m = mats_by_name["Mat_VFXRay"]
    assert coin_m["textures"].get("Base Color") == ["GoldCoinTex.png"], f"Missing coin Base Color texture in manifest: {coin_m}"
    assert coin_m.get("uses_vertex_color") is True, f"Mat_Coin3D missing uses_vertex_color=True: {coin_m}"
    assert abs(coin_m["pbr"]["Base Color"][2] - 0.47) < 0.02, f"Coin tint lost in manifest: {coin_m}"
    assert solid_vc_m.get("uses_vertex_color") is True, f"Mat_SolidVertexColorGold missing uses_vertex_color=True: {solid_vc_m}"
    assert abs(solid_vc_m["pbr"]["Base Color"][0] - 0.93) < 0.02 and abs(solid_vc_m["pbr"]["Base Color"][2] - 0.065) < 0.02, (
        f"Solid vertex-color material collapsed to 0.8 gray! Got: {solid_vc_m['pbr']['Base Color']}"
    )
    solid_fbx_diff = bin_fbx["materials"]["Mat_SolidVertexColorGold"]["diffuse_color"]
    assert solid_fbx_diff is not None and solid_fbx_diff[0] > 0.85 and solid_fbx_diff[2] < 0.15, (
        f"FBX DiffuseColor for solid vertex-color material collapsed to gray: {solid_fbx_diff}"
    )
    assert vfx_m["is_transparent"] is True and vfx_m["double_sided"] is True, f"VFX transparent/double_sided wrong: {vfx_m}"
    assert abs(vfx_m["pbr"]["Alpha"] - 0.58) < 0.02, f"VFX alpha opacity lost: {vfx_m}"
    assert abs(vfx_m["pbr"]["Emission Strength"] - 1.85) < 0.02, f"VFX emission strength lost: {vfx_m}"

    # Verify Unity Auto-Setup C# script includes pipeline-aware VertexColor PBR & TransparentEmissiveVFX shaders
    assert unity_cs.exists(), f"Unity Auto-Setup C# script missing: {unity_cs}"
    cs = unity_cs.read_text(encoding="utf-8")
    assert "Mat_Coin3D" in cs and "GoldCoinTex.png" in cs, "Unity C# missing Mat_Coin3D spec"
    for token in (
        "Mat_VFXRay",
        "Mat_SolidVertexColorGold",
        "LightRayTex.png",
        "SMB_URP_LitVertexColor.shader",
        "SMB_BuiltIn_LitVertexColor.shader",
        "SMB_URP_TransparentEmissiveVFX.shader",
        "SMB_BuiltIn_TransparentEmissiveVFX.shader",
        "SRGBToLinear(input.color.rgb)",
        "Universal Render Pipeline/Complex Lit",
        "SpecVersionTag",
        "_BlendModePreserveSpecular",
        'DisableKeyword("_ALPHAPREMULTIPLY_ON")',
        "ShadowCastingMode.Off",
        "alphaIsTransparency = true",
    ):
        assert token in cs, f"Unity C# missing `{token}`"
    print("VertexColors solid+textured PBR shader + Transparent Emissive VFX shader generation verified!")


CHECK_PNG_PIXEL_CODE = r"""
import json, sys
from pathlib import Path
import bpy

paths = sys.argv[sys.argv.index("--") + 1 : -1]
out_json = Path(sys.argv[-1])
res = {}
for p in paths:
    img = bpy.data.images.load(p)
    px = list(img.pixels[:4])
    res[Path(p).name] = [round(float(x), 4) for x in px]
out_json.write_text(json.dumps(res, indent=2), encoding="utf-8")
"""


def verify_full_pbr_orm_repacking(tmp_p: Path) -> None:
    """
    Verify glTF ORM (R=AO, G=Roughness, B=Metallic) + KHR_texture_transform (UV tiling/offset)
    + normalScale are accurately repacked into Unity `_MetallicSmoothness.png` (R=Metallic, A=1-Roughness)
    and `_AO.png`, even when --extract-textures is NOT explicitly passed alongside --unity-animator.
    """
    glb_path = tmp_p / "full_pbr_orm.glb"
    out_root = tmp_p / "out_full_pbr"
    model_dir = out_root / "full_pbr_orm"
    fbx_path = model_dir / "full_pbr_orm.fbx"
    tex_dir = model_dir / "full_pbr_orm_textures"
    mat_json = model_dir / "full_pbr_orm_materials.json"
    unity_cs = model_dir / "Editor" / "full_pbr_orm_AutoAnimator.cs"
    px_script = tmp_p / "check_px.py"
    px_report = tmp_p / "px_report.json"

    pos = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    nrm = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 1.0]
    uv = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0]
    p_alb = _make_tiny_png((200, 150, 100, 255))
    # ORM: R=AO(180/255=0.706), G=Roughness(128/255=0.502), B=Metallic(230/255=0.902)
    p_orm = _make_tiny_png((180, 128, 230, 255))
    p_nrm = _make_tiny_png((128, 128, 255, 255))

    buf = bytearray()
    bvs = []
    accs = []

    def add_bv(data: bytes, tgt=None) -> int:
        while len(buf) % 4:
            buf.append(0)
        off = len(buf)
        buf.extend(data)
        bv = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if tgt is not None:
            bv["target"] = tgt
        bvs.append(bv)
        return len(bvs) - 1

    def add_acc(vals: list[float], at: str, tgt=None, mm=False) -> int:
        bvi = add_bv(struct.pack("<" + "f" * len(vals), *vals), tgt)
        cp = {"VEC2": 2, "VEC3": 3}[at]
        a = {"bufferView": bvi, "componentType": 5126, "count": len(vals) // cp, "type": at}
        if mm:
            a["min"] = [min(vals[i::cp]) for i in range(cp)]
            a["max"] = [max(vals[i::cp]) for i in range(cp)]
        accs.append(a)
        return len(accs) - 1

    pa = add_acc(pos, "VEC3", 34962, True)
    na = add_acc(nrm, "VEC3", 34962)
    ua = add_acc(uv, "VEC2", 34962)
    b0, b1, b2 = add_bv(p_alb), add_bv(p_orm), add_bv(p_nrm)
    xform = {"KHR_texture_transform": {"scale": [2.5, 1.8], "offset": [0.1, 0.2]}}

    gltf = {
        "asset": {"version": "2.0"},
        "extensionsUsed": ["KHR_texture_transform"],
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "FullPBRMesh", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": pa, "NORMAL": na, "TEXCOORD_0": ua}, "material": 0}]}],
        "images": [
            {"name": "AlbTex", "bufferView": b0, "mimeType": "image/png"},
            {"name": "OrmTex", "bufferView": b1, "mimeType": "image/png"},
            {"name": "NrmTex", "bufferView": b2, "mimeType": "image/png"},
        ],
        "textures": [{"source": 0}, {"source": 1}, {"source": 2}],
        "materials": [
            {
                "name": "Mat_FullPBR",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0, "extensions": xform},
                    "metallicRoughnessTexture": {"index": 1, "extensions": xform},
                    "metallicFactor": 0.90,
                    "roughnessFactor": 0.84,
                },
                "occlusionTexture": {"index": 1, "strength": 0.75, "extensions": xform},
                "normalTexture": {"index": 2, "scale": 0.35, "extensions": xform},
            }
        ],
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": bvs,
        "accessors": accs,
    }
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4:
        jb += b" "
    while len(buf) % 4:
        buf.append(0)
    glb_path.write_bytes(
        struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(buf))
        + struct.pack("<II", len(jb), 0x4E4F534A)
        + jb
        + struct.pack("<II", len(buf), 0x004E4942)
        + buf
    )

    # Deliberately omit --extract-textures to verify --unity-animator auto-materializes PBR maps
    r_conv = subprocess.run(
        [
            str(CONVERTER_EXE),
            "--cli",
            "--blender",
            str(BLENDER_EXE),
            "-i",
            str(glb_path),
            "-o",
            str(out_root),
            "--preset",
            "unity",
            "--material-manifest",
            "--unity-animator",
        ],
        capture_output=True,
        text=True,
        errors="replace",
    )
    print(r_conv.stdout)
    assert r_conv.returncode == 0 and fbx_path.exists(), f"Full PBR conversion failed: {r_conv.stderr}"

    mats = {m["name"]: m for m in json.loads(mat_json.read_text(encoding="utf-8"))}
    m = mats["Mat_FullPBR"]
    print("FullPBR Manifest:", json.dumps(m, ensure_ascii=False))
    assert m["uv_scale"] == [2.5, 1.8], f"Expected uv_scale [2.5, 1.8], got {m['uv_scale']}"
    assert abs(m["uv_offset"][0] - 0.1) < 1e-3 and abs(m["uv_offset"][1] - (-1.0)) < 1e-3, f"Unexpected uv_offset: {m['uv_offset']}"
    assert abs(m["normal_scale"] - 0.35) < 1e-3, f"Expected normal_scale 0.35, got {m['normal_scale']}"
    assert abs(m["pbr"]["Occlusion Strength"] - 0.75) < 1e-3, f"Expected Occlusion Strength 0.75, got {m['pbr']}"

    ms_name = m["textures"]["Unity_MetallicSmoothness"][0]
    ao_name = m["textures"]["Occlusion"][0]
    ms_path = tex_dir / ms_name
    ao_path = tex_dir / ao_name
    assert ms_path.is_file() and ao_path.is_file(), f"Missing repacked PBR maps: {ms_path}, {ao_path}"

    # Verify exact channel math inside the repacked PNGs!
    px_script.write_text(CHECK_PNG_PIXEL_CODE, encoding="utf-8")
    r_px = subprocess.run(
        [str(BLENDER_EXE), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(px_script), "--", str(ms_path), str(ao_path), str(px_report)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r_px.returncode == 0, f"Pixel check failed: {r_px.stderr}"
    px_data = json.loads(px_report.read_text(encoding="utf-8"))
    print("Repacked PNG Pixels:", json.dumps(px_data))
    ms_px = px_data[ms_name]
    ao_px = px_data[ao_name]
    expected_met = (230 / 255.0) * 0.90  # ~0.8118
    expected_smooth = 1.0 - (128 / 255.0) * 0.84  # ~0.5784
    expected_ao = 180 / 255.0  # ~0.7059
    assert abs(ms_px[0] - expected_met) < 0.02, f"Metallic channel R mismatch: got {ms_px[0]}, expected {expected_met}"
    assert abs(ms_px[3] - expected_smooth) < 0.02, f"Smoothness channel A mismatch: got {ms_px[3]}, expected {expected_smooth}"
    assert abs(ao_px[0] - expected_ao) < 0.02, f"AO channel R mismatch: got {ao_px[0]}, expected {expected_ao}"

    # Verify Unity C# script wires MetallicSmoothness, AO, Linear sRGB=false, UV tiling, BumpScale, LinearToSrgbColor
    cs = unity_cs.read_text(encoding="utf-8")
    for token in (ms_name, ao_name, "_MetallicGlossMap", "_OcclusionMap", "_BumpScale", "sRGBTexture = false", "LinearToSrgbColor", "2.5000f, 1.8000f"):
        assert token in cs, f"Unity C# missing `{token}`"
    print("Full PBR ORM repacking (MetallicSmoothness R/A + AO + UV Tiling + NormalScale + Linear sRGB=false) verified!")


if __name__ == "__main__":
    sys.exit(main())
