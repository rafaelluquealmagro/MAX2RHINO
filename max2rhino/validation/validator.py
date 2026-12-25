"""Post-export `.3dm` integrity, scale, texture link, and relocation portability validator."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import rhino3dm as r3d

from max2rhino.core.units import to_rhino_unit_system

_CHECKED_TEXTURE_TYPES = (
    r3d.TextureType.Bitmap,
    r3d.TextureType.Bump,
    r3d.TextureType.PBR_Roughness,
    r3d.TextureType.PBR_Metallic,
    r3d.TextureType.Transparency,
    r3d.TextureType.PBR_Emission,
    r3d.TextureType.PBR_Clearcoat,
    r3d.TextureType.PBR_ClearcoatRoughness,
    r3d.TextureType.PBR_Displacement,
    r3d.TextureType.PBR_AmbientOcclusion,
)


def normalize_portable_relpath(path_str: str) -> str:
    """Normalize Windows/POSIX separators to forward slashes for portable relative paths."""
    return path_str.replace("\\", "/") if path_str else ""


def _is_absolute_any_os(path_str: str) -> bool:
    if not path_str:
        return False
    if os.path.isabs(path_str):
        return True
    # POSIX absolute paths (/...) and slash-style UNC paths (//server/share)
    if path_str.startswith("/"):
        return True
    # Windows rooted paths (\...) and UNC paths (\\server\share)
    if path_str.startswith("\\"):
        return True
    # Windows drive-letter paths: C:\..., C:/..., or drive-relative C:rel
    if len(path_str) >= 2 and path_str[0].isascii() and path_str[0].isalpha() and path_str[1] == ":":
        return True
    return False


def validate_3dm_bundle(
    path_3dm: str | Path,
    textures_folder_name: str = "Textures",
    expected_units: Optional[str] = None,
) -> Dict[str, Any]:
    """Read back an exported `.3dm` and validate integrity, units, objects, and relative textures."""
    file_path = Path(path_3dm)
    errors: List[str] = []
    warnings: List[str] = []

    if not file_path.is_file():
        return {
            "valid": False,
            "errors": [f".3dm file does not exist: {file_path}"],
            "warnings": [],
        }

    doc = r3d.File3dm.Read(str(file_path))
    if doc is None:
        return {
            "valid": False,
            "errors": [f"rhino3dm failed to read back archive: {file_path}"],
            "warnings": [],
        }

    # Check units
    actual_units = doc.Settings.ModelUnitSystem
    if expected_units is not None:
        expected_enum = to_rhino_unit_system(expected_units)
        if actual_units != expected_enum:
            errors.append(f"Unit mismatch: expected {expected_enum}, got {actual_units}")

    if doc.Settings.SaveTextureBitmapsInFile:
        warnings.append("SaveTextureBitmapsInFile is True (textures may be embedded/duplicated inside .3dm).")

    # Filter out instance definition sub-objects when counting placed scene objects
    placed_objects = [o for o in doc.Objects if not o.Attributes.IsInstanceDefinitionObject]
    meshes = [o for o in placed_objects if o.Geometry.ObjectType == r3d.ObjectType.Mesh]
    instances = [o for o in placed_objects if o.Geometry.ObjectType == r3d.ObjectType.InstanceReference]
    lights = [o for o in placed_objects if o.Geometry.ObjectType == r3d.ObjectType.Light]

    # Count preserved polygon topology (including block definition meshes)
    quads_count = 0
    triangles_count = 0
    ngon_objects_count = 0
    for obj in doc.Objects:
        if obj.Geometry.ObjectType == r3d.ObjectType.Mesh:
            quads_count += int(obj.Geometry.Faces.QuadCount)
            triangles_count += int(obj.Geometry.Faces.TriangleCount)
            if obj.Attributes.GetUserString("Max2Rhino.OriginalNgonCount"):
                ngon_objects_count += 1

    scene_variant = ""
    for i in range(doc.Strings.Count):
        if doc.Strings.GetKey(i) == "Max2Rhino.SceneVariant":
            scene_variant = doc.Strings.GetValue(i)
            break

    # Inspect materials and verify every referenced texture uses a relative path and exists on disk
    bundle_dir = file_path.parent
    checked_textures: List[Dict[str, Any]] = []
    absolute_texture_paths: List[str] = []
    missing_bundle_textures: List[str] = []

    for mat in doc.Materials:
        for tt in _CHECKED_TEXTURE_TYPES:
            tex = mat.GetTexture(tt)
            if tex is None:
                continue
            fname = tex.FileName or ""
            rel = tex.FileReference.RelativePath if tex.FileReference else ""
            full = tex.FileReference.FullPath if tex.FileReference else ""
            if not fname and not rel and not full:
                continue

            if _is_absolute_any_os(fname) or _is_absolute_any_os(rel) or _is_absolute_any_os(full):
                absolute_texture_paths.append(
                    f"{mat.Name}/{tt}: file={fname!r}, rel={rel!r}, full={full!r}"
                )

            ref_to_check = rel or fname
            normalized_rel = normalize_portable_relpath(ref_to_check)
            if _is_absolute_any_os(ref_to_check):
                # Skip filesystem probes (is_file/stat) on rejected absolute, drive, or UNC paths
                # to avoid network lookups and false exists_in_bundle=True reports.
                exists = False
                size_bytes = 0
            else:
                resolved = bundle_dir / normalized_rel
                exists = resolved.is_file()
                size_bytes = resolved.stat().st_size if exists else 0
                if not exists:
                    missing_bundle_textures.append(f"{mat.Name}/{tt}: {ref_to_check}")
            checked_textures.append(
                {
                    "material": mat.Name,
                    "slot": str(tt),
                    "file_name": fname,
                    "relative_path": rel,
                    "normalized_relative_path": normalized_rel,
                    "full_path": full,
                    "exists_in_bundle": exists,
                    "size_bytes": size_bytes,
                }
            )

    if absolute_texture_paths:
        errors.append(f"Absolute texture paths found in .3dm: {absolute_texture_paths}")
    if missing_bundle_textures:
        errors.append(f"Textures referenced by .3dm missing from bundle: {missing_bundle_textures}")

    textures_dir = bundle_dir / textures_folder_name
    textures_dir_exists = textures_dir.is_dir()
    if checked_textures and not textures_dir_exists:
        errors.append(f"Textures directory missing: {textures_dir}")

    return {
        "valid": len(errors) == 0,
        "scene_variant": scene_variant or "unknown",
        "file_size_bytes": file_path.stat().st_size,
        "units": str(actual_units),
        "save_bitmaps_in_file": bool(doc.Settings.SaveTextureBitmapsInFile),
        "layers_count": len(doc.Layers),
        "groups_count": len(doc.AllGroups),
        "materials_count": len(doc.Materials),
        "instance_definitions_count": len(doc.InstanceDefinitions),
        "placed_objects_count": len(placed_objects),
        "meshes_count": len(meshes),
        "instances_count": len(instances),
        "lights_count": len(lights),
        "quads_count": quads_count,
        "triangles_count": triangles_count,
        "ngon_objects_count": ngon_objects_count,
        "named_views_count": len(doc.NamedViews),
        "textures_checked": checked_textures,
        "textures_dir_exists": textures_dir_exists,
        "errors": errors,
        "warnings": warnings,
    }


def validate_relocated_bundle(
    source_3dm_path: str | Path,
    textures_folder_name: str = "Textures",
    expected_units: Optional[str] = None,
) -> Dict[str, Any]:
    """Copy `.3dm` + `Textures/` into a fresh isolated temp folder and re-validate portability."""
    src_3dm = Path(source_3dm_path)
    src_tex_dir = src_3dm.parent / textures_folder_name

    with tempfile.TemporaryDirectory(prefix="max2rhino_reloc_") as tmp_dir:
        dest_dir = Path(tmp_dir) / "MovedProject"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_3dm = dest_dir / src_3dm.name
        shutil.copy2(src_3dm, dest_3dm)
        if src_tex_dir.is_dir():
            shutil.copytree(src_tex_dir, dest_dir / textures_folder_name)
        result = validate_3dm_bundle(
            dest_3dm,
            textures_folder_name=textures_folder_name,
            expected_units=expected_units,
        )
        result["relocated_test"] = True
        return result


def validate_dual_relocated_bundle(
    native_3dm_path: str | Path,
    vray_3dm_path: str | Path,
    textures_folder_name: str = "Textures",
    vrmat_path: Optional[str | Path] = None,
    expected_units: Optional[str] = None,
) -> Dict[str, Any]:
    """Copy BOTH `.3dm` scenes + optional `.vrmat` + ONE shared `Textures/` into a fresh temp folder."""
    src_native = Path(native_3dm_path)
    src_vray = Path(vray_3dm_path)
    src_tex_dir = src_native.parent / textures_folder_name

    with tempfile.TemporaryDirectory(prefix="max2rhino_dual_reloc_") as tmp_dir:
        dest_dir = Path(tmp_dir) / "MovedDualProject"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_native = dest_dir / src_native.name
        dest_vray = dest_dir / src_vray.name
        shutil.copy2(src_native, dest_native)
        shutil.copy2(src_vray, dest_vray)
        if vrmat_path and Path(vrmat_path).is_file():
            shutil.copy2(vrmat_path, dest_dir / Path(vrmat_path).name)
        if src_tex_dir.is_dir():
            shutil.copytree(src_tex_dir, dest_dir / textures_folder_name)

        res_native = validate_3dm_bundle(dest_native, textures_folder_name=textures_folder_name, expected_units=expected_units)
        res_vray = validate_3dm_bundle(dest_vray, textures_folder_name=textures_folder_name, expected_units=expected_units)
        return {
            "valid": bool(res_native["valid"] and res_vray["valid"]),
            "native": res_native,
            "vray": res_vray,
            "relocated_test": True,
        }
