"""Portable `.vrmat` XML material library writer for V-Ray 7 for Rhino.

Generates an open XML `.vrmat` file referencing textures strictly via relative
`Textures/<filename>` paths (zero leaked absolute source paths), preserving
core V-Ray `BRDFVRayMtl` parameters (diffuse, reflection, glossiness/roughness,
metalness, Fresnel, refraction, IOR, opacity, emission, clearcoat, anisotropy,
bump/normal).

NOTE: Loading/rendering the generated `.vrmat` inside V-Ray 7 for Rhino MUST be
verified on a Windows workstation with Rhino 8 + V-Ray 7.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.dom import minidom

from max2rhino.core.schema import MaterialData, SceneData, TextureRef

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _sanitize_url_name(name: str, fallback: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", name.strip()).strip("_.")
    return cleaned or fallback


def _add_param(parent: ET.Element, name: str, ptype: str, value: str, label: str = "") -> ET.Element:
    elem = ET.SubElement(parent, "parameter", {"name": name, "type": ptype, "label": label or name})
    val = ET.SubElement(elem, "value")
    val.text = value
    return elem


def _add_color_param(parent: ET.Element, name: str, rgb: Tuple[float, float, float]) -> ET.Element:
    elem = ET.SubElement(parent, "parameter", {"name": name, "type": "acolor", "label": name})
    val = ET.SubElement(elem, "value")
    ET.SubElement(val, "r").text = f"{float(rgb[0]):.6f}"
    ET.SubElement(val, "g").text = f"{float(rgb[1]):.6f}"
    ET.SubElement(val, "b").text = f"{float(rgb[2]):.6f}"
    return elem


def _build_bitmap_assets(
    root: ET.Element,
    mat_url: str,
    tex: TextureRef,
    slot_key: str,
) -> str:
    """Create BitmapBuffer + UVWGenChannel + TexBitmap assets using relative path."""
    rel_path = tex.relative_path.replace("\\", "/")
    buf_url = f"/{mat_url}/{slot_key}/Bitmap"
    uvw_url = f"/{mat_url}/{slot_key}/UVW"
    tex_url = f"/{mat_url}/{slot_key}"

    uvw_asset = ET.SubElement(root, "Asset", {"renderer": "vray", "url": uvw_url, "type": "UVWGen"})
    uvw_plugin = ET.SubElement(uvw_asset, "plugin")
    uvw_params = ET.SubElement(uvw_plugin, "vrayplugin", {"name": "UVWGenChannel", "type": "UVWGen"})
    uvw_p = ET.SubElement(uvw_params, "parameters")
    _add_param(uvw_p, "uvw_channel", "integer", "1")
    _add_param(uvw_p, "repeat_u", "float", f"{float(tex.repeat_uv[0]):.6f}")
    _add_param(uvw_p, "repeat_v", "float", f"{float(tex.repeat_uv[1]):.6f}")
    _add_param(uvw_p, "offset_u", "float", f"{float(tex.offset_uv[0]):.6f}")
    _add_param(uvw_p, "offset_v", "float", f"{float(tex.offset_uv[1]):.6f}")

    buf_asset = ET.SubElement(root, "Asset", {"renderer": "vray", "url": buf_url, "type": "bitmap"})
    buf_plugin = ET.SubElement(buf_asset, "plugin")
    buf_params = ET.SubElement(buf_plugin, "vrayplugin", {"name": "BitmapBuffer", "type": "bitmap"})
    buf_p = ET.SubElement(buf_params, "parameters")
    _add_param(buf_p, "file", "string", rel_path)
    # 1 = linear for data maps (normal/roughness/bump/metalness/opacity), 2 = sRGB for color
    _add_param(buf_p, "color_space", "integer", "1" if tex.treat_as_linear or tex.is_normal_map else "2")

    tex_asset = ET.SubElement(root, "Asset", {"renderer": "vray", "url": tex_url, "type": "texture"})
    tex_plugin = ET.SubElement(tex_asset, "plugin")
    tex_params = ET.SubElement(tex_plugin, "vrayplugin", {"name": "TexBitmap", "type": "texture"})
    tex_p = ET.SubElement(tex_params, "parameters")
    _add_param(tex_p, "bitmap", "plugin", buf_url)
    _add_param(tex_p, "uvwgen", "plugin", uvw_url)

    return tex_url


def compute_vrmat_asset_urls(scene: SceneData) -> Dict[str, str]:
    """Compute canonical unique `/SanitizedName` asset URLs for every exportable material in `scene`.

    Shared between `write_vrmat_library` and `Rhino3dmWriter` so `Max2Rhino.VRayMatAssetUrl`
    on `<Name>_VRAY.3dm` always matches the exact `<Asset url="/...">` inside `<Name>.vrmat`.
    """
    urls: Dict[str, str] = {}
    used_counts: Dict[str, int] = {}
    for mid, mat in scene.materials.items():
        if mat.sub_materials:
            continue
        base_url = _sanitize_url_name(mat.name, mid)
        count = used_counts.get(base_url, 0)
        used_counts[base_url] = count + 1
        final_name = base_url if count == 0 else f"{base_url}_{count + 1}"
        urls[mid] = f"/{final_name}"
    return urls


def write_vrmat_library(scene: SceneData, output_vrmat_path: str | Path) -> Path:
    """Write `<Name>.vrmat` containing portable V-Ray material definitions with relative Textures/ paths."""
    root = ET.Element("vrmat")
    asset_urls = compute_vrmat_asset_urls(scene)

    for mid, mat in scene.materials.items():
        # Skip pure Multi/Sub-Object container materials; their leaf materials are exported.
        if mat.sub_materials or mid not in asset_urls:
            continue

        mat_url = asset_urls[mid].lstrip("/")

        # Collect relative bitmap texture URLs by normalized V-Ray slot
        tex_urls: Dict[str, str] = {}
        for tex in mat.textures:
            if tex.is_procedural or not tex.relative_path:
                continue
            slot = tex.slot.lower()
            if slot in ("diffuse", "base_color", "albedo"):
                tex_urls["diffuse_tex"] = _build_bitmap_assets(root, mat_url, tex, "diffuse")
            elif slot in ("reflection", "specular"):
                tex_urls["reflect_tex"] = _build_bitmap_assets(root, mat_url, tex, "reflect")
            elif slot in ("glossiness", "reflection_glossiness", "roughness"):
                tex_urls["reflect_glossiness_tex"] = _build_bitmap_assets(root, mat_url, tex, "glossiness")
            elif slot in ("metalness", "metallic"):
                tex_urls["metalness_tex"] = _build_bitmap_assets(root, mat_url, tex, "metalness")
            elif slot in ("refraction",):
                tex_urls["refract_tex"] = _build_bitmap_assets(root, mat_url, tex, "refract")
            elif slot in ("opacity", "transparency"):
                tex_urls["opacity_tex"] = _build_bitmap_assets(root, mat_url, tex, "opacity")
            elif slot in ("bump", "normal", "normal_bump"):
                tex_urls["bump_tex"] = _build_bitmap_assets(root, mat_url, tex, "bump")
                tex_urls["bump_is_normal"] = "1" if (tex.is_normal_map or "normal" in slot) else "0"
            elif slot in ("emission", "self_illumination"):
                tex_urls["self_illumination_tex"] = _build_bitmap_assets(root, mat_url, tex, "emission")

        brdf_url = f"/{mat_url}/BRDF"
        brdf_asset = ET.SubElement(root, "Asset", {"renderer": "vray", "url": brdf_url, "type": "BRDF"})
        brdf_plugin = ET.SubElement(brdf_asset, "plugin")
        brdf_vray = ET.SubElement(brdf_plugin, "vrayplugin", {"name": "BRDFVRayMtl", "type": "BRDF"})
        bp = ET.SubElement(brdf_vray, "parameters")

        _add_color_param(bp, "diffuse", mat.diffuse_color)
        _add_color_param(bp, "reflect", mat.reflection_color)
        _add_param(bp, "reflect_glossiness", "float", f"{float(mat.reflection_glossiness):.6f}")
        _add_param(bp, "option_use_roughness", "bool", "1" if mat.use_roughness else "0")
        _add_param(bp, "metalness", "float", f"{float(mat.metalness):.6f}")
        _add_param(bp, "fresnel", "bool", "1" if mat.fresnel_reflections else "0")
        _add_param(bp, "fresnel_ior", "float", f"{float(mat.fresnel_ior):.6f}")
        _add_color_param(bp, "refract", mat.refraction_color)
        _add_param(bp, "refract_glossiness", "float", f"{float(mat.refraction_glossiness):.6f}")
        _add_param(bp, "refract_ior", "float", f"{float(mat.refraction_ior):.6f}")
        _add_param(bp, "opacity", "float", f"{float(mat.opacity):.6f}")
        _add_color_param(bp, "self_illumination", mat.emission_color)
        _add_param(bp, "self_illumination_gi", "bool", "1" if mat.emission_multiplier > 0 else "0")
        _add_param(bp, "coat_amount", "float", f"{float(mat.clearcoat_amount):.6f}")
        _add_param(bp, "coat_glossiness", "float", f"{float(mat.clearcoat_glossiness):.6f}")
        _add_param(bp, "anisotropy", "float", f"{float(mat.anisotropy):.6f}")
        _add_param(bp, "anisotropy_rotation", "float", f"{float(mat.anisotropy_rotation):.6f}")
        _add_param(bp, "bump_amount", "float", f"{float(mat.bump_amount):.6f}")

        if "diffuse_tex" in tex_urls:
            _add_param(bp, "diffuse_tex", "acolor texture", tex_urls["diffuse_tex"])
        if "reflect_tex" in tex_urls:
            _add_param(bp, "reflect_tex", "acolor texture", tex_urls["reflect_tex"])
        if "reflect_glossiness_tex" in tex_urls:
            _add_param(bp, "reflect_glossiness_tex", "float texture", tex_urls["reflect_glossiness_tex"])
        if "metalness_tex" in tex_urls:
            _add_param(bp, "metalness_tex", "float texture", tex_urls["metalness_tex"])
        if "refract_tex" in tex_urls:
            _add_param(bp, "refract_tex", "acolor texture", tex_urls["refract_tex"])
        if "opacity_tex" in tex_urls:
            _add_param(bp, "opacity_tex", "float texture", tex_urls["opacity_tex"])
        if "bump_tex" in tex_urls:
            _add_param(bp, "bump_map", "acolor texture", tex_urls["bump_tex"])
            _add_param(bp, "bump_type", "integer", tex_urls.get("bump_is_normal", "0"))
        if "self_illumination_tex" in tex_urls:
            _add_param(bp, "self_illumination_tex", "acolor texture", tex_urls["self_illumination_tex"])

        mat_asset = ET.SubElement(
            root,
            "Asset",
            {"renderer": "vray", "url": f"/{mat_url}", "type": "material"},
        )
        mat_plugin = ET.SubElement(mat_asset, "plugin")
        mat_vray = ET.SubElement(mat_plugin, "vrayplugin", {"name": "MtlSingleBRDF", "type": "material"})
        mp = ET.SubElement(mat_vray, "parameters")
        _add_param(mp, "brdf", "plugin", brdf_url)
        _add_param(mp, "double_sided", "bool", "1" if mat.two_sided else "0")

    raw_bytes = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(raw_bytes).toprettyxml(indent="  ", encoding="utf-8")
    out_path = Path(output_vrmat_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(pretty)
    return out_path
