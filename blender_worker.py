"""
Headless Blender worker script for high-fidelity 3D model conversion.
Invoked via:
    blender --background --factory-startup --python blender_worker.py -- --config job.json

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations
import json
import os
import re
import sys
import tempfile
import traceback
from pathlib import Path
from pathlib import Path

import bpy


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


def import_model(input_path: Path) -> None:
    ext = input_path.suffix.lower()
    if ext in (".glb", ".gltf"):
        op = bpy.ops.import_scene.gltf
        kwargs = filter_operator_kwargs(
            op,
            {
                "filepath": str(input_path),
                "merge_vertices": False,
                "import_shading": "NORMALS",
                "bone_heuristic": "BLENDER",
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


def extract_textures(tex_dir: Path) -> dict[str, str]:
    """Save all scene images as lossless PNGs and return {image.name: saved_filename}."""
    tex_dir.mkdir(parents=True, exist_ok=True)
    saved_map: dict[str, str] = {}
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


def normalize_materials_for_legacy_export() -> None:
    """
    Adjust Principled BSDF graphs for Blender's FBX / OBJ `PrincipledBSDFWrapper`:
    1. When Base Color is linked directly to an Image Texture, reset the unused
       Base Color default_value from Blender's 0.8 gray to (1, 1, 1, 1) so Unity
       does not multiply the Base Map by 0.8.
    2. When glTF importer inserted a Multiply Mix node (baseColorTexture * baseColorFactor),
       connect TEX_IMAGE directly to Base Color and move the constant tint factor
       into Base Color's default_value so FBX preserves BOTH texture and tint.
    """
    for mat in bpy.data.materials:
        if not (mat.use_nodes and mat.node_tree):
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bsdf:
            continue

        base_sock = bsdf.inputs.get("Base Color")
        if base_sock and base_sock.is_linked:
            link = base_sock.links[0]
            src_node = link.from_node

            if src_node.type == "TEX_IMAGE":
                base_sock.default_value = (1.0, 1.0, 1.0, 1.0)
            elif src_node.type == "MIX" and getattr(src_node, "data_type", "") == "RGBA" and getattr(src_node, "blend_type", "") == "MULTIPLY":
                tex_socket = None
                factor_rgba = None
                for inp in src_node.inputs:
                    if inp.type != "RGBA":
                        continue
                    if inp.is_linked and inp.links[0].from_node.type == "TEX_IMAGE":
                        tex_socket = inp.links[0].from_socket
                    elif not inp.is_linked:
                        v = inp.default_value
                        factor_rgba = (float(v[0]), float(v[1]), float(v[2]), float(v[3]) if len(v) > 3 else 1.0)
                if tex_socket is not None:
                    mat.node_tree.links.remove(link)
                    mat.node_tree.links.new(tex_socket, base_sock)
                    base_sock.default_value = factor_rgba if factor_rgba is not None else (1.0, 1.0, 1.0, 1.0)

        alpha_sock = bsdf.inputs.get("Alpha")
        if alpha_sock and alpha_sock.is_linked and float(alpha_sock.default_value) < 0.001:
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


def inspect_materials_and_warnings(saved_tex_map: dict[str, str]) -> tuple[list[dict], list[str]]:
    manifest: list[dict] = []
    warnings: list[str] = []
    pbr_ext_warned = False

    for mat in bpy.data.materials:
        entry: dict = {
            "name": mat.name,
            "use_backface_culling": bool(getattr(mat, "use_backface_culling", False)),
            "blend_method": str(getattr(mat, "blend_method", "OPAQUE")),
            "alpha_threshold": float(getattr(mat, "alpha_threshold", 0.5)),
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

                # Warn on advanced glTF PBR extensions that FBX cannot preserve natively
                coat = entry["pbr"].get("Coat Weight", 0.0) or 0.0
                trans = entry["pbr"].get("Transmission Weight", 0.0) or 0.0
                if not pbr_ext_warned and (coat > 0.001 or trans > 0.001):
                    warnings.append(
                        "检测到 Clearcoat / Transmission 等高级 PBR 材质属性；FBX 规范原生不支持这些扩展，建议在引擎内结合 materials.json 微调材质球。"
                    )
                    pbr_ext_warned = True

        manifest.append(entry)

    return manifest, warnings


def export_model(output_path: Path, cfg: dict, stats: dict) -> list[str]:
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
        op(**kwargs)

    elif out_format == "obj":
        normalize_materials_for_legacy_export()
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
        import_model(input_path)

        stats = inspect_scene()

        extract_tex = bool(cfg.get("extract_textures", False))
        saved_tex_map: dict[str, str] = {}
        tex_dir_str = None
        tmp_tex_ctx = None

        try:
            if stats["image_count"] > 0:
                if extract_tex:
                    tex_dir = output_path.parent / f"{output_path.stem}_textures"
                    saved_tex_map = prepare_images_for_export(tex_dir)
                    tex_dir_str = str(tex_dir)
                else:
                    # Still materialize unique PNG files in a temp dir so FBX/OBJ
                    # write valid filenames and embed all textures without colliding.
                    tmp_tex_ctx = tempfile.TemporaryDirectory(prefix="smb_tex_")
                    saved_tex_map = prepare_images_for_export(Path(tmp_tex_ctx.name))

            manifest, mat_warnings = inspect_materials_and_warnings(saved_tex_map)
            manifest_path_str = None
            if cfg.get("export_material_manifest", False):
                manifest_path = output_path.parent / f"{output_path.stem}_materials.json"
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                manifest_path_str = str(manifest_path)

            export_warnings = export_model(output_path, cfg, stats)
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
            "extracted_texture_count": len(saved_tex_map),
            "material_manifest": manifest_path_str,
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
