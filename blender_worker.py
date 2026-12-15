"""
Headless Blender worker script for high-fidelity 3D model conversion.
Invoked via:
    blender --background --factory-startup --python blender_worker.py -- --config job.json

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations
import json
import math
import os
import re
import struct
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector


def parse_args() -> dict:
    if "--" not in sys.argv:
        raise ValueError("Missing `--` separator for Blender worker arguments.")
    argv = sys.argv[sys.argv.index("--") + 1 :]
    if "--config" not in argv:
        raise ValueError("Missing `--config <path>` argument.")
    cfg_path = Path(argv[argv.index("--config") + 1])
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def filter_operator_kwargs(operator, kwargs: dict) -> dict:
    """Only pass keyword arguments actually supported by the current Blender version."""
    try:
        valid_keys = set(operator.get_rna_type().properties.keys())
    except Exception:
        return kwargs
    return {k: v for k, v in kwargs.items() if k in valid_keys}


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return cleaned or "texture"


def cleanup_importer_helpers() -> None:
    """
    Remove Blender glTF importer's viewport-only helper meshes (such as the
    hidden `glTF_not_exported` collection containing `Icosphere` bone shapes)
    so they are never exported as stray meshes into Unity/Unreal/Godot.
    """
    helper_col = bpy.data.collections.get("glTF_not_exported")
    if not helper_col:
        return

    helper_objs = list(helper_col.objects)
    helper_obj_set = set(helper_objs)

    for arm in bpy.data.objects:
        if arm.type == "ARMATURE" and getattr(arm, "pose", None):
            for pb in arm.pose.bones:
                if getattr(pb, "custom_shape", None) in helper_obj_set:
                    pb.custom_shape = None

    for obj in helper_objs:
        # Only delete objects that belong solely to glTF_not_exported
        other_cols = [c for c in obj.users_collection if c != helper_col]
        if not other_cols:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and getattr(data, "users", 0) == 0 and isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)

    try:
        bpy.data.collections.remove(helper_col)
    except Exception:
        pass


def read_gltf_rest_transforms(input_path: Path) -> dict[str, tuple[Vector, Quaternion, Vector]]:
    """
    Parse a .glb / .gltf file's JSON to obtain exact rest-pose local TRS
    (in Blender Z-up coordinates) for uniquely named nodes.
    Prevents Blender's glTF importer from leaving Clip #0's active frame
    baked into the model's rest transforms.
    """
    ext = input_path.suffix.lower()
    if ext not in (".glb", ".gltf"):
        return {}
    try:
        raw = input_path.read_bytes()
        if ext == ".glb":
            if len(raw) < 20 or raw[:4] != b"glTF":
                return {}
            json_len = struct.unpack_from("<I", raw, 12)[0]
            chunk_type = raw[16:20]
            if chunk_type != b"JSON" or 20 + json_len > len(raw):
                return {}
            gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
        else:
            gltf = json.loads(raw.decode("utf-8"))
    except Exception:
        return {}

    nodes = gltf.get("nodes") or []
    name_counts: dict[str, int] = {}
    for node in nodes:
        nm = node.get("name")
        if nm:
            name_counts[nm] = name_counts.get(nm, 0) + 1

    # Similarity matrix mapping glTF Y-up (x, y, z) -> Blender Z-up (x, -z, y)
    c_mat = Matrix(
        (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 0.0, -1.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        )
    )
    c_inv = c_mat.inverted()

    rest_map: dict[str, tuple[Vector, Quaternion, Vector]] = {}
    for node in nodes:
        nm = node.get("name")
        if not nm or name_counts.get(nm, 0) != 1:
            continue
        if "matrix" in node and len(node["matrix"]) == 16:
            m_vals = node["matrix"]
            # glTF matrix is column-major
            m_gltf = Matrix(
                (
                    (m_vals[0], m_vals[4], m_vals[8], m_vals[12]),
                    (m_vals[1], m_vals[5], m_vals[9], m_vals[13]),
                    (m_vals[2], m_vals[6], m_vals[10], m_vals[14]),
                    (m_vals[3], m_vals[7], m_vals[11], m_vals[15]),
                )
            )
            m_bl = c_mat @ m_gltf @ c_inv
            loc_bl, quat_bl, scale_bl = m_bl.decompose()
            rest_map[nm] = (loc_bl, quat_bl, scale_bl)
        else:
            t = node.get("translation", [0.0, 0.0, 0.0])
            r = node.get("rotation", [0.0, 0.0, 0.0, 1.0])  # glTF [x, y, z, w]
            s = node.get("scale", [1.0, 1.0, 1.0])
            loc_bl = Vector((float(t[0]), -float(t[2]), float(t[1])))
            quat_bl = Quaternion((float(r[3]), float(r[0]), -float(r[2]), float(r[1]))).normalized()
            scale_bl = Vector((float(s[0]), float(s[2]), float(s[1])))
            rest_map[nm] = (loc_bl, quat_bl, scale_bl)

    return rest_map


def import_model(input_path: Path) -> None:
    ext = input_path.suffix.lower()
    if ext in (".glb", ".gltf"):
        # Standard 30fps aligns game-engine animation durations (0.1s multiples) to exact integer frames
        bpy.context.scene.render.fps = 30
        bpy.context.scene.render.fps_base = 1.0
        bpy.context.scene.frame_set(0)
        op = bpy.ops.import_scene.gltf
        kwargs = filter_operator_kwargs(
            op,
            {
                "filepath": str(input_path),
                "merge_vertices": False,
                "import_shading": "NORMALS",
                "bone_heuristic": "BLENDER",
                "import_webp_texture": True,
            },
        )
        op(**kwargs)
        cleanup_importer_helpers()
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            op = bpy.ops.wm.obj_import
            op(**filter_operator_kwargs(op, {"filepath": str(input_path)}))
        else:
            op = bpy.ops.import_scene.obj
            op(**filter_operator_kwargs(op, {"filepath": str(input_path)}))
    elif ext == ".fbx":
        op = bpy.ops.import_scene.fbx
        kwargs = filter_operator_kwargs(
            op,
            {
                "filepath": str(input_path),
                "use_custom_normals": True,
                "use_anim": True,
                "ignore_leaf_bones": False,
                "automatic_bone_orientation": False,
            },
        )
        op(**kwargs)
    else:
        raise ValueError(f"不支持的输入格式: {ext}")


def inspect_scene() -> dict:
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]

    total_verts = 0
    total_polys = 0
    total_tris = 0
    shape_key_names: list[str] = []
    has_uv = False
    has_vcolor = False

    for obj in meshes:
        mesh = obj.data
        total_verts += len(mesh.vertices)
        total_polys += len(mesh.polygons)
        for poly in mesh.polygons:
            total_tris += max(0, len(poly.vertices) - 2)
        if getattr(mesh, "uv_layers", None) and len(mesh.uv_layers) > 0:
            has_uv = True
        if getattr(mesh, "color_attributes", None) and len(mesh.color_attributes) > 0:
            has_vcolor = True
        if mesh.shape_keys and len(mesh.shape_keys.key_blocks) > 1:
            for kb in mesh.shape_keys.key_blocks[1:]:
                if kb.name not in shape_key_names:
                    shape_key_names.append(kb.name)

    total_bones = sum(len(a.data.bones) for a in armatures)

    actions_info = []
    for act in bpy.data.actions:
        f_start, f_end = act.frame_range
        actions_info.append(
            {
                "name": act.name,
                "frame_start": round(float(f_start), 2),
                "frame_end": round(float(f_end), 2),
            }
        )

    images_info = []
    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node"):
            continue
        images_info.append(
            {
                "name": img.name,
                "size": [int(img.size[0]), int(img.size[1])],
                "packed": img.packed_file is not None,
            }
        )

    return {
        "blender_version": bpy.app.version_string,
        "mesh_count": len(meshes),
        "vertex_count": total_verts,
        "polygon_count": total_polys,
        "triangle_count": total_tris,
        "has_uv": has_uv,
        "has_vertex_colors": has_vcolor,
        "armature_count": len(armatures),
        "bone_count": total_bones,
        "shape_key_count": len(shape_key_names),
        "shape_keys": shape_key_names[:50],
        "material_count": len(bpy.data.materials),
        "image_count": len(images_info),
        "action_count": len(actions_info),
        "actions": actions_info,
    }


def _save_image_as_png(img, out_file: Path) -> bool:
    """Save a Blender image datablock to disk as a valid lossless PNG."""
    # Fast path: if already packed as genuine PNG bytes, write bit-for-bit losslessly
    if img.packed_file is not None:
        raw = bytes(img.packed_file.data)
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            out_file.write_bytes(raw)
            return out_file.is_file() and out_file.stat().st_size > 0

    try:
        img_copy = img.copy()
        img_copy.filepath_raw = str(out_file)
        img_copy.file_format = "PNG"
        img_copy.save()
        bpy.data.images.remove(img_copy)
        if out_file.is_file() and out_file.stat().st_size > 0:
            return True
    except Exception:
        pass

    try:
        scene = bpy.context.scene
        prev_vt = scene.view_settings.view_transform
        try:
            scene.view_settings.view_transform = "Standard"
            img.save_render(str(out_file), scene=scene)
        finally:
            scene.view_settings.view_transform = prev_vt
        return out_file.is_file() and out_file.stat().st_size > 0
    except Exception:
        return False


def prepare_images_for_export(tex_dir: Path) -> dict[str, str]:
    """
    Materialize every scene image to a unique PNG file on disk AND rebind each
    Blender Image datablock's `filepath` to that PNG file.

    This fixes Blender's FBX exporter bug where packed GLB images have an empty
    `filepath` (""), causing all Texture/Video nodes to write a bare `<name>.fbm`
    directory without filenames and collide in `embedded_set` (dropping textures).
    """
    tex_dir.mkdir(parents=True, exist_ok=True)
    saved_map: dict[str, str] = {}
    used_names: set[str] = set()

    for img in list(bpy.data.images):
        if img.name in ("Render Result", "Viewer Node"):
            continue
        if img.size[0] == 0 or img.size[1] == 0:
            continue

        stem = sanitize_filename(Path(img.name).stem)
        candidate = f"{stem}.png"
        idx = 1
        while candidate.lower() in used_names:
            candidate = f"{stem}_{idx}.png"
            idx += 1
        used_names.add(candidate.lower())

        out_file = tex_dir / candidate
        if not _save_image_as_png(img, out_file):
            continue

        saved_map[img.name] = candidate

        # Preserve color space & alpha settings while rebinding to real disk PNG
        orig_colorspace = getattr(img.colorspace_settings, "name", "sRGB")
        orig_alpha_mode = getattr(img, "alpha_mode", "STRAIGHT")
        if img.packed_file is not None:
            try:
                img.unpack(method="REMOVE")
            except Exception:
                pass
        img.filepath_raw = str(out_file)
        img.filepath = str(out_file)
        img.file_format = "PNG"
        try:
            img.reload()
        except Exception:
            pass
        try:
            img.colorspace_settings.name = orig_colorspace
        except Exception:
            pass
        try:
            img.alpha_mode = orig_alpha_mode
        except Exception:
            pass

    return saved_map


def _unwrap_rgba_multiply(socket, visited=None) -> tuple[object | None, tuple[float, float, float, float], bool]:
    """
    Recursively trace a chain of RGBA MULTIPLY Mix nodes (e.g. glTF's
    `TEX_IMAGE * VERTEX_COLOR * baseColorFactor`, `VERTEX_COLOR * baseColorFactor`,
    or `TEX_IMAGE * emissiveFactor`) and return:
        `(direct_tex_image_socket_or_none, accumulated_rgba_factor, has_vertex_color)`.
    """
    if visited is None:
        visited = set()
    if not socket or not socket.is_linked:
        return None, (1.0, 1.0, 1.0, 1.0), False

    link = socket.links[0]
    node = link.from_node
    if node in visited:
        return None, (1.0, 1.0, 1.0, 1.0), False
    visited.add(node)

    if node.type == "TEX_IMAGE":
        return link.from_socket, (1.0, 1.0, 1.0, 1.0), False

    if node.type in ("VERTEX_COLOR", "ATTRIBUTE"):
        return None, (1.0, 1.0, 1.0, 1.0), True

    if node.type == "RGB" and node.outputs:
        v = node.outputs[0].default_value
        return None, (float(v[0]), float(v[1]), float(v[2]), float(v[3]) if len(v) > 3 else 1.0), False

    is_rgba_mult = (
        (node.type == "MIX" and getattr(node, "data_type", "") == "RGBA" and getattr(node, "blend_type", "") == "MULTIPLY")
        or (node.type == "MIX_RGB" and getattr(node, "blend_type", "") == "MULTIPLY")
    )
    if is_rgba_mult:
        found_tex = None
        found_vc = False
        acc = [1.0, 1.0, 1.0, 1.0]
        for inp in node.inputs:
            if inp.type != "RGBA":
                continue
            if inp.is_linked:
                sub_tex, sub_fac, sub_vc = _unwrap_rgba_multiply(inp, visited)
                if sub_tex is not None and found_tex is None:
                    found_tex = sub_tex
                if sub_vc:
                    found_vc = True
                for i in range(4):
                    acc[i] *= sub_fac[i]
            else:
                v = inp.default_value
                acc[0] *= float(v[0])
                acc[1] *= float(v[1])
                acc[2] *= float(v[2])
                acc[3] *= float(v[3]) if len(v) > 3 else 1.0
        return found_tex, (acc[0], acc[1], acc[2], acc[3]), found_vc

    return None, (1.0, 1.0, 1.0, 1.0), False


def _unwrap_scalar_multiply(socket, visited=None) -> tuple[object | None, float]:
    """
    Recursively trace a chain of MATH MULTIPLY nodes (e.g. glTF's
    `TEX_IMAGE.Alpha * opacity`) and return `(tex_alpha_socket_or_none, scalar_factor)`.
    """
    if visited is None:
        visited = set()
    if not socket or not socket.is_linked:
        return None, 1.0

    link = socket.links[0]
    node = link.from_node
    if node in visited:
        return None, 1.0
    visited.add(node)

    if node.type == "TEX_IMAGE":
        return link.from_socket, 1.0

    if node.type == "MATH" and getattr(node, "operation", "") == "MULTIPLY":
        found_tex = None
        acc = 1.0
        for inp in node.inputs[:2]:
            if inp.is_linked:
                sub_tex, sub_fac = _unwrap_scalar_multiply(inp, visited)
                if sub_tex is not None and found_tex is None:
                    found_tex = sub_tex
                acc *= sub_fac
            else:
                acc *= float(inp.default_value)
        return found_tex, acc

    return None, 1.0


def normalize_materials_for_legacy_export() -> None:
    """
    Adjust Principled BSDF graphs for Blender's FBX / OBJ `PrincipledBSDFWrapper`:
    1. When Base Color is linked directly to an Image Texture, reset the unused
       Base Color default_value from Blender's 0.8 gray to (1, 1, 1, 1) so Unity
       does not multiply the Base Map by 0.8.
    2. When glTF importer inserted single or nested Multiply Mix nodes
       (e.g. `TEX_IMAGE * VERTEX_COLOR * baseColorFactor` or `TEX_IMAGE * emissiveFactor`),
       recursively unwrap them, connect TEX_IMAGE directly to the Principled BSDF socket,
       and store the accumulated constant tint factor in `default_value` so FBX never
       drops textures on vertex-colored meshes (such as coins) or tinted VFX materials.
    3. Unwrap `MATH(MULTIPLY)` on Alpha (`TEX_IMAGE.Alpha * opacity`) similarly.
    """
    for mat in bpy.data.materials:
        if not (mat.use_nodes and mat.node_tree):
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bsdf:
            continue

        base_sock = bsdf.inputs.get("Base Color")
        if base_sock and base_sock.is_linked:
            tex_socket, factor_rgba, has_vc = _unwrap_rgba_multiply(base_sock)
            if tex_socket is not None:
                cur_link = base_sock.links[0]
                if cur_link.from_socket != tex_socket:
                    mat.node_tree.links.remove(cur_link)
                    mat.node_tree.links.new(tex_socket, base_sock)
                base_sock.default_value = factor_rgba
            elif has_vc or factor_rgba != (1.0, 1.0, 1.0, 1.0):
                # Solid-color + VertexColor material (no Base Color texture):
                # unlink the Mix/VertexColor node so Blender's FBX exporter writes the real
                # baseColorFactor instead of the unused 0.8 gray default_value!
                for lk in list(base_sock.links):
                    mat.node_tree.links.remove(lk)
                base_sock.default_value = factor_rgba

        emissive_sock = bsdf.inputs.get("Emission Color")
        if emissive_sock and emissive_sock.is_linked:
            tex_socket, factor_rgba, has_vc = _unwrap_rgba_multiply(emissive_sock)
            if tex_socket is not None:
                cur_link = emissive_sock.links[0]
                if cur_link.from_socket != tex_socket:
                    mat.node_tree.links.remove(cur_link)
                    mat.node_tree.links.new(tex_socket, emissive_sock)
                emissive_sock.default_value = factor_rgba
            elif has_vc or factor_rgba != (1.0, 1.0, 1.0, 1.0):
                for lk in list(emissive_sock.links):
                    mat.node_tree.links.remove(lk)
                emissive_sock.default_value = factor_rgba

        alpha_sock = bsdf.inputs.get("Alpha")
        if alpha_sock and alpha_sock.is_linked:
            tex_socket, alpha_fac = _unwrap_scalar_multiply(alpha_sock)
            if tex_socket is not None:
                cur_link = alpha_sock.links[0]
                if cur_link.from_socket != tex_socket:
                    mat.node_tree.links.remove(cur_link)
                    mat.node_tree.links.new(tex_socket, alpha_sock)
                alpha_sock.default_value = max(0.0, min(1.0, alpha_fac))
            elif float(alpha_sock.default_value) < 0.001:
                alpha_sock.default_value = 1.0


def _trace_image_nodes(socket, visited=None) -> list[str]:
    if visited is None:
        visited = set()
    found: list[str] = []
    if not socket or not socket.is_linked:
        return found
    for link in socket.links:
        node = link.from_node
        if node in visited:
            continue
        visited.add(node)
        if node.type == "TEX_IMAGE" and getattr(node, "image", None):
            found.append(node.image.name)
        else:
            for inp in getattr(node, "inputs", []):
                found.extend(_trace_image_nodes(inp, visited))
    return found


def _trace_scalar_channel(socket, visited=None) -> tuple[object | None, int, float, bool]:
    """
    Recursively trace a scalar Principled BSDF input (Metallic / Roughness / Alpha / Occlusion)
    through MATH(MULTIPLY), SEPARATE_COLOR / SEPARATE_RGB, INVERT, and glTF AO MIX nodes.
    Returns `(image_datablock_or_none, channel_idx, scalar_factor, is_inverted)`.
    """
    if visited is None:
        visited = set()
    if not socket or not socket.is_linked:
        val = float(getattr(socket, "default_value", 1.0)) if socket else 1.0
        return None, 0, val, False

    link = socket.links[0]
    node = link.from_node
    from_sock_name = link.from_socket.name
    if node in visited:
        return None, 0, 1.0, False
    visited.add(node)

    if node.type == "TEX_IMAGE" and getattr(node, "image", None):
        ch = 3 if from_sock_name.lower() == "alpha" else 0
        return node.image, ch, 1.0, False

    if node.type in ("SEPARATE_COLOR", "SEPARATE_RGB", "SEPXYZ"):
        ch_map = {"red": 0, "r": 0, "x": 0, "green": 1, "g": 1, "y": 1, "blue": 2, "b": 2, "z": 2}
        ch = ch_map.get(from_sock_name.lower(), 0)
        in_sock = node.inputs[0] if node.inputs else None
        img, _, fac, inv = _trace_scalar_channel(in_sock, visited)
        return img, ch, fac, inv

    if node.type == "INVERT":
        col_sock = node.inputs.get("Color") or (node.inputs[1] if len(node.inputs) > 1 else None)
        img, ch, fac, inv = _trace_scalar_channel(col_sock, visited)
        return img, ch, fac, (not inv)

    if node.type == "MATH" and getattr(node, "operation", "") == "MULTIPLY":
        found_img = None
        found_ch = 0
        found_inv = False
        acc = 1.0
        for inp in node.inputs[:2]:
            if inp.is_linked:
                s_img, s_ch, s_fac, s_inv = _trace_scalar_channel(inp, visited)
                if s_img is not None and found_img is None:
                    found_img, found_ch, found_inv = s_img, s_ch, s_inv
                acc *= s_fac
            else:
                acc *= float(inp.default_value)
        return found_img, found_ch, acc, found_inv

    if node.type == "MIX":
        # glTF Occlusion strength uses Mix(Factor=strength, A=1.0, B=AO_Red)
        fac_sock = node.inputs.get("Factor") or (node.inputs[0] if node.inputs else None)
        strength = float(fac_sock.default_value) if (fac_sock and not fac_sock.is_linked and not hasattr(fac_sock.default_value, "__len__")) else 1.0
        for inp in node.inputs:
            if inp == fac_sock or not inp.is_linked:
                continue
            s_img, s_ch, _, s_inv = _trace_scalar_channel(inp, visited)
            if s_img is not None:
                return s_img, s_ch, strength, s_inv

    for inp in getattr(node, "inputs", []):
        if inp.is_linked:
            s_img, s_ch, s_fac, s_inv = _trace_scalar_channel(inp, visited)
            if s_img is not None:
                return s_img, s_ch, s_fac, s_inv
    return None, 0, 1.0, False


def _trace_first_tex_node(socket, visited=None):
    if visited is None:
        visited = set()
    if not socket or not socket.is_linked:
        return None
    for link in socket.links:
        node = link.from_node
        if node in visited:
            continue
        visited.add(node)
        if node.type == "TEX_IMAGE" and getattr(node, "image", None):
            return node
        for inp in getattr(node, "inputs", []):
            found = _trace_first_tex_node(inp, visited)
            if found is not None:
                return found
    return None


def _trace_uv_transform(socket) -> tuple[list[float], list[float]]:
    """Trace a BSDF socket -> TEX_IMAGE -> MAPPING node and return (uv_scale, uv_offset)."""
    tex_node = _trace_first_tex_node(socket)
    if tex_node is None:
        return [1.0, 1.0], [0.0, 0.0]
    vec_sock = tex_node.inputs.get("Vector")
    visited = set()
    while vec_sock and vec_sock.is_linked:
        node = vec_sock.links[0].from_node
        if node in visited:
            break
        visited.add(node)
        if node.type == "MAPPING":
            sc = node.inputs.get("Scale")
            loc = node.inputs.get("Location")
            sx, sy = (float(sc.default_value[0]), float(sc.default_value[1])) if sc else (1.0, 1.0)
            ox, oy = (float(loc.default_value[0]), float(loc.default_value[1])) if loc else (0.0, 0.0)
            return [round(sx, 4), round(sy, 4)], [round(ox, 4), round(oy, 4)]
        vec_sock = node.inputs[0] if node.inputs else None
    return [1.0, 1.0], [0.0, 0.0]


def _trace_normal_scale(bsdf) -> float:
    normal_sock = bsdf.inputs.get("Normal")
    if not normal_sock or not normal_sock.is_linked:
        return 1.0
    src = normal_sock.links[0].from_node
    if src.type == "NORMAL_MAP":
        st = src.inputs.get("Strength")
        if st and not st.is_linked:
            return round(float(st.default_value), 4)
    return 1.0


def _find_gltf_occlusion_socket(mat):
    if not (mat.use_nodes and mat.node_tree):
        return None
    for node in mat.node_tree.nodes:
        if node.type == "GROUP":
            occ = node.inputs.get("Occlusion")
            if occ and occ.is_linked:
                return occ
    return None


def _load_image_rgba_np(img):
    import numpy as np

    w, h = int(img.size[0]), int(img.size[1])
    if w <= 0 or h <= 0:
        return None
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape((h, w, 4))


def _resize_rgba_np(arr, target_h: int, target_w: int):
    import numpy as np

    h, w = arr.shape[0], arr.shape[1]
    if h == target_h and w == target_w:
        return arr
    ys = np.clip((np.arange(target_h) * (h / float(target_h))).astype(np.int32), 0, h - 1)
    xs = np.clip((np.arange(target_w) * (w / float(target_w))).astype(np.int32), 0, w - 1)
    return arr[np.ix_(ys, xs)]


def _save_rgba_np_as_png(arr_hw4, out_file: Path, colorspace: str = "Non-Color") -> bool:
    import numpy as np

    h, w = int(arr_hw4.shape[0]), int(arr_hw4.shape[1])
    if w <= 0 or h <= 0:
        return False
    flat = np.ascontiguousarray(np.clip(arr_hw4, 0.0, 1.0), dtype=np.float32).ravel()
    tmp_img = bpy.data.images.new(name="__smb_repack__", width=w, height=h, alpha=True, float_buffer=False)
    try:
        try:
            tmp_img.colorspace_settings.name = colorspace
        except Exception:
            pass
        tmp_img.pixels.foreach_set(flat)
        tmp_img.filepath_raw = str(out_file)
        tmp_img.file_format = "PNG"
        tmp_img.save()
    finally:
        bpy.data.images.remove(tmp_img)
    return out_file.is_file() and out_file.stat().st_size > 0


def synthesize_engine_pbr_maps(
    tex_dir: Path,
    manifest: list[dict],
    channel_records: dict[str, dict],
) -> int:
    """
    Repack glTF ORM / Metallic / Roughness / AO / separate Alpha maps into
    engine-native lossless PNGs inside `tex_dir`:
      - Unity `_MetallicSmoothness.png`: R=G=B=Metallic, A=1-Roughness (Smoothness)
      - Unity `_AO.png`: R=G=B=Occlusion, A=1
      - `_BaseColorAlpha.png`: when Alpha comes from a separate image than Base Color
    Returns count of synthesized maps.
    """
    import numpy as np

    tex_dir.mkdir(parents=True, exist_ok=True)
    used_names = {p.name.lower() for p in tex_dir.glob("*.png")}
    img_cache: dict[str, object] = {}
    created_count = 0

    def _get_np(img):
        if img is None:
            return None
        key = img.name
        if key not in img_cache:
            img_cache[key] = _load_image_rgba_np(img)
        return img_cache[key]

    def _unique_png(stem: str) -> Path:
        base = sanitize_filename(stem)
        cand = f"{base}.png"
        idx = 1
        while cand.lower() in used_names:
            cand = f"{base}_{idx}.png"
            idx += 1
        used_names.add(cand.lower())
        return tex_dir / cand

    for entry in manifest:
        rec = channel_records.get(entry["name"])
        if not rec:
            continue

        # 1. Unity MetallicSmoothness (R=Metallic, A=1-Roughness)
        m_img, m_ch, m_fac, m_inv = rec["metallic"]
        r_img, r_ch, r_fac, r_inv = rec["roughness"]
        if m_img is not None or r_img is not None:
            m_arr = _get_np(m_img)
            r_arr = _get_np(r_img)
            ref = r_arr if r_arr is not None else m_arr
            if ref is not None:
                th, tw = ref.shape[0], ref.shape[1]
                if m_arr is not None and (m_arr.shape[0] > th or m_arr.shape[1] > tw):
                    th, tw = max(th, m_arr.shape[0]), max(tw, m_arr.shape[1])

                if m_arr is not None:
                    m_res = _resize_rgba_np(m_arr, th, tw)[:, :, m_ch]
                    if m_inv:
                        m_res = 1.0 - m_res
                    metallic_plane = np.clip(m_res * m_fac, 0.0, 1.0)
                else:
                    metallic_plane = np.full((th, tw), float(np.clip(m_fac, 0.0, 1.0)), dtype=np.float32)

                if r_arr is not None:
                    r_res = _resize_rgba_np(r_arr, th, tw)[:, :, r_ch]
                    if r_inv:
                        r_res = 1.0 - r_res
                    rough_plane = np.clip(r_res * r_fac, 0.0, 1.0)
                else:
                    rough_plane = np.full((th, tw), float(np.clip(r_fac, 0.0, 1.0)), dtype=np.float32)

                smooth_plane = 1.0 - rough_plane
                out_arr = np.empty((th, tw, 4), dtype=np.float32)
                out_arr[:, :, 0] = metallic_plane
                out_arr[:, :, 1] = metallic_plane
                out_arr[:, :, 2] = metallic_plane
                out_arr[:, :, 3] = smooth_plane

                out_file = _unique_png(f"{entry['name']}_MetallicSmoothness")
                if _save_rgba_np_as_png(out_arr, out_file, colorspace="Non-Color"):
                    entry["textures"]["Unity_MetallicSmoothness"] = [out_file.name]
                    created_count += 1

        # 2. Unity Occlusion (AO)
        ao_img, ao_ch, ao_str, ao_inv = rec["occlusion"]
        if ao_img is not None:
            ao_arr = _get_np(ao_img)
            if ao_arr is not None:
                ch_plane = ao_arr[:, :, ao_ch]
                if ao_inv:
                    ch_plane = 1.0 - ch_plane
                ch_plane = np.clip(ch_plane, 0.0, 1.0)
                out_arr = np.empty_like(ao_arr)
                out_arr[:, :, 0] = ch_plane
                out_arr[:, :, 1] = ch_plane
                out_arr[:, :, 2] = ch_plane
                out_arr[:, :, 3] = 1.0
                out_file = _unique_png(f"{entry['name']}_AO")
                if _save_rgba_np_as_png(out_arr, out_file, colorspace="Non-Color"):
                    entry["textures"]["Occlusion"] = [out_file.name]
                    entry["pbr"]["Occlusion Strength"] = round(float(ao_str), 4)
                    created_count += 1

        # 3. Separate Alpha Map compositing into BaseColor RGBA
        base_img = rec["base_img"]
        a_img, a_ch, _, a_inv = rec["alpha"]
        if a_img is not None and base_img is not None and a_img != base_img and (entry["is_transparent"] or entry["is_alpha_clip"]):
            b_arr = _get_np(base_img)
            a_arr = _get_np(a_img)
            if b_arr is not None and a_arr is not None:
                th, tw = max(b_arr.shape[0], a_arr.shape[0]), max(b_arr.shape[1], a_arr.shape[1])
                b_res = _resize_rgba_np(b_arr, th, tw)
                a_res = _resize_rgba_np(a_arr, th, tw)[:, :, a_ch]
                if a_inv:
                    a_res = 1.0 - a_res
                out_arr = b_res.copy()
                out_arr[:, :, 3] = np.clip(a_res, 0.0, 1.0)
                out_file = _unique_png(f"{entry['name']}_BaseColorAlpha")
                if _save_rgba_np_as_png(out_arr, out_file, colorspace="sRGB"):
                    entry["textures"]["Base Color"] = [out_file.name]
                    created_count += 1

    return created_count


def inspect_materials_and_warnings(saved_tex_map: dict[str, str]) -> tuple[list[dict], list[str], dict[str, dict]]:
    manifest: list[dict] = []
    warnings: list[str] = []
    channel_records: dict[str, dict] = {}
    pbr_ext_warned = False

    for mat in bpy.data.materials:
        blend_method = str(getattr(mat, "blend_method", "OPAQUE"))
        surface_render_method = str(getattr(mat, "surface_render_method", "DITHERED"))
        backface_culling = bool(getattr(mat, "use_backface_culling", False))
        entry: dict = {
            "name": mat.name,
            "use_backface_culling": backface_culling,
            "double_sided": not backface_culling,
            "blend_method": blend_method,
            "surface_render_method": surface_render_method,
            "alpha_threshold": float(getattr(mat, "alpha_threshold", 0.5)),
            "is_transparent": False,
            "is_alpha_clip": blend_method == "CLIP",
            "uses_vertex_color": False,
            "normal_scale": 1.0,
            "uv_scale": [1.0, 1.0],
            "uv_offset": [0.0, 0.0],
            "pbr": {},
            "textures": {},
        }
        if mat.use_nodes and mat.node_tree:
            bsdf = next(
                (n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"),
                None,
            )
            if bsdf:
                def _val(sock_name):
                    sock = bsdf.inputs.get(sock_name)
                    if not sock:
                        return None
                    if sock_name in ("Base Color", "Emission Color") and sock.is_linked:
                        tex_s, fac, has_vc = _unwrap_rgba_multiply(sock)
                        if sock_name == "Base Color" and has_vc:
                            entry["uses_vertex_color"] = True
                        if tex_s is not None or has_vc or fac != (1.0, 1.0, 1.0, 1.0):
                            return [round(float(x), 4) for x in fac]
                    if sock_name in ("Metallic", "Roughness", "Alpha") and sock.is_linked:
                        _, _, fac, _ = _trace_scalar_channel(sock)
                        return round(float(fac), 4)
                    v = getattr(sock, "default_value", None)
                    if v is None:
                        return None
                    if hasattr(v, "__len__"):
                        return [round(float(x), 4) for x in v]
                    return round(float(v), 4)

                for key in (
                    "Base Color",
                    "Metallic",
                    "Roughness",
                    "Alpha",
                    "Emission Color",
                    "Emission Strength",
                    "Coat Weight",
                    "Coat Roughness",
                    "Transmission Weight",
                    "IOR",
                ):
                    val = _val(key)
                    if val is not None:
                        entry["pbr"][key] = val

                    sock = bsdf.inputs.get(key)
                    imgs = _trace_image_nodes(sock) if sock else []
                    if imgs:
                        entry["textures"][key] = [saved_tex_map.get(n, n) for n in imgs]

                normal_sock = bsdf.inputs.get("Normal")
                normal_imgs = _trace_image_nodes(normal_sock) if normal_sock else []
                if normal_imgs:
                    entry["textures"]["Normal"] = [saved_tex_map.get(n, n) for n in normal_imgs]
                entry["normal_scale"] = _trace_normal_scale(bsdf)

                # Extract UV tiling/offset from Base Color (or Normal/Roughness/Emission fallback)
                for uv_key in ("Base Color", "Normal", "Roughness", "Emission Color"):
                    uv_sock = bsdf.inputs.get(uv_key)
                    if uv_sock and uv_sock.is_linked:
                        sc, off = _trace_uv_transform(uv_sock)
                        if sc != [1.0, 1.0] or off != [0.0, 0.0]:
                            entry["uv_scale"] = sc
                            entry["uv_offset"] = off
                            break

                alpha_sock = bsdf.inputs.get("Alpha")
                alpha_val = float(entry["pbr"].get("Alpha", 1.0))
                alpha_linked = bool(alpha_sock and alpha_sock.is_linked)
                if not entry["is_alpha_clip"]:
                    entry["is_transparent"] = bool(
                        blend_method == "BLEND"
                        or surface_render_method == "BLENDED"
                        or alpha_val < 0.999
                        or alpha_linked
                    )

                # Capture exact channel bindings for Unity PBR repacking
                base_tex_node = _trace_first_tex_node(bsdf.inputs.get("Base Color"))
                occ_sock = _find_gltf_occlusion_socket(mat)
                channel_records[mat.name] = {
                    "base_img": base_tex_node.image if base_tex_node else None,
                    "metallic": _trace_scalar_channel(bsdf.inputs.get("Metallic")),
                    "roughness": _trace_scalar_channel(bsdf.inputs.get("Roughness")),
                    "alpha": _trace_scalar_channel(alpha_sock),
                    "occlusion": _trace_scalar_channel(occ_sock) if occ_sock else (None, 0, 1.0, False),
                }

                # Warn on advanced glTF PBR extensions that FBX cannot preserve natively
                coat = entry["pbr"].get("Coat Weight", 0.0) or 0.0
                trans = entry["pbr"].get("Transmission Weight", 0.0) or 0.0
                if not pbr_ext_warned and (coat > 0.001 or trans > 0.001):
                    warnings.append(
                        "检测到 Clearcoat / Transmission 等高级 PBR 材质属性；FBX 规范原生不支持这些扩展，建议在引擎内结合 materials.json 微调材质球。"
                    )
                    pbr_ext_warned = True

        manifest.append(entry)

    return manifest, warnings, channel_records


def _apply_rest_transform_to_object(ob, loc: Vector, quat: Quaternion, scale: Vector) -> None:
    ob.location = loc.copy()
    ob.rotation_quaternion = quat.copy()
    euler_mode = ob.rotation_mode if ob.rotation_mode not in ("QUATERNION", "AXIS_ANGLE") else "XYZ"
    ob.rotation_euler = quat.to_euler(euler_mode)
    axis, angle = quat.to_axis_angle()
    ob.rotation_axis_angle = (angle, axis.x, axis.y, axis.z)
    ob.scale = scale.copy()


def capture_animation_context(gltf_rest: dict[str, tuple[Vector, Quaternion, Vector]]) -> dict:
    """
    Snapshot all animation bindings (Blender 4.4+ Slotted Actions, NLA strips,
    Object / Armature / ShapeKey targets) and establish an exact rest pose
    before muting/clearing actions for clean unified FBX baking.
    """
    anim_objects: set = set()
    anim_shape_keys: list[tuple] = []  # (mesh_obj, shape_keys_id)
    obj_slot_map: dict[tuple, object] = {}
    key_slot_map: dict[tuple, object] = {}
    legacy_nla_clips: dict[str, list[tuple]] = {}

    for ob in bpy.data.objects:
        ad = ob.animation_data
        if ad is not None:
            anim_objects.add(ob)
            if ad.action is not None:
                sl = getattr(ad, "action_slot", None)
                if sl is not None:
                    obj_slot_map[(ob, ad.action)] = sl
            for tr in ad.nla_tracks:
                if tr.mute:
                    continue
                for st in tr.strips:
                    if st.mute or st.action is None:
                        continue
                    sl = getattr(st, "action_slot", None)
                    if sl is not None:
                        obj_slot_map[(ob, st.action)] = sl
                    clip_name = tr.name or st.name or st.action.name
                    legacy_nla_clips.setdefault(clip_name, []).append(
                        ("OBJECT", ob, st.action, float(st.frame_start), float(st.frame_end))
                    )

        if ob.type == "MESH" and ob.data and ob.data.shape_keys:
            sk = ob.data.shape_keys
            sk_ad = sk.animation_data
            if sk_ad is not None:
                anim_shape_keys.append((ob, sk))
                if sk_ad.action is not None:
                    sl = getattr(sk_ad, "action_slot", None)
                    if sl is not None:
                        key_slot_map[(sk, sk_ad.action)] = sl
                for tr in sk_ad.nla_tracks:
                    if tr.mute:
                        continue
                    for st in tr.strips:
                        if st.mute or st.action is None:
                            continue
                        sl = getattr(st, "action_slot", None)
                        if sl is not None:
                            key_slot_map[(sk, st.action)] = sl
                        clip_name = tr.name or st.name or st.action.name
                        legacy_nla_clips.setdefault(clip_name, []).append(
                            ("KEY", sk, st.action, float(st.frame_start), float(st.frame_end))
                        )

    # Clear active actions & mute NLA tracks so we can enforce exact rest pose
    for ob in bpy.data.objects:
        if ob.animation_data:
            if ob.animation_data.is_property_readonly("action"):
                try:
                    ob.animation_data.use_tweak_mode = False
                except Exception:
                    pass
            ob.animation_data.action = None
            for tr in ob.animation_data.nla_tracks:
                tr.mute = True
        if ob.type == "MESH" and ob.data and ob.data.shape_keys and ob.data.shape_keys.animation_data:
            sk_ad = ob.data.shape_keys.animation_data
            if sk_ad.is_property_readonly("action"):
                try:
                    sk_ad.use_tweak_mode = False
                except Exception:
                    pass
            sk_ad.action = None
            for tr in sk_ad.nla_tracks:
                tr.mute = True

    rest_objects: dict = {}
    for ob in bpy.data.objects:
        if ob.type != "ARMATURE" and ob.name in gltf_rest:
            loc, quat, scale = gltf_rest[ob.name]
            _apply_rest_transform_to_object(ob, loc, quat, scale)
        if ob.type == "ARMATURE" and getattr(ob, "pose", None):
            for pb in ob.pose.bones:
                pb.location = (0.0, 0.0, 0.0)
                pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                pb.rotation_euler = (0.0, 0.0, 0.0)
                pb.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
                pb.scale = (1.0, 1.0, 1.0)
        rest_objects[ob] = (
            ob.location.copy(),
            ob.rotation_quaternion.copy(),
            ob.rotation_euler.copy(),
            tuple(ob.rotation_axis_angle),
            ob.scale.copy(),
        )

    rest_shape_keys: dict = {}
    for ob in bpy.data.objects:
        if ob.type == "MESH" and ob.data and ob.data.shape_keys:
            sk = ob.data.shape_keys
            for kb in sk.key_blocks[1:]:
                kb.value = 0.0
            rest_shape_keys[sk] = {kb.name: float(kb.value) for kb in sk.key_blocks[1:]}

    bpy.context.scene.frame_set(0, subframe=0.0)

    return {
        "anim_objects": anim_objects,
        "anim_shape_keys": anim_shape_keys,
        "obj_slot_map": obj_slot_map,
        "key_slot_map": key_slot_map,
        "legacy_nla_clips": legacy_nla_clips,
        "rest_objects": rest_objects,
        "rest_shape_keys": rest_shape_keys,
    }


def restore_scene_rest_pose(anim_ctx: dict) -> None:
    """Restore every object, pose bone, and shape key back to exact rest pose."""
    for ob, (loc, quat, euler, axis_ang, scale) in anim_ctx["rest_objects"].items():
        if ob.animation_data:
            ob.animation_data.action = None
        ob.location = loc.copy()
        ob.rotation_quaternion = quat.copy()
        ob.rotation_euler = euler.copy()
        ob.rotation_axis_angle = axis_ang
        ob.scale = scale.copy()
        if ob.type == "ARMATURE" and getattr(ob, "pose", None):
            for pb in ob.pose.bones:
                pb.location = (0.0, 0.0, 0.0)
                pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                pb.rotation_euler = (0.0, 0.0, 0.0)
                pb.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
                pb.scale = (1.0, 1.0, 1.0)

    for sk, vals in anim_ctx["rest_shape_keys"].items():
        if sk.animation_data:
            sk.animation_data.action = None
        for kb_name, val in vals.items():
            kb = sk.key_blocks.get(kb_name)
            if kb is not None:
                kb.value = val


def _validate_legacy_action_for_id(act, target_id) -> bool:
    fcurves = getattr(act, "fcurves", None)
    if not fcurves:
        return False
    for fc in fcurves:
        dp = fc.data_path
        if fc.array_index:
            dp = f"{dp}[{fc.array_index}]"
        try:
            target_id.path_resolve(dp)
        except Exception:
            return False
    return True


def _compute_bake_frame_end(f_start: float, f_end: float) -> float:
    span = f_end - f_start
    if span <= 0.0:
        return f_end
    if span - math.floor(span) > 1e-4:
        return f_start + float(math.ceil(span))
    return f_end


def _run_fbx_export_unified(op, kwargs: dict, anim_ctx: dict, native_yup: bool = False) -> bool:
    """
    Export FBX while:
    1. When `native_yup=True` (non-Armature models), applying an exact similarity
       transform R = Rx(-90 deg) to meshes + ObjectWrapper.fbx_object_matrix with
       `use_space_transform=False` so the exported FBX is pure native Y-Up
       (Root Lcl Rotation = [0, 0, 0], zero -90 X hack needed in Unity Scene or
       Animation Preview!).
    2. Ensuring multi-node, multi-clip, Armature, and ShapeKey animations are baked
       as unified AnimationStacks (one stack per logical clip such as `Open`, `Close`,
       `Idle_Open`) rather than Blender's default per-object fragmentation.
    """
    need_unified_anim = bool(kwargs.get("bake_anim") and len(bpy.data.actions) > 0)
    if not need_unified_anim and not native_yup:
        op(**kwargs)
        return False

    try:
        from io_scene_fbx import export_fbx_bin
    except Exception:
        op(**kwargs)
        return False

    can_hook_anim = hasattr(export_fbx_bin, "fbx_animations") and hasattr(export_fbx_bin, "fbx_animations_do")
    can_hook_yup = (
        native_yup
        and hasattr(export_fbx_bin, "ObjectWrapper")
        and hasattr(export_fbx_bin.ObjectWrapper, "fbx_object_matrix")
    )

    if not (can_hook_anim and need_unified_anim) and not can_hook_yup:
        op(**kwargs)
        return False

    orig_fbx_animations = export_fbx_bin.fbx_animations
    orig_fbx_object_matrix = export_fbx_bin.ObjectWrapper.fbx_object_matrix if can_hook_yup else None

    anim_objects = anim_ctx["anim_objects"]
    anim_shape_keys = anim_ctx["anim_shape_keys"]
    obj_slot_map = anim_ctx["obj_slot_map"]
    key_slot_map = anim_ctx["key_slot_map"]
    legacy_nla_clips = anim_ctx["legacy_nla_clips"]

    rot_yup = Matrix.Rotation(math.radians(-90.0), 4, "X")
    rot_yup_inv = rot_yup.inverted()

    def yup_fbx_object_matrix(self, scene_data, rest=False, local_space=False, global_space=False):
        m = orig_fbx_object_matrix(
            self,
            scene_data,
            rest=rest,
            local_space=local_space,
            global_space=global_space,
        )
        return rot_yup @ m @ rot_yup_inv

    def unified_fbx_animations(scene_data):
        scene = scene_data.scene
        animations = []
        animated = set()
        frame_start = 1e100
        frame_end = -1e100

        def _record_anim(anim):
            nonlocal frame_start, frame_end
            if anim is None:
                return
            animations.append(anim)
            f_s_out, f_e_out = anim[4:6]
            if f_s_out < frame_start:
                frame_start = f_s_out
            if f_e_out > frame_end:
                frame_end = f_e_out
            _astack_key, astack, _alayer_key, _name, _fs, _fe = anim
            for elem_key, (_alayer, acurvenodes) in astack.items():
                for fbx_prop in acurvenodes:
                    animated.add((elem_key, fbx_prop))

        anim_ob_wrappers = [
            ob_obj
            for ob_obj in scene_data.objects
            if ob_obj.is_object and ob_obj.bdata in anim_objects
        ]
        anim_ob_set = set(anim_ob_wrappers)

        has_slotted_actions = any(
            hasattr(act, "slots") and len(act.slots) > 0 for act in bpy.data.actions
        )

        # Blender <4.4 legacy multi-object NLA grouping fallback
        if not has_slotted_actions and legacy_nla_clips and len(anim_objects) > 1:
            for clip_name, entries in legacy_nla_clips.items():
                restore_scene_rest_pose(anim_ctx)
                f_min = 1e100
                f_max = -1e100
                ref_act = None
                for target_type, datablock, act, st_s, st_e in entries:
                    if datablock.animation_data is None:
                        continue
                    datablock.animation_data.action = act
                    if ref_act is None:
                        ref_act = act
                    a_s, a_e = act.frame_range
                    f_min = min(f_min, float(a_s))
                    f_max = max(f_max, float(a_e))
                if ref_act is None or f_min > f_max:
                    continue
                f_e_bake = _compute_bake_frame_end(f_min, f_max)
                scene.frame_set(int(f_min), subframe=f_min - int(f_min))
                anim = export_fbx_bin.fbx_animations_do(
                    scene_data,
                    ref_act,
                    f_min,
                    f_e_bake,
                    True,
                    objects=anim_ob_set,
                    force_keep=True,
                )
                if anim is not None:
                    # Ensure AnimationStack uses the logical NLA clip name
                    anim = (anim[0], anim[1], anim[2], clip_name.encode("utf-8"), anim[4], anim[5])
                    _record_anim(anim)
            restore_scene_rest_pose(anim_ctx)
            scene.frame_set(0, subframe=0.0)
            return animations, animated, frame_start, frame_end

        # Blender 4.4+ Slotted Actions & standard single-action-per-clip baking
        for act in bpy.data.actions:
            restore_scene_rest_pose(anim_ctx)
            slots = list(getattr(act, "slots", []))
            bound_any = False

            for ob_obj in anim_ob_wrappers:
                ob = ob_obj.bdata
                ad = ob.animation_data
                if ad is None:
                    continue
                if slots:
                    matched_slot = obj_slot_map.get((ob, act))
                    if matched_slot is None:
                        for sl in slots:
                            if sl.target_id_type == "OBJECT" and sl.name_display == ob.name:
                                matched_slot = sl
                                break
                    if matched_slot is None and len(slots) == 1 and slots[0].target_id_type == "OBJECT":
                        if len(anim_ob_wrappers) == 1:
                            matched_slot = slots[0]
                    if matched_slot is not None:
                        ad.action = act
                        try:
                            ad.action_slot = matched_slot
                        except Exception:
                            pass
                        bound_any = True
                else:
                    if _validate_legacy_action_for_id(act, ob):
                        ad.action = act
                        bound_any = True

            for ob, sk in anim_shape_keys:
                sk_ad = sk.animation_data
                if sk_ad is None:
                    continue
                if slots:
                    matched_slot = key_slot_map.get((sk, act))
                    if matched_slot is None:
                        for sl in slots:
                            if sl.target_id_type == "KEY" and sl.name_display in (ob.name, sk.name):
                                matched_slot = sl
                                break
                    if matched_slot is None and len(slots) == 1 and slots[0].target_id_type == "KEY":
                        if len(anim_shape_keys) == 1:
                            matched_slot = slots[0]
                    if matched_slot is not None:
                        sk_ad.action = act
                        try:
                            sk_ad.action_slot = matched_slot
                        except Exception:
                            pass
                        bound_any = True
                else:
                    if _validate_legacy_action_for_id(act, sk):
                        sk_ad.action = act
                        bound_any = True

            if not bound_any:
                continue

            f_s, f_e = float(act.frame_range[0]), float(act.frame_range[1])
            f_e_bake = _compute_bake_frame_end(f_s, f_e)
            scene.frame_set(int(f_s), subframe=f_s - int(f_s))
            anim = export_fbx_bin.fbx_animations_do(
                scene_data,
                act,
                f_s,
                f_e_bake,
                True,
                objects=anim_ob_set,
                force_keep=True,
            )
            _record_anim(anim)

        restore_scene_rest_pose(anim_ctx)
        scene.frame_set(0, subframe=0.0)
        return animations, animated, frame_start, frame_end

    restore_scene_rest_pose(anim_ctx)
    transformed_meshes = []
    if can_hook_yup:
        for me in bpy.data.meshes:
            try:
                me.transform(rot_yup, shape_keys=True)
            except TypeError:
                me.transform(rot_yup)
            me.update()
            transformed_meshes.append(me)
        kwargs = dict(kwargs)
        kwargs["use_space_transform"] = False
        export_fbx_bin.ObjectWrapper.fbx_object_matrix = yup_fbx_object_matrix

    if can_hook_anim and need_unified_anim:
        export_fbx_bin.fbx_animations = unified_fbx_animations

    try:
        op(**kwargs)
    finally:
        if can_hook_anim and need_unified_anim:
            export_fbx_bin.fbx_animations = orig_fbx_animations
        if can_hook_yup and orig_fbx_object_matrix is not None:
            export_fbx_bin.ObjectWrapper.fbx_object_matrix = orig_fbx_object_matrix
            for me in transformed_meshes:
                try:
                    me.transform(rot_yup_inv, shape_keys=True)
                except TypeError:
                    me.transform(rot_yup_inv)
                me.update()
    return True


def export_model(
    output_path: Path,
    cfg: dict,
    stats: dict,
    gltf_rest: dict[str, tuple[Vector, Quaternion, Vector]] | None = None,
) -> list[str]:
    warnings: list[str] = []
    out_format = cfg.get("output_format", "fbx").lower()
    preset = cfg.get("preset", "unity").lower()
    embed_textures = bool(cfg.get("embed_textures", True))
    export_animations = bool(cfg.get("export_animations", True))
    simplify_anim = float(cfg.get("simplify_anim", 0.0))
    add_leaf_bones = bool(cfg.get("add_leaf_bones", False))
    preserve_shape_keys = bool(cfg.get("preserve_shape_keys", True))
    triangulate = bool(cfg.get("triangulate", False))
    global_scale = float(cfg.get("global_scale", 1.0))

    has_shape_keys = stats["shape_key_count"] > 0
    has_armature = stats["armature_count"] > 0
    has_actions = stats["action_count"] > 0

    if triangulate:
        for obj in bpy.data.objects:
            if obj.type == "MESH":
                # Do not destructively triangulate meshes with shape keys via modifier apply
                if obj.data.shape_keys and preserve_shape_keys:
                    warnings.append(
                        f"网格 {obj.name} 包含 BlendShape/Morph Target，已跳过破坏性三角化以保护形态键。"
                    )
                    continue
                mod = obj.modifiers.new(name="__triangulate__", type="TRIANGULATE")
                mod.keep_custom_normals = True

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if out_format == "fbx":
        normalize_materials_for_legacy_export()

        # Critical safeguard: Blender strips shape keys when use_mesh_modifiers=True
        use_mesh_modifiers = not (has_shape_keys and preserve_shape_keys)
        if has_shape_keys and preserve_shape_keys:
            use_mesh_modifiers = False

        do_bake_anim = bool(export_animations and (has_actions or has_armature))
        extract_tex = bool(cfg.get("extract_textures", False))
        if embed_textures:
            fbx_path_mode = "COPY"
        elif extract_tex:
            fbx_path_mode = "RELATIVE"
        else:
            fbx_path_mode = "COPY"
        # Engine-specific defaults (Unity)
        apply_scale_options = "FBX_SCALE_ALL"
        axis_forward = "-Z"
        axis_up = "Y"
        armature_nodetype = "NULL"
        mesh_smooth_type = "FACE"

        if preset == "unreal":
            apply_scale_options = "FBX_SCALE_ALL"
            axis_forward = "-Z"
            axis_up = "Y"
            armature_nodetype = "NULL"
            mesh_smooth_type = "FACE"
        elif preset == "godot":
            apply_scale_options = "FBX_SCALE_ALL"
            axis_forward = "-Z"
            axis_up = "Y"
            armature_nodetype = "NULL"
            mesh_smooth_type = "FACE"
        elif preset == "standard":
            apply_scale_options = "FBX_SCALE_NONE"
            axis_forward = "-Z"
            axis_up = "Y"

        op = bpy.ops.export_scene.fbx
        raw_kwargs = {
            "filepath": str(output_path),
            "use_selection": False,
            "global_scale": global_scale,
            "apply_unit_scale": True,
            "apply_scale_options": apply_scale_options,
            "use_space_transform": True,
            "bake_space_transform": False,
            "object_types": {"ARMATURE", "MESH", "EMPTY"},
            "use_mesh_modifiers": use_mesh_modifiers,
            "use_mesh_modifiers_render": True,
            "mesh_smooth_type": mesh_smooth_type,
            "use_subsurf": False,
            "use_mesh_edges": False,
            "use_tspace": True,
            "use_triangles": bool(triangulate and not (has_shape_keys and preserve_shape_keys)),
            "use_custom_props": True,
            "add_leaf_bones": add_leaf_bones,
            "primary_bone_axis": "Y",
            "secondary_bone_axis": "X",
            "armature_nodetype": armature_nodetype,
            "use_armature_deform_only": False,
            "bake_anim": do_bake_anim,
            "bake_anim_use_all_bones": True,
            "bake_anim_use_nla_strips": False,
            "bake_anim_use_all_actions": True,
            "bake_anim_force_startend_keying": True,
            "bake_anim_step": 1.0,
            "bake_anim_simplify_factor": simplify_anim,
            "path_mode": fbx_path_mode,
            "embed_textures": embed_textures,
            "colors_type": "SRGB",
            "axis_forward": axis_forward,
            "axis_up": axis_up,
        }
        kwargs = filter_operator_kwargs(op, raw_kwargs)
        anim_ctx = capture_animation_context(gltf_rest or {})
        use_native_yup = not has_armature
        _run_fbx_export_unified(op, kwargs, anim_ctx, native_yup=use_native_yup)

    elif out_format == "obj":
        normalize_materials_for_legacy_export()
        if gltf_rest:
            capture_animation_context(gltf_rest)
        if hasattr(bpy.ops.wm, "obj_export"):
            op = bpy.ops.wm.obj_export
            kwargs = filter_operator_kwargs(
                op,
                {
                    "filepath": str(output_path),
                    "global_scale": global_scale,
                    "export_uv": True,
                    "export_normals": True,
                    "export_materials": True,
                    "export_triangulated_mesh": triangulate,
                    "path_mode": "COPY",
                    "forward_axis": "NEGATIVE_Z",
                    "up_axis": "Y",
                },
            )
            op(**kwargs)
        else:
            op = bpy.ops.export_scene.obj
            kwargs = filter_operator_kwargs(
                op,
                {
                    "filepath": str(output_path),
                    "global_scale": global_scale,
                    "use_uvs": True,
                    "use_normals": True,
                    "use_materials": True,
                    "use_triangles": triangulate,
                    "path_mode": "COPY",
                    "axis_forward": "-Z",
                    "axis_up": "Y",
                },
            )
            op(**kwargs)
        if has_armature or has_actions:
            warnings.append("OBJ 格式规范本身不支持骨骼和动画，仅导出了静态网格与材质。")

    elif out_format == "glb":
        op = bpy.ops.export_scene.gltf
        kwargs = filter_operator_kwargs(
            op,
            {
                "filepath": str(output_path),
                "export_format": "GLB",
                "export_texcoords": True,
                "export_normals": True,
                "export_tangents": True,
                "export_materials": "EXPORT",
                "export_animations": export_animations,
                "export_skins": True,
                "export_morph": preserve_shape_keys,
                "export_yup": True,
            },
        )
        op(**kwargs)
    else:
        raise ValueError(f"不支持的输出格式: {out_format}")

    return warnings


def main() -> int:
    report_path: Path | None = None
    try:
        cfg = parse_args()
        report_path = Path(cfg["report_path"])
        input_path = Path(cfg["input"])
        output_path = Path(cfg["output"])
        output_path.parent.mkdir(parents=True, exist_ok=True)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        gltf_rest = read_gltf_rest_transforms(input_path)
        import_model(input_path)

        stats = inspect_scene()

        extract_tex = bool(cfg.get("extract_textures", False))
        unity_setup = bool(
            cfg.get("generate_unity_animator", False)
            and cfg.get("preset", "unity").lower() == "unity"
            and cfg.get("output_format", "fbx").lower() == "fbx"
        )
        need_persistent_tex = extract_tex or unity_setup
        saved_tex_map: dict[str, str] = {}
        tex_dir: Path | None = None
        tex_dir_str = None
        tmp_tex_ctx = None
        repacked_count = 0

        try:
            if stats["image_count"] > 0:
                if need_persistent_tex:
                    tex_dir = output_path.parent / f"{output_path.stem}_textures"
                    saved_tex_map = prepare_images_for_export(tex_dir)
                    tex_dir_str = str(tex_dir)
                else:
                    # Still materialize unique PNG files in a temp dir so FBX/OBJ
                    # write valid filenames and embed all textures without colliding.
                    tmp_tex_ctx = tempfile.TemporaryDirectory(prefix="smb_tex_")
                    saved_tex_map = prepare_images_for_export(Path(tmp_tex_ctx.name))

            manifest, mat_warnings, channel_records = inspect_materials_and_warnings(saved_tex_map)

            if need_persistent_tex and stats["image_count"] > 0 and tex_dir is not None:
                try:
                    repacked_count = synthesize_engine_pbr_maps(tex_dir, manifest, channel_records)
                except Exception as rep_exc:
                    mat_warnings.append(f"合成 Unity PBR 通道贴图时出现警告（已跳过）: {rep_exc}")

            # Check for negative-scale objects (mirroring risk in engines)
            neg_scale_objs = [
                o.name
                for o in bpy.data.objects
                if o.type == "MESH" and (o.scale.x < 0 or o.scale.y < 0 or o.scale.z < 0)
            ]
            if neg_scale_objs:
                sample = ", ".join(neg_scale_objs[:5])
                mat_warnings.append(
                    f"检测到 {len(neg_scale_objs)} 个带负缩放的网格 ({sample})，导入引擎后可能出现法线翻转/背面剔除异常。"
                )

            manifest_path_str = None
            if cfg.get("export_material_manifest", False):
                manifest_path = output_path.parent / f"{output_path.stem}_materials.json"
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                manifest_path_str = str(manifest_path)

            export_warnings = export_model(output_path, cfg, stats, gltf_rest=gltf_rest)
        finally:
            if tmp_tex_ctx is not None:
                tmp_tex_ctx.cleanup()
        if not output_path.exists():
            raise RuntimeError(f"Blender 执行完成，但未生成输出文件: {output_path}")

        report = {
            "ok": True,
            "input": str(input_path),
            "output": str(output_path),
            "output_size_bytes": output_path.stat().st_size,
            "textures_dir": tex_dir_str,
            "extracted_texture_count": len(saved_tex_map) + repacked_count,
            "repacked_pbr_map_count": repacked_count,
            "material_manifest": manifest_path_str,
            "materials": manifest,
            "stats": stats,
            "warnings": mat_warnings + export_warnings,
        }
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return 0
    except Exception as exc:
        err_report = {
            "ok": False,
            "error": str(exc),
            "traceback": traceback.format_exc(),
        }
        if report_path is not None:
            try:
                report_path.write_text(
                    json.dumps(err_report, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        print(f"[WORKER_ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
