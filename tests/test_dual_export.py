"""Automated tests for dual-scene export (<Name>.3dm + <Name>_VRAY.3dm), .vrmat, polygon preservation, and quad reconstruction."""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import rhino3dm as r3d

from max2rhino.core.schema import ExportOptions, MeshData, SceneObject
from max2rhino.extraction.polygon_utils import reconstruct_quads_from_triangles
from max2rhino.pipeline import ExportPipeline, resolve_dual_scene_paths
from max2rhino.validation.validator import validate_3dm_bundle
from tests.synthetic_scene import build_minimal_1000mm_scene


def test_resolve_dual_scene_paths_avoids_double_suffix() -> None:
    native, vray, vrmat = resolve_dual_scene_paths("exports/Proyecto.3dm")
    assert native.name == "Proyecto.3dm"
    assert vray.name == "Proyecto_VRAY.3dm"
    assert vrmat.name == "Proyecto.vrmat"

    native2, vray2, vrmat2 = resolve_dual_scene_paths("exports/Proyecto_VRAY.3dm")
    assert native2.name == "Proyecto.3dm"
    assert vray2.name == "Proyecto_VRAY.3dm"
    assert vrmat2.name == "Proyecto.vrmat"


def test_reconstruct_quads_from_triangles_respects_edge_visibility_and_mat_id() -> None:
    # Two triangles forming a single quad (0,1,2,3) along hidden diagonal (0,2)/(2,0)
    tris = [(0, 1, 2), (2, 3, 0)]
    hidden = [(False, False, True), (False, False, True)]
    mat_ids = [1, 1]
    faces, out_ids = reconstruct_quads_from_triangles(tris, hidden, mat_ids)
    assert len(faces) == 1
    assert len(faces[0]) == 4
    assert set(faces[0]) == {0, 1, 2, 3}
    assert out_ids == [1]

    # Different Material IDs MUST NOT be merged into one quad
    faces_diff, out_ids_diff = reconstruct_quads_from_triangles(tris, hidden, [1, 2])
    assert len(faces_diff) == 2
    assert out_ids_diff == [1, 2]

    # Visible diagonal edge MUST NOT be merged into one quad
    faces_vis, _ = reconstruct_quads_from_triangles(tris, [(False, False, False), (False, False, False)], mat_ids)
    assert len(faces_vis) == 2


def test_dual_scenes_preserve_layers_names_quads_and_share_root_textures(tmp_path: Path) -> None:
    asset_root = tmp_path / "src_assets"
    export_dir = tmp_path / "export_dual"
    out_3dm = export_dir / "Edificio.3dm"
    scene, _ = build_minimal_1000mm_scene(asset_root)

    # Add a 5-sided pentagon n-gon mesh to test quad-prioritized n-gon decomposition
    pentagon = MeshData(
        vertices=[
            (0.0, 0.0, 0.0),
            (1000.0, 0.0, 0.0),
            (1200.0, 800.0, 0.0),
            (500.0, 1300.0, 0.0),
            (-200.0, 800.0, 0.0),
        ],
        faces=[(0, 1, 2, 3, 4)],
        normals=[(0.0, 0.0, 1.0)] * 5,
        uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 0.6), (0.5, 1.0), (0.0, 0.6)],
        material_ids=[1],
        original_ngon_count=1,
    )
    scene.objects.append(
        SceneObject(
            id="obj_pentagon",
            name="Pentagon_Ngon",
            layer_id="lay_panels",
            material_id="mat_wood",
            mesh=pentagon,
        )
    )

    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm)),
    )

    assert report.success is True
    native_path = Path(report.output_3dm_path)
    vray_path = Path(report.output_vray_3dm_path)
    vrmat_path = Path(report.vrmat_path)
    assert native_path.name == "Edificio.3dm"
    assert vray_path.name == "Edificio_VRAY.3dm"
    assert vrmat_path.name == "Edificio.vrmat"
    assert native_path.is_file()
    assert vray_path.is_file()
    assert vrmat_path.is_file()
    assert (export_dir / "Textures" / "albedo.png").is_file()

    # Check report recorded n-gon decomposition explicitly
    assert any(i.code == "NGON_DECOMPOSED_TO_QUADS_TRIS" for i in report.issues)

    # Read back both .3dm files and verify IDENTICAL layers, names, quads & triangles
    doc_native = r3d.File3dm.Read(str(native_path))
    doc_vray = r3d.File3dm.Read(str(vray_path))

    assert {l.FullPath for l in doc_native.Layers} == {l.FullPath for l in doc_vray.Layers}
    names_native = sorted(o.Attributes.Name for o in doc_native.Objects if not o.Attributes.IsInstanceDefinitionObject)
    names_vray = sorted(o.Attributes.Name for o in doc_vray.Objects if not o.Attributes.IsInstanceDefinitionObject)
    assert names_native == names_vray
    assert "GlassCube_1000mm" in names_native
    assert "Pentagon_Ngon" in names_native

    # GlassCube_1000mm must remain EXACTLY 6 quads and 0 triangles in BOTH scenes
    glass_n = next(o for o in doc_native.Objects if o.Attributes.Name == "GlassCube_1000mm")
    glass_v = next(o for o in doc_vray.Objects if o.Attributes.Name == "GlassCube_1000mm")
    assert glass_n.Geometry.Faces.QuadCount == 6
    assert glass_n.Geometry.Faces.TriangleCount == 0
    assert glass_v.Geometry.Faces.QuadCount == 6
    assert glass_v.Geometry.Faces.TriangleCount == 0

    # Pentagon n-gon decomposed into 1 quad + 1 triangle (NOT 3 blind triangles!)
    pent_n = next(o for o in doc_native.Objects if o.Attributes.Name == "Pentagon_Ngon")
    assert pent_n.Geometry.Faces.QuadCount == 1
    assert pent_n.Geometry.Faces.TriangleCount == 1
    assert pent_n.Attributes.GetUserString("Max2Rhino.OriginalNgonCount") == "1"

    # Check material variant metadata
    native_mat = next(m for m in doc_native.Materials if m.Name == "VRay_WoodBitmap")
    vray_mat = next(m for m in doc_vray.Materials if m.Name == "VRay_WoodBitmap")
    assert native_mat.GetUserString("Max2Rhino.MaterialMode") == "native_pbr"
    assert vray_mat.GetUserString("Max2Rhino.MaterialMode") == "vray_variant"
    assert vray_mat.GetUserString("Max2Rhino.VRayMatLibraryRef") == "Edificio.vrmat"

    # Check .vrmat XML validity & relative-only texture paths (zero leaked absolute paths)
    vrmat_text = vrmat_path.read_text(encoding="utf-8")
    assert str(asset_root) not in vrmat_text
    assert "Textures/albedo.png" in vrmat_text
    tree = ET.parse(vrmat_path)
    root = tree.getroot()
    assert root.tag == "vrmat"
    assert any(el.attrib.get("name") == "BRDFVRayMtl" for el in root.iter("vrayplugin"))

    # Relocate ONLY <Name>.3dm + <Name>_VRAY.3dm + <Name>.vrmat + ONE shared Textures/ and delete sources
    moved = tmp_path / "relocated_pc" / "Edificio"
    moved.mkdir(parents=True, exist_ok=True)
    shutil.copy2(native_path, moved / native_path.name)
    shutil.copy2(vray_path, moved / vray_path.name)
    shutil.copy2(vrmat_path, moved / vrmat_path.name)
    shutil.copytree(export_dir / "Textures", moved / "Textures")
    shutil.rmtree(asset_root)
    shutil.rmtree(export_dir)

    res_n = validate_3dm_bundle(moved / "Edificio.3dm", expected_units="Millimeters")
    res_v = validate_3dm_bundle(moved / "Edificio_VRAY.3dm", expected_units="Millimeters")
    assert res_n["valid"] is True, res_n["errors"]
    assert res_v["valid"] is True, res_v["errors"]
    assert res_n["scene_variant"] == "native"
    assert res_v["scene_variant"] == "vray"
    assert res_n["quads_count"] == res_v["quads_count"]
    assert res_n["triangles_count"] == res_v["triangles_count"]
