"""Synthetic round-trip verification for 2 instances sharing 1 Rhino InstanceDefinition."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import rhino3dm as r3d

from max2rhino.core.schema import (
    ExportOptions,
    InstanceDef,
    LayerData,
    MaterialData,
    Matrix4x4,
    MeshData,
    SceneData,
    SceneObject,
)
from max2rhino.pipeline import ExportPipeline
from max2rhino.validation.validator import validate_3dm_bundle


def _make_panel_mesh() -> MeshData:
    """Create a synthetic 400 x 20 x 800 mm quad box mesh (6 quads, 8 vertices)."""
    verts = [
        (0.0, 0.0, 0.0),
        (400.0, 0.0, 0.0),
        (400.0, 20.0, 0.0),
        (0.0, 20.0, 0.0),
        (0.0, 0.0, 800.0),
        (400.0, 0.0, 800.0),
        (400.0, 20.0, 800.0),
        (0.0, 20.0, 800.0),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (2, 3, 7, 6),
        (1, 2, 6, 5),
        (3, 0, 4, 7),
    ]
    return MeshData(vertices=verts, faces=faces, material_ids=[1] * len(faces))


def _translation_rotation_z(deg: float, tx: float, ty: float, tz: float) -> Matrix4x4:
    rad = math.radians(deg)
    c = math.cos(rad)
    s = math.sin(rad)
    return (
        (c, -s, 0.0, tx),
        (s, c, 0.0, ty),
        (0.0, 0.0, 1.0, tz),
        (0.0, 0.0, 0.0, 1.0),
    )


def _build_two_instance_scene() -> SceneData:
    idef_id = "idef_panel_01"
    mat_id = "mat_panel"
    layer_id = "layer_panels"
    return SceneData(
        name="SyntheticTwoInstances",
        source_file="",
        source_units="Millimeters",
        target_units="Millimeters",
        layers=[LayerData(id=layer_id, name="Panels")],
        materials={
            mat_id: MaterialData(
                id=mat_id,
                name="SyntheticPanelMat",
                source_class="VRayMtl",
                diffuse_color=(0.75, 0.65, 0.55),
                reflection_glossiness=0.7,
            )
        },
        instance_defs={
            idef_id: InstanceDef(
                id=idef_id,
                name="Panel_Def",
                mesh=_make_panel_mesh(),
                material_id=mat_id,
                base_point=(0.0, 0.0, 0.0),
                description="Synthetic shared block definition for VERIFY-INST-001",
            )
        },
        objects=[
            SceneObject(
                id="obj_panel_a",
                name="Panel_A",
                layer_id=layer_id,
                transform=_translation_rotation_z(0.0, 0.0, 0.0, 0.0),
                material_id=mat_id,
                instance_def_id=idef_id,
            ),
            SceneObject(
                id="obj_panel_b",
                name="Panel_B",
                layer_id=layer_id,
                transform=_translation_rotation_z(90.0, 1500.0, 250.0, 100.0),
                material_id=mat_id,
                instance_def_id=idef_id,
            ),
        ],
    )


def test_two_instances_share_one_definition_roundtrip(tmp_path: Path) -> None:
    scene = _build_two_instance_scene()
    out_3dm = tmp_path / "two_instances.3dm"
    options = ExportOptions(
        output_3dm_path=str(out_3dm),
        target_units="Millimeters",
        preserve_instances=True,
        preserve_polygons=True,
        export_dual_scenes=False,
        export_vrmat_sidecar=False,
        write_report_files=False,
    )

    report = ExportPipeline().export_from_scene_data(scene, options)
    assert report.success is True
    assert out_3dm.is_file()

    doc = r3d.File3dm.Read(str(out_3dm))
    assert doc is not None
    assert len(doc.InstanceDefinitions) == 1
    definition = doc.InstanceDefinitions[0]
    member_ids = definition.GetObjectIds()
    assert len(member_ids) == 1
    member = doc.Objects.FindId(member_ids[0])
    assert member is not None
    assert member.Attributes.IsInstanceDefinitionObject

    mesh = member.Geometry
    assert isinstance(mesh, r3d.Mesh)
    assert len(mesh.Vertices) == 8
    assert mesh.Faces.QuadCount == 6
    assert mesh.Faces.TriangleCount == 0
    bounds = mesh.GetBoundingBox(True)
    assert (bounds.Min.X, bounds.Min.Y, bounds.Min.Z) == pytest.approx((0.0, 0.0, 0.0))
    assert (bounds.Max.X, bounds.Max.Y, bounds.Max.Z) == pytest.approx((400.0, 20.0, 800.0))

    placed_objects = [o for o in doc.Objects if not o.Attributes.IsInstanceDefinitionObject]
    assert len(placed_objects) == 2

    by_name = {o.Attributes.Name: o for o in placed_objects}
    assert set(by_name.keys()) == {"Panel_A", "Panel_B"}

    for obj in placed_objects:
        assert obj.Geometry.ObjectType == r3d.ObjectType.InstanceReference
        assert obj.Geometry.ParentIdefId == definition.Id

    expected_transforms = {
        "Panel_A": (
            (1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
        "Panel_B": (
            (0.0, -1.0, 0.0, 1500.0),
            (1.0, 0.0, 0.0, 250.0),
            (0.0, 0.0, 1.0, 100.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
    }
    for name, expected in expected_transforms.items():
        transform = by_name[name].Geometry.Xform
        for row_index, expected_row in enumerate(expected):
            actual_row = tuple(getattr(transform, f"M{row_index}{column}") for column in range(4))
            assert actual_row == pytest.approx(expected_row, abs=1e-9), (name, row_index)

    validation = validate_3dm_bundle(out_3dm, expected_units="Millimeters")
    assert validation["valid"] is True
    assert validation["instance_definitions_count"] == 1
    assert validation["placed_objects_count"] == 2
    assert validation["instances_count"] == 2
