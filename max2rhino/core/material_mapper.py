"""Map V-Ray 7 / 3ds Max materials to Rhino PhysicallyBased (PBR) parameters.

Every approximate conversion emits a clear note so limitations are never hidden.
Original V-Ray parameters are also preserved losslessly in Rhino Material UserStrings.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple

from .schema import ColorRGBA, IssueSeverity, MaterialData, TextureRef


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _luminance(rgb: Tuple[float, float, float]) -> float:
    return _clamp01(0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2])


def _to_rgba(rgb: Tuple[float, float, float], alpha: float = 1.0) -> ColorRGBA:
    return (_clamp01(rgb[0]), _clamp01(rgb[1]), _clamp01(rgb[2]), _clamp01(alpha))


@dataclass
class MappedMaterial:
    """Normalized Rhino PBR target parameters plus conversion diagnostics."""

    name: str
    source_class: str
    base_color: ColorRGBA = (0.7, 0.7, 0.7, 1.0)
    metallic: float = 0.0
    roughness: float = 0.5
    specular: float = 0.5
    specular_tint: float = 0.0
    reflective_ior: float = 1.52
    opacity: float = 1.0
    opacity_ior: float = 1.52
    opacity_roughness: float = 0.0
    clearcoat: float = 0.0
    clearcoat_roughness: float = 0.0
    anisotropic: float = 0.0
    anisotropic_rotation: float = 0.0
    subsurface: float = 0.0
    emission: ColorRGBA = (0.0, 0.0, 0.0, 1.0)
    material_archetype: str = "generic"  # glass, mirror, metal, emissive, dielectric, blend
    # Slot -> TextureRef (mapped to Rhino TextureType keys)
    pbr_textures: Dict[str, TextureRef] = field(default_factory=dict)
    notes: List[Tuple[str, IssueSeverity, str]] = field(default_factory=list)


# Maps source texture slots to normalized Rhino PBR texture slot keys.
_SLOT_MAP = {
    "diffuse": "bitmap",
    "base_color": "bitmap",
    "albedo": "bitmap",
    "roughness": "roughness",
    "glossiness": "roughness",
    "reflection_glossiness": "roughness",
    "metalness": "metallic",
    "metallic": "metallic",
    "opacity": "transparency",
    "transparency": "transparency",
    "refraction": "transparency",
    "bump": "bump",
    "normal": "bump",
    "normal_bump": "bump",
    "emission": "emission",
    "self_illumination": "emission",
    "clearcoat": "clearcoat",
    "clearcoat_roughness": "clearcoat_roughness",
    "clearcoat_bump": "clearcoat_bump",
    "displacement": "displacement",
    "ao": "ao",
    "ambient_occlusion": "ao",
    "anisotropy": "anisotropic",
    "anisotropy_rotation": "anisotropic_rotation",
    "reflection": "specular",
    "specular": "specular",
    "ior": "opacity_ior",
    "sss": "subsurface",
}


def compute_roughness(mat: MaterialData) -> float:
    """Convert V-Ray glossiness or roughness to Rhino PBR roughness [0..1]."""
    if mat.use_roughness and mat.roughness is not None:
        return _clamp01(mat.roughness)
    if mat.roughness is not None:
        return _clamp01(mat.roughness)
    # In V-Ray Mtl, glossiness = 1.0 means mirror-sharp (roughness 0.0).
    return _clamp01(1.0 - mat.reflection_glossiness)


def classify_archetype(mat: MaterialData, roughness: float) -> str:
    """Classify V-Ray material intent for clear reporting and accurate PBR defaults."""
    refl_lum = _luminance(mat.reflection_color)
    refr_lum = _luminance(mat.refraction_color)
    emit_lum = _luminance(mat.emission_color) * max(0.0, mat.emission_multiplier)
    if mat.source_class in ("VRayLightMtl",):
        return "emissive"
    if mat.source_class in ("VRayBlendMtl", "VRay2SidedMtl"):
        return "blend"
    if refr_lum > 0.15 or mat.opacity < 0.85:
        return "glass"
    if mat.metalness >= 0.5:
        return "metal"
    # Mirror in V-Ray: high reflection, Fresnel OFF (or very high IOR), low roughness
    if refl_lum >= 0.7 and (not mat.fresnel_reflections or mat.fresnel_ior >= 8.0) and roughness <= 0.1:
        return "mirror"
    if emit_lum > 0.05:
        return "emissive"
    if refl_lum > 0.05:
        return "dielectric_reflective"
    return "generic"


def map_material_to_pbr(
    mat: MaterialData,
    *,
    prefer_inverted_roughness: bool = True,
) -> MappedMaterial:
    """Convert a MaterialData IR instance into Rhino PhysicallyBased parameters."""
    roughness = compute_roughness(mat)
    archetype = classify_archetype(mat, roughness)
    refl_lum = _luminance(mat.reflection_color)
    refr_lum = _luminance(mat.refraction_color)

    mapped = MappedMaterial(
        name=mat.name,
        source_class=mat.source_class,
        material_archetype=archetype,
        roughness=roughness,
        reflective_ior=max(1.0, float(mat.fresnel_ior)),
        opacity_ior=max(1.0, float(mat.refraction_ior)),
        opacity_roughness=_clamp01(1.0 - mat.refraction_glossiness),
        clearcoat=_clamp01(mat.clearcoat_amount),
        clearcoat_roughness=_clamp01(1.0 - mat.clearcoat_glossiness),
        anisotropic=_clamp01(abs(mat.anisotropy)),
        anisotropic_rotation=_clamp01(mat.anisotropy_rotation),
        subsurface=_clamp01(mat.subsurface),
    )

    if archetype == "glass":
        # Blend diffuse/refraction tint and invert refraction luminance into opacity.
        base_rgb = (
            mat.refraction_color if refr_lum > 0.05 else mat.diffuse_color
        )
        mapped.base_color = _to_rgba(base_rgb, 1.0)
        refraction_opacity = 1.0 - refr_lum
        mapped.opacity = _clamp01(min(mat.opacity, refraction_opacity if refr_lum > 0.05 else mat.opacity))
        mapped.metallic = 0.0
        mapped.specular = max(0.5, refl_lum)
        mapped.reflective_ior = max(1.0, float(mat.refraction_ior))
        mapped.notes.append(
            (
                "MATERIAL_GLASS_APPROX",
                IssueSeverity.INFO,
                f"Material V-Ray de cristal '{mat.name}' mapeado a PBR (opacity={mapped.opacity:.3f}, IOR={mapped.opacity_ior:.2f}, roughness={mapped.roughness:.3f}). Parámetros V-Ray originales guardados en UserStrings.",
            )
        )
    elif archetype == "mirror":
        mapped.base_color = _to_rgba(mat.reflection_color, 1.0)
        mapped.metallic = 1.0
        mapped.roughness = min(roughness, 0.05)
        mapped.specular = 1.0
        mapped.opacity = _clamp01(mat.opacity)
        mapped.notes.append(
            (
                "MATERIAL_MIRROR_APPROX",
                IssueSeverity.INFO,
                f"Espejo V-Ray '{mat.name}' convertido a PBR metálico (metallic=1.0, roughness={mapped.roughness:.3f}).",
            )
        )
    elif archetype == "metal":
        # For V-Ray metals, diffuse or reflection carries the metal tint.
        diff_lum = _luminance(mat.diffuse_color)
        tint = mat.reflection_color if refl_lum > diff_lum else mat.diffuse_color
        mapped.base_color = _to_rgba(tint, 1.0)
        mapped.metallic = _clamp01(mat.metalness)
        mapped.specular = max(0.5, refl_lum)
        mapped.opacity = _clamp01(mat.opacity)
    elif archetype == "emissive":
        mult = max(0.0, mat.emission_multiplier)
        mapped.base_color = _to_rgba(mat.diffuse_color, 1.0)
        mapped.emission = _to_rgba(
            (
                min(1.0, mat.emission_color[0] * max(1.0, mult)),
                min(1.0, mat.emission_color[1] * max(1.0, mult)),
                min(1.0, mat.emission_color[2] * max(1.0, mult)),
            ),
            1.0,
        )
        mapped.opacity = _clamp01(mat.opacity)
        if mult > 1.0:
            mapped.notes.append(
                (
                    "MATERIAL_EMISSION_CLAMPED",
                    IssueSeverity.WARNING,
                    f"Intensidad emisiva ({mult:.2f}) del material '{mat.name}' recortada al rango PBR 0..1 en Rhino; valor exacto preservado en UserStrings.",
                )
            )
    elif archetype == "blend":
        mapped.base_color = _to_rgba(mat.diffuse_color, 1.0)
        mapped.metallic = _clamp01(mat.metalness)
        mapped.specular = refl_lum if refl_lum > 0.0 else 0.5
        mapped.opacity = _clamp01(mat.opacity)
        mapped.notes.append(
            (
                "MATERIAL_BLEND_APPROX",
                IssueSeverity.WARNING,
                f"Material compuesto '{mat.name}' ({mat.source_class}) convertido de forma aproximada a un único PBR base. Use el modo .vrscene acompañante para render idéntico en V-Ray for Rhino.",
            )
        )
    else:
        mapped.base_color = _to_rgba(mat.diffuse_color, 1.0)
        mapped.metallic = _clamp01(mat.metalness)
        mapped.specular = refl_lum if refl_lum > 0.0 else 0.5
        mapped.opacity = _clamp01(mat.opacity)

    # Map emission even on standard VRayMtl when self-illumination is non-black.
    if archetype != "emissive" and _luminance(mat.emission_color) > 0.001 and mat.emission_multiplier > 0.0:
        mapped.emission = _to_rgba(mat.emission_color, 1.0)

    # Bind bitmap texture references (skip procedural/missing maps — those are reported by TextureManager).
    for tex in mat.textures:
        if tex.is_procedural or not tex.relative_path:
            continue
        target_slot = _SLOT_MAP.get(tex.slot.lower())
        if target_slot is None:
            mapped.notes.append(
                (
                    "TEXTURE_SLOT_UNMAPPED",
                    IssueSeverity.WARNING,
                    f"Slot de textura '{tex.slot}' en '{mat.name}' no tiene equivalente PBR directo; se registró en UserStrings.",
                )
            )
            continue
        if target_slot == "bump" and tex.slot.lower() in ("normal", "normal_bump"):
            tex.is_normal_map = True
            tex.treat_as_linear = True
        elif target_slot in ("roughness", "metallic", "transparency", "bump", "ao", "displacement", "opacity_ior"):
            tex.treat_as_linear = True

        # For glossiness maps when use_roughness is False, bind the inverted copy for native PBR
        # without mutating the original TextureRef (so _VRAY.3dm and .vrmat keep the original bitmap).
        tex_to_bind = tex
        if tex.slot.lower() in ("glossiness", "reflection_glossiness") and not mat.use_roughness:
            inv_rel = tex.extra.get("native_roughness_relative_path")
            if prefer_inverted_roughness and inv_rel:
                tex_to_bind = replace(
                    tex,
                    slot="roughness",
                    relative_path=str(inv_rel),
                    treat_as_linear=True,
                )
            elif prefer_inverted_roughness:
                mapped.notes.append(
                    (
                        "GLOSSINESS_MAP_INVERSION_NOTE",
                        IssueSeverity.WARNING,
                        f"La textura de glossiness '{tex.relative_path}' en '{mat.name}' se enlazó al slot PBR Roughness; revise si requiere inversión (1 - glossiness) en el visor nativo de Rhino.",
                    )
                )
        elif tex_to_bind.is_normal_map and tex_to_bind.extra.get("flip_green"):
            flipped_rel = tex_to_bind.extra.get("native_opengl_normal_relative_path")
            if prefer_inverted_roughness and flipped_rel:
                tex_to_bind = replace(
                    tex_to_bind,
                    relative_path=str(flipped_rel),
                    treat_as_linear=True,
                )
            elif prefer_inverted_roughness:
                mapped.notes.append(
                    (
                        "NORMAL_MAP_FLIP_GREEN_NOTE",
                        IssueSeverity.WARNING,
                        f"El normal map '{tex_to_bind.relative_path}' en '{mat.name}' tiene flip_green activo; revise la orientación del canal verde (DirectX/OpenGL) en el visor nativo de Rhino.",
                    )
                )

        # Prefer explicit normal map over bump if both exist on the same slot.
        if target_slot in mapped.pbr_textures and mapped.pbr_textures[target_slot].is_normal_map and not tex_to_bind.is_normal_map:
            continue
        mapped.pbr_textures[target_slot] = tex_to_bind

    if mat.two_sided:
        mapped.notes.append(
            (
                "MATERIAL_TWO_SIDED_NOTE",
                IssueSeverity.INFO,
                f"Material '{mat.name}' marcado como two-sided (preservado en UserStrings).",
            )
        )

    return mapped
