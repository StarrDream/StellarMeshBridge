"""End-to-end verification test for StellarMeshBridge.exe (v1.1.0)."""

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
            [str(CONVERTER_EXE), "--cli", "-i", str(glb_path), "-o", str(obj_path), "--format", "obj"],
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


if __name__ == "__main__":
    sys.exit(main())
