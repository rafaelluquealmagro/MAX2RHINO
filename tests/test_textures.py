"""Automated tests for TextureManager: copy, SHA-256 deduplication, collision resolution, missing & procedural logging."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from max2rhino.core.schema import ExportReport, MaterialData, SceneData, TextureRef
from max2rhino.textures.manager import TextureManager, compute_sha256
from tests.synthetic_scene import generate_synthetic_textures


def test_texture_deduplication_collision_missing_and_procedural(tmp_path: Path) -> None:
    asset_root = tmp_path / "source_assets"
    export_dir = tmp_path / "export_out"
    textures = generate_synthetic_textures(asset_root)

    scene = SceneData(
        name="TexTest",
        materials={
            "m1": MaterialData(
                id="m1",
                name="MatA",
                textures=[
                    TextureRef(slot="diffuse", source_path=str(textures["albedo"])),
                    TextureRef(slot="normal", source_path=str(textures["normal"])),
                ],
            ),
            "m2": MaterialData(
                id="m2",
                name="MatB_Indirect",
                textures=[
                    TextureRef(
                        slot="diffuse",
                        source_path=str(textures["albedo_duplicate"]),
                        is_indirect=True,
                        indirect_chain=["ColorCorrection"],
                    ),
                    TextureRef(slot="reflection", source_path=str(textures["albedo_collision"])),
                    TextureRef(slot="bump", source_path=str(textures["missing"])),
                    TextureRef(slot="ao", is_procedural=True, procedural_type="VRayDirt"),
                ],
            ),
        },
    )

    report = ExportReport(
        success=False,
        output_3dm_path=str(export_dir / "TexTest.3dm"),
        textures_dir=str(export_dir / "Textures"),
    )
    mgr = TextureManager(export_dir)
    mgr.collect_for_scene(scene, report)

    tex_m1_diff = scene.materials["m1"].textures[0]
    tex_m2_dup = scene.materials["m2"].textures[0]
    tex_m2_col = scene.materials["m2"].textures[1]
    tex_m2_missing = scene.materials["m2"].textures[2]

    # Exact deduplication: identical bytes share ONE file
    assert tex_m1_diff.relative_path == "Textures/albedo.png"
    assert tex_m2_dup.relative_path == "Textures/albedo.png"
    assert len(report.deduplicated_textures) == 1

    # Collision resolution: different image named albedo.png is renamed, NOT overwritten
    assert tex_m2_col.relative_path == "Textures/albedo_2.png"
    assert tex_m2_col.collision_renamed is True
    assert len(report.collisions_resolved) == 1

    # Original resolutions and SHA-256 preserved byte-for-byte
    copied_a = export_dir / tex_m1_diff.relative_path
    copied_b = export_dir / tex_m2_col.relative_path
    assert compute_sha256(copied_a) == compute_sha256(textures["albedo"])
    assert compute_sha256(copied_b) == compute_sha256(textures["albedo_collision"])
    with Image.open(copied_a) as img_a, Image.open(copied_b) as img_b:
        assert img_a.size == (256, 256)
        assert img_b.size == (128, 128)

    # Missing file and procedural map explicitly logged
    assert not tex_m2_missing.exists
    assert str(textures["missing"]) in report.missing_textures
    assert len(report.procedural_maps) == 1
    assert report.procedural_maps[0]["procedural_type"] == "VRayDirt"
