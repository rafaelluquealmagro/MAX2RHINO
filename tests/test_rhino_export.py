"""End-to-end export tests for the 1,000 mm synthetic scene and comprehensive scene."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import rhino3dm as r3d

from max2rhino.core.schema import ExportOptions
from max2rhino.pipeline import ExportPipeline
from max2rhino.validation.validator import normalize_portable_relpath
from tests.synthetic_scene import build_comprehensive_scene, build_minimal_1000mm_scene


def test_minimal_1000mm_scene_roundtrip(tmp_path: Path) -> None:
    asset_root = tmp_path / "assets"
    out_3dm = tmp_path / "export" / "Proyecto.3dm"
    scene, _ = build_minimal_1000mm_scene(asset_root)

    pipeline = ExportPipeline()
    report = pipeline.export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm)),
    )

    assert report.success is True
    assert out_3dm.is_file()
    assert (out_3dm.parent / "Textures" / "albedo.png").is_file()
    assert out_3dm.with_suffix(".report.json").is_file()
    assert out_3dm.with_suffix(".report.md").is_file()

    # Read back with rhino3dm and verify real scale, geometry, instances, materials & relative paths
    doc = r3d.File3dm.Read(str(out_3dm))
    assert doc.Settings.ModelUnitSystem == r3d.UnitSystem.Millimeters
    assert doc.Settings.SaveTextureBitmapsInFile is False

    # Nested layers: Architecture -> Architecture::Glazing, Architecture::Panels
    layer_paths = {l.FullPath for l in doc.Layers}
    assert "Architecture::Glazing" in layer_paths
    assert "Architecture::Panels" in layer_paths

    # Group preserved
    assert any(g.Name == "RepeatedPanels" for g in doc.AllGroups)

    # Placed objects: 1 glass mesh cube + 2 block instances
    placed = [o for o in doc.Objects if not o.Attributes.IsInstanceDefinitionObject]
    glass_objs = [o for o in placed if o.Attributes.Name == "GlassCube_1000mm"]
    assert len(glass_objs) == 1
    bb = glass_objs[0].Geometry.GetBoundingBox(True)
    assert bb.Max.X - bb.Min.X == pytest.approx(1000.0, abs=1e-4)
    assert bb.Max.Y - bb.Min.Y == pytest.approx(1000.0, abs=1e-4)
    assert bb.Max.Z - bb.Min.Z == pytest.approx(1000.0, abs=1e-4)

    # Normals & UVs preserved on editable Mesh
    gmesh = glass_objs[0].Geometry
    assert gmesh.Normals.Count == gmesh.Vertices.Count
    assert gmesh.TextureCoordinates.Count == gmesh.Vertices.Count

    # 2 repeated objects preserved as Rhino Block Instances sharing 1 InstanceDefinition
    assert len(doc.InstanceDefinitions) == 1
    insts = [o for o in placed if o.Geometry.ObjectType == r3d.ObjectType.InstanceReference]
    assert len(insts) == 2
    assert {o.Attributes.Name for o in insts} == {"Panel_Repeated_A", "Panel_Repeated_B"}

    # V-Ray glass material + bitmap texture relative path
    mats = {m.Name: m for m in doc.Materials}
    glass_mat = mats["VRay_ClearGlass"]
    assert glass_mat.IsPhysicallyBased is True
    assert glass_mat.PhysicallyBased.Opacity < 0.1
    assert glass_mat.PhysicallyBased.OpacityIOR == pytest.approx(1.52, abs=1e-4)
    meta = json.loads(glass_mat.GetUserString("Max2Rhino.VRaySourceJSON"))
    assert meta["source_class"] == "VRayMtl"

    wood_mat = mats["VRay_WoodBitmap"]
    tex = wood_mat.GetTexture(r3d.TextureType.Bitmap)
    assert normalize_portable_relpath(tex.FileName) == "Textures/albedo.png"
    assert normalize_portable_relpath(tex.FileReference.RelativePath) == "Textures/albedo.png"
    assert tex.Repeat.X == pytest.approx(2.0)

    # Camera exported as NamedView
    assert len(doc.NamedViews) == 1
    assert doc.NamedViews[0].Name == "Cam_Synthetic_Main"
    assert doc.NamedViews[0].Viewport.Camera35mmLensLength == pytest.approx(35.0, abs=0.01)


def test_unit_conversion_mm_to_meters(tmp_path: Path) -> None:
    asset_root = tmp_path / "assets"
    out_3dm = tmp_path / "export_m" / "Proyecto_m.3dm"
    scene, _ = build_minimal_1000mm_scene(asset_root)

    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm), target_units="Meters"),
    )
    assert report.success is True
    doc = r3d.File3dm.Read(str(out_3dm))
    assert doc.Settings.ModelUnitSystem == r3d.UnitSystem.Meters
    placed = [o for o in doc.Objects if not o.Attributes.IsInstanceDefinitionObject]
    glass = next(o for o in placed if o.Attributes.Name == "GlassCube_1000mm")
    bb = glass.Geometry.GetBoundingBox(True)
    assert bb.Max.X - bb.Min.X == pytest.approx(1.0, abs=1e-5)


def test_comprehensive_multimat_proxy_lights_and_diagnostics(tmp_path: Path) -> None:
    asset_root = tmp_path / "assets"
    out_3dm = tmp_path / "export_full" / "FullScene.3dm"
    scene, _ = build_comprehensive_scene(asset_root)

    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm)),
    )
    assert report.success is True
    assert len(report.deduplicated_textures) == 1
    assert len(report.collisions_resolved) == 1
    assert len(report.missing_textures) == 1
    assert len(report.procedural_maps) == 1

    doc = r3d.File3dm.Read(str(out_3dm))
    placed = [o for o in doc.Objects if not o.Attributes.IsInstanceDefinitionObject]

    # Multi/Sub-Object mesh split into 2 grouped sub-meshes (ID1 & ID2)
    mm_parts = [o for o in placed if o.Attributes.GetUserString("Max2Rhino.SplitFromMultiMat") == "true"]
    assert len(mm_parts) == 2
    assert {o.Attributes.GetUserString("Max2Rhino.MaterialID") for o in mm_parts} == {"1", "2"}

    # Proxy exported as placeholder with path recorded
    proxies = [o for o in placed if o.Attributes.GetUserString("Max2Rhino.IsProxyPlaceholder") == "true"]
    assert len(proxies) == 1
    assert proxies[0].Attributes.GetUserString("Max2Rhino.ProxyKind") == "vrmesh"

    # Lights exported
    lights = [o for o in placed if o.Geometry.ObjectType == r3d.ObjectType.Light]
    assert len(lights) == 3

    # Verify Metal material kept indirect normal + roughness + deduplicated albedo textures
    mats = {m.Name: m for m in doc.Materials}
    metal = mats["VRay_BrushedMetal"]
    assert normalize_portable_relpath(metal.GetTexture(r3d.TextureType.Bitmap).FileName) == "Textures/albedo.png"
    assert normalize_portable_relpath(metal.GetTexture(r3d.TextureType.Bump).FileName) == "Textures/panel_normal.png"
    assert normalize_portable_relpath(metal.GetTexture(r3d.TextureType.PBR_Roughness).FileName) == "Textures/panel_roughness.png"
