"""Automated tests for V-Ray 7 -> Rhino PBR material mapping."""

from __future__ import annotations

from max2rhino.core.material_mapper import map_material_to_pbr
from max2rhino.core.schema import MaterialData, TextureRef


def test_glass_material_mapping() -> None:
    mat = MaterialData(
        id="g1",
        name="ClearGlass",
        source_class="VRayMtl",
        refraction_color=(0.95, 0.98, 1.0),
        refraction_ior=1.52,
        reflection_glossiness=0.98,
    )
    mapped = map_material_to_pbr(mat)
    assert mapped.material_archetype == "glass"
    assert mapped.opacity < 0.1
    assert mapped.opacity_ior == 1.52
    assert mapped.roughness < 0.05
    assert any(code == "MATERIAL_GLASS_APPROX" for code, _, _ in mapped.notes)


def test_mirror_and_metal_mapping() -> None:
    mirror = MaterialData(
        id="mir",
        name="Mirror",
        source_class="VRayMtl",
        reflection_color=(0.98, 0.98, 0.98),
        reflection_glossiness=1.0,
        fresnel_reflections=False,
    )
    mm = map_material_to_pbr(mirror)
    assert mm.material_archetype == "mirror"
    assert mm.metallic == 1.0
    assert mm.roughness <= 0.05

    metal = MaterialData(
        id="met",
        name="Brass",
        source_class="VRayMtl",
        reflection_color=(0.9, 0.75, 0.4),
        metalness=1.0,
        use_roughness=True,
        roughness=0.25,
        textures=[
            TextureRef(slot="normal", relative_path="Textures/nrm.png", is_normal_map=True),
            TextureRef(slot="roughness", relative_path="Textures/rgh.png"),
        ],
    )
    mmet = map_material_to_pbr(metal)
    assert mmet.material_archetype == "metal"
    assert mmet.metallic == 1.0
    assert mmet.roughness == 0.25
    assert mmet.pbr_textures["bump"].treat_as_linear is True
    assert mmet.pbr_textures["roughness"].treat_as_linear is True


def test_glossiness_map_warns_about_inversion() -> None:
    mat = MaterialData(
        id="m1",
        name="VarnishedWood",
        source_class="VRayMtl",
        use_roughness=False,
        textures=[TextureRef(slot="glossiness", relative_path="Textures/gloss.png")],
    )
    mapped = map_material_to_pbr(mat)
    assert "roughness" in mapped.pbr_textures
    assert any(code == "GLOSSINESS_MAP_INVERSION_NOTE" for code, _, _ in mapped.notes)
