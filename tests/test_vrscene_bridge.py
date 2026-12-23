"""Tests for optional V-Ray 7 companion .vrscene MAXScript command generation."""

from __future__ import annotations

from max2rhino.extraction.vrscene_bridge import VRSceneExportPlan, build_vrscene_export_script


def test_build_vrscene_export_script_uses_verified_flags() -> None:
    plan = VRSceneExportPlan(
        output_vrscene_path="exports/Proyecto.vrscene",
        strip_paths=True,
        separate_files=False,
        export_lights=True,
        export_nodes=True,
        prefix="M2R_",
    )
    script = build_vrscene_export_script(plan)
    assert "vrayExportVRScene" in script
    assert "stripPaths:true" in script
    assert "separateFiles:false" in script
    assert "exportLights:true" in script
    assert "exportNodes:true" in script
    assert 'prefix:"M2R_"' in script
    assert "Proyecto.vrscene" in script
