"""Automated tests for the P0-P2 Max2Rhino improvements."""

from __future__ import annotations

import math
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image
import rhino3dm as r3d

from max2rhino.conversion.vrmat_writer import compute_vrmat_asset_urls, write_vrmat_library
from max2rhino.core.schema import (
    ExportOptions,
    ExportReport,
    MaterialData,
    MeshData,
    SceneData,
    SceneObject,
    TextureRef,
)
from max2rhino.extraction.polygon_utils import (
    compute_normals_from_smoothing_groups,
    expand_uv_seams,
)
from max2rhino.pipeline import ExportPipeline
from max2rhino.textures.glossiness import invert_glossiness_to_roughness
from max2rhino.textures.manager import TextureManager, detect_udim_pattern
from max2rhino.validation.validator import normalize_portable_relpath


def _make_solid_png(path: Path, size: tuple[int, int] = (16, 16), value: int | tuple[int, int, int] = 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, int):
        img = Image.new("L", size, color=value)
    else:
        img = Image.new("RGB", size, color=value)
    img.save(path, format="PNG")
    return path


def test_expand_uv_seams_preserves_quads_and_distinct_uvs() -> None:
    # Two adjacent quads sharing vertices (1, 2) with DIFFERENT UV islands
    verts = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 1.0, 0.0),
    ]
    faces = [(0, 1, 2, 3), (1, 4, 5, 2)]
    uv_coords = [
        (0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0),  # island A
        (0.6, 0.0), (1.0, 0.0), (1.0, 1.0), (0.6, 1.0),  # island B (seam along shared edge!)
    ]
    face_uv_indices = [(0, 1, 2, 3), (4, 5, 6, 7)]
    norms = [(0.0, 0.0, 1.0)] * 6

    out_v, out_f, out_uv, out_n = expand_uv_seams(verts, faces, face_uv_indices, uv_coords, normals=norms)
    assert len(out_f) == 2
    assert all(len(f) == 4 for f in out_f), "Quads must stay quads after UV seam split"
    # Shared edge vertices 1 and 2 must be duplicated because their UVs differ across the seam
    assert len(out_v) == 8
    assert len(out_uv) == 8
    assert len(out_n) == 8
    # Verify exact UVs per corner
    assert out_uv[out_f[0][1]] == (0.5, 0.0)
    assert out_uv[out_f[1][0]] == (0.6, 0.0)
    assert out_uv[out_f[0][2]] == (0.5, 1.0)
    assert out_uv[out_f[1][3]] == (0.6, 1.0)


def test_compute_normals_from_smoothing_groups_splits_hard_edges() -> None:
    # L-shaped corner: XY quad (normal +Z) and XZ quad (normal -Y) sharing edge (0, 1)
    verts = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (1.0, 0.0, 1.0),
        (0.0, 0.0, 1.0),
    ]
    faces = [(0, 1, 2, 3), (1, 0, 5, 4)]
    uv_idx = [(0, 1, 2, 3), (1, 0, 4, 5)]

    # Distinct smoothing groups (1 vs 2) -> hard edge split on shared vertices
    sv, sf, sn, suv = compute_normals_from_smoothing_groups(verts, faces, [1, 2], uv_idx)
    assert len(sv) == 8
    assert suv == uv_idx
    n0 = sn[sf[0][0]]
    n1 = sn[sf[1][1]]
    assert abs(n0[2] - 1.0) < 1e-4
    # Face (1, 0, 5, 4): (0-1) = (-1,0,0), (5-0) = (0,0,1) -> cross = (0, +1, 0)
    assert abs(n1[1] - 1.0) < 1e-4

    # Shared smoothing group (1 & 1) -> smooth averaged normal across edge
    sv2, sf2, sn2, _ = compute_normals_from_smoothing_groups(verts, faces, [1, 1], uv_idx)
    assert len(sv2) == 6
    ns = sn2[sf2[0][0]]
    expected = 1.0 / math.sqrt(2.0)
    assert abs(ns[2] - expected) < 1e-3
    assert abs(ns[1] - expected) < 1e-3

    # SG 0 -> flat shaded per face
    sv3, sf3, sn3, _ = compute_normals_from_smoothing_groups(verts, faces, [0, 0], None)
    assert len(sv3) == 8
    assert abs(sn3[sf3[0][0]][2] - 1.0) < 1e-4


def test_vrmat_asset_url_matches_vray_3dm_for_spaces_accents_and_duplicates(tmp_path: Path) -> None:
    scene = SceneData(name="UrlAlign", source_units="Millimeters", target_units="Millimeters")
    scene.materials["m1"] = MaterialData(id="m1", name="Madera Roble Ámbar")
    scene.materials["m2"] = MaterialData(id="m2", name="Madera Roble Ámbar")  # duplicate name
    scene.materials["m3"] = MaterialData(id="m3", name="Cristal / Claro")

    urls = compute_vrmat_asset_urls(scene)
    assert len(set(urls.values())) == 3
    assert urls["m1"] != urls["m2"]

    out_3dm = tmp_path / "Proyecto.3dm"
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(out_3dm),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            write_report_files=False,
        ),
    )
    assert report.success is True
    assert report.vrmat_path is not None
    assert report.output_vray_3dm_path is not None

    tree = ET.parse(report.vrmat_path)
    xml_urls = {
        a.attrib["url"]
        for a in tree.getroot().findall("Asset")
        if a.attrib.get("type") == "material"
    }
    assert xml_urls == set(urls.values())

    vray_doc = r3d.File3dm.Read(report.output_vray_3dm_path)
    assert vray_doc is not None
    doc_urls = {m.GetUserString("Max2Rhino.VRayMatAssetUrl") for m in vray_doc.Materials}
    assert doc_urls == xml_urls


def test_glossiness_inversion_only_targets_native_scene(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_tex"
    gloss_path = _make_solid_png(src_dir / "oak_gloss.png", size=(16, 16), value=200)

    # Direct helper check: pixel value 200 -> inverted 55, source untouched
    out_dir = tmp_path / "direct_out"
    inv = invert_glossiness_to_roughness(gloss_path, out_dir)
    assert inv is not None and inv.is_file()
    with Image.open(gloss_path) as orig_img:
        assert orig_img.getpixel((0, 0)) == 200
    with Image.open(inv) as inv_img:
        assert inv_img.getpixel((0, 0)) == 55

    # Full dual export check: native .3dm links oak_gloss_roughness.png, _VRAY.3dm & .vrmat keep oak_gloss.png
    scene = SceneData(name="GlossRoom", source_units="Millimeters", target_units="Millimeters")
    scene.materials["oak"] = MaterialData(
        id="oak",
        name="Oak",
        use_roughness=False,
        textures=[TextureRef(slot="reflection_glossiness", source_path=str(gloss_path))],
    )
    scene.objects.append(
        SceneObject(
            id="obj1",
            name="Box",
            material_id="oak",
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                faces=[(0, 1, 2, 3)],
                uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            ),
        )
    )

    export_dir = tmp_path / "export"
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(export_dir / "Room.3dm"),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            write_report_files=False,
        ),
    )
    assert report.success is True
    assert any(i.code == "GLOSSINESS_MAP_INVERTED_FOR_NATIVE" for i in report.issues)
    assert not any(i.code == "GLOSSINESS_MAP_INVERSION_NOTE" for i in report.issues)

    native_doc = r3d.File3dm.Read(str(export_dir / "Room.3dm"))
    vray_doc = r3d.File3dm.Read(str(export_dir / "Room_VRAY.3dm"))
    assert native_doc is not None and vray_doc is not None

    native_tex = native_doc.Materials[0].GetTexture(r3d.TextureType.PBR_Roughness)
    vray_tex = vray_doc.Materials[0].GetTexture(r3d.TextureType.PBR_Roughness)
    assert native_tex is not None and normalize_portable_relpath(native_tex.FileName) == "Textures/oak_gloss_roughness.png"
    assert vray_tex is not None and normalize_portable_relpath(vray_tex.FileName) == "Textures/oak_gloss.png"

    vrmat_text = (export_dir / "Room.vrmat").read_text(encoding="utf-8")
    assert "Textures/oak_gloss.png" in vrmat_text
    assert "oak_gloss_roughness.png" not in vrmat_text


def test_udim_tiles_and_special_formats_reported(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_udim"
    _make_solid_png(src_dir / "brick_1001.png", value=(180, 90, 60))
    _make_solid_png(src_dir / "brick_1002.png", value=(160, 80, 50))
    exr_dummy = src_dir / "env.exr"
    exr_dummy.write_bytes(b"EXR_SYNTHETIC_HEADER")
    tx_dummy = src_dir / "wall.tx"
    tx_dummy.write_bytes(b"TX_SYNTHETIC_HEADER")

    assert detect_udim_pattern(str(src_dir / "brick_<UDIM>.png")) == ("token", "brick_<UDIM>.png")
    assert detect_udim_pattern(str(src_dir / "brick_1001.png")) == ("tile", "brick_1001.png")

    scene = SceneData(name="UdimTest", source_units="Millimeters")
    scene.materials["m_udim"] = MaterialData(
        id="m_udim",
        name="BrickUDIM",
        textures=[
            TextureRef(slot="diffuse", source_path=str(src_dir / "brick_<UDIM>.png")),
            TextureRef(slot="reflection", source_path=str(exr_dummy)),
            TextureRef(slot="bump", source_path=str(tx_dummy)),
        ],
    )

    out_dir = tmp_path / "bundle"
    report = ExportReport(
        success=True,
        output_3dm_path=str(out_dir / "Test.3dm"),
        textures_dir=str(out_dir / "Textures"),
    )
    mgr = TextureManager(out_dir)
    mgr.collect_for_scene(scene, report)

    assert (out_dir / "Textures" / "brick_1001.png").is_file()
    assert (out_dir / "Textures" / "brick_1002.png").is_file()
    assert (out_dir / "Textures" / "env.exr").is_file()
    assert (out_dir / "Textures" / "wall.tx").is_file()
    assert scene.materials["m_udim"].textures[0].relative_path == "Textures/brick_<UDIM>.png"
    assert any(i.code == "UDIM_TEXTURE_DETECTED" for i in report.issues)
    special_notes = [i for i in report.issues if i.code == "SPECIAL_TEXTURE_FORMAT_NOTE"]
    assert len(special_notes) == 2


def test_cli_version_and_validate_dual(tmp_path: Path) -> None:
    proc_ver = subprocess.run(
        [sys.executable, "-m", "max2rhino", "version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ver.returncode == 0
    assert "Max2Rhino" in proc_ver.stdout

    scene = SceneData(name="CliDemo", source_units="Millimeters", target_units="Millimeters")
    scene.materials["g"] = MaterialData(id="g", name="Glass Clear")
    scene.objects.append(
        SceneObject(
            id="o1",
            name="Pane",
            material_id="g",
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (1000.0, 0.0, 0.0), (1000.0, 1000.0, 0.0), (0.0, 1000.0, 0.0)],
                faces=[(0, 1, 2, 3)],
            ),
        )
    )
    out_dir = tmp_path / "cli_out"
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(out_dir / "Demo.3dm"),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            write_report_files=False,
        ),
    )
    assert report.success is True

    proc_val = subprocess.run(
        [
            sys.executable,
            "-m",
            "max2rhino",
            "validate-dual",
            str(out_dir / "Demo.3dm"),
            str(out_dir / "Demo_VRAY.3dm"),
            "--vrmat",
            str(out_dir / "Demo.vrmat"),
            "--units",
            "Millimeters",
            "--relocate",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_val.returncode == 0, proc_val.stdout + proc_val.stderr
    assert '"valid": true' in proc_val.stdout
    assert '"relocated_test": true' in proc_val.stdout


def test_pipeline_progress_callback_is_monotonic_and_reaches_100(tmp_path: Path) -> None:
    scene = SceneData(name="ProgDemo", source_units="Millimeters", target_units="Millimeters")
    scene.objects.append(
        SceneObject(
            id="p1",
            name="Quad",
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                faces=[(0, 1, 2, 3)],
            ),
        )
    )
    events: list[tuple[int, str]] = []
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(tmp_path / "Prog.3dm"),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            write_report_files=True,
        ),
        progress_callback=lambda pct, msg: events.append((pct, msg)),
    )
    assert report.success is True
    assert len(events) >= 5
    pcts = [p for p, _ in events]
    assert pcts == sorted(pcts), f"Progress must be monotonic: {events}"
    assert pcts[-1] == 100
    assert all(bool(msg.strip()) for _, msg in events)


def test_mirrored_mesh_flips_winding_and_keeps_outward_normals(tmp_path: Path) -> None:
    import pytest

    mirror_x = (
        (-1.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    scene = SceneData(name="MirrorTest", source_units="Millimeters", target_units="Millimeters")
    scene.objects.append(
        SceneObject(
            id="mir1",
            name="MirroredQuad",
            transform=mirror_x,
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                faces=[(0, 1, 2, 3)],
            ),
        )
    )
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(tmp_path / "Mirror.3dm"),
            export_dual_scenes=False,
            export_vrmat_sidecar=False,
            write_report_files=False,
        ),
    )
    assert report.success is True
    assert report.stats.get("mirrored_meshes_corrected") == 1
    assert any(i.code == "MIRRORED_TRANSFORM_CORRECTED" for i in report.issues)

    doc = r3d.File3dm.Read(str(tmp_path / "Mirror.3dm"))
    assert doc is not None
    obj = next(o for o in doc.Objects if o.Geometry.ObjectType == r3d.ObjectType.Mesh)
    mesh = obj.Geometry
    # Normal must point +Z after Flip(True, True, True) corrected the negative determinant
    assert mesh.Normals[0].Z == pytest.approx(1.0, abs=1e-4)
    assert obj.Attributes.GetUserString("Max2Rhino.MirroredFlipped") == "true"


def test_normal_flip_green_targets_only_native_scene(tmp_path: Path) -> None:
    from max2rhino.textures.normal_utils import flip_normal_green_channel

    src_dir = tmp_path / "src_nrm"
    src_dir.mkdir(parents=True, exist_ok=True)
    nrm_path = src_dir / "brick_nrm.png"
    Image.new("RGB", (8, 8), color=(128, 200, 255)).save(nrm_path, format="PNG")

    # Direct helper check
    flipped = flip_normal_green_channel(nrm_path, tmp_path / "direct_nrm")
    assert flipped is not None and flipped.is_file()
    with Image.open(flipped) as fimg:
        assert fimg.getpixel((0, 0)) == (128, 55, 255)
    with Image.open(nrm_path) as oimg:
        assert oimg.getpixel((0, 0)) == (128, 200, 255)

    scene = SceneData(name="NormalFlip", source_units="Millimeters", target_units="Millimeters")
    scene.materials["mat_nrm"] = MaterialData(
        id="mat_nrm",
        name="BrickDX",
        textures=[
            TextureRef(
                slot="normal",
                source_path=str(nrm_path),
                is_normal_map=True,
                extra={"flip_green": True},
            )
        ],
    )
    scene.objects.append(
        SceneObject(
            id="q1",
            name="Wall",
            material_id="mat_nrm",
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                faces=[(0, 1, 2, 3)],
                uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            ),
        )
    )
    out_dir = tmp_path / "nrm_export"
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(out_dir / "Wall.3dm"),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            write_report_files=False,
        ),
    )
    assert report.success is True
    assert any(i.code == "NORMAL_MAP_GREEN_FLIPPED_FOR_NATIVE" for i in report.issues)

    native_doc = r3d.File3dm.Read(str(out_dir / "Wall.3dm"))
    vray_doc = r3d.File3dm.Read(str(out_dir / "Wall_VRAY.3dm"))
    assert native_doc is not None and vray_doc is not None
    ntex = native_doc.Materials[0].GetTexture(r3d.TextureType.Bump)
    vtex = vray_doc.Materials[0].GetTexture(r3d.TextureType.Bump)
    assert ntex is not None and normalize_portable_relpath(ntex.FileName) == "Textures/brick_nrm_opengl.png"
    assert vtex is not None and normalize_portable_relpath(vtex.FileName) == "Textures/brick_nrm.png"


def test_cooperative_cancel_and_portable_zip_bundle(tmp_path: Path) -> None:
    import zipfile
    import pytest
    from max2rhino.core.schema import ExportCancelledError

    src_tex = _make_solid_png(tmp_path / "src" / "albedo.png", value=(120, 160, 200))
    scene = SceneData(name="ZipCancel", source_units="Millimeters", target_units="Millimeters")
    scene.materials["m"] = MaterialData(
        id="m",
        name="Paint",
        textures=[TextureRef(slot="diffuse", source_path=str(src_tex))],
    )
    scene.objects.append(
        SceneObject(
            id="o1",
            name="Panel",
            material_id="m",
            mesh=MeshData(
                vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
                faces=[(0, 1, 2, 3)],
                uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            ),
        )
    )

    # Cancel check must abort cleanly
    with pytest.raises(ExportCancelledError):
        ExportPipeline().export_from_scene_data(
            scene,
            ExportOptions(output_3dm_path=str(tmp_path / "cancelled" / "C.3dm")),
            cancel_check=lambda: True,
        )

    # Portable ZIP must contain only relative exported entries
    zip_out = tmp_path / "zip_out"
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(
            output_3dm_path=str(zip_out / "Pkg.3dm"),
            export_dual_scenes=True,
            export_vrmat_sidecar=True,
            export_zip_bundle=True,
            write_report_files=True,
        ),
    )
    assert report.success is True
    assert report.zip_bundle_path is not None
    zip_file = Path(report.zip_bundle_path)
    assert zip_file.is_file()
    with zipfile.ZipFile(zip_file, "r") as zf:
        names = set(zf.namelist())
    assert "Pkg.3dm" in names
    assert "Pkg_VRAY.3dm" in names
    assert "Pkg.vrmat" in names
    assert "Pkg.report.json" in names
    assert "Pkg.report.md" in names
    assert "Textures/albedo.png" in names
    assert not any(n.startswith("/") or ".." in n or ":" in n for n in names)
