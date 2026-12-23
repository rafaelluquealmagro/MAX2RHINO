"""Relocation portability test: moves .3dm + Textures/ to a new folder after deleting source assets."""

from __future__ import annotations

import shutil
from pathlib import Path

from max2rhino.core.schema import ExportOptions
from max2rhino.pipeline import ExportPipeline
from max2rhino.validation.validator import validate_3dm_bundle
from tests.synthetic_scene import build_comprehensive_scene


def test_bundle_survives_relocation_after_deleting_sources(tmp_path: Path) -> None:
    asset_root = tmp_path / "original_3dsmax_assets"
    export_dir = tmp_path / "original_export"
    out_3dm = export_dir / "PortableScene.3dm"

    scene, _ = build_comprehensive_scene(asset_root)
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm)),
    )
    assert report.success is True

    # Simulate copying ONLY the output package to another computer
    relocated_dir = tmp_path / "other_computer" / "MigratedProject"
    relocated_dir.mkdir(parents=True, exist_ok=True)
    relocated_3dm = relocated_dir / out_3dm.name
    shutil.copy2(out_3dm, relocated_3dm)
    shutil.copytree(export_dir / "Textures", relocated_dir / "Textures")

    # Delete BOTH original 3ds Max asset folder AND original export folder!
    shutil.rmtree(asset_root)
    shutil.rmtree(export_dir)
    assert not asset_root.exists()
    assert not export_dir.exists()

    # Validate relocated .3dm + Textures/ strictly on its own
    validation = validate_3dm_bundle(relocated_3dm, expected_units="Millimeters")
    assert validation["valid"] is True, validation["errors"]
    assert len(validation["textures_checked"]) >= 4
    for entry in validation["textures_checked"]:
        assert entry["exists_in_bundle"] is True
        assert entry["relative_path"].startswith("Textures/")
        assert "original_3dsmax_assets" not in entry["full_path"]
        assert "original_export" not in entry["full_path"]
