"""Regression tests for 3ds Max 2027 pymxs API signatures (without requiring 3ds Max)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, List, Tuple

import pytest

from max2rhino.core.schema import ExportOptions, MeshData
from max2rhino.extraction.max_extractor import MaxSceneExtractor, get_node_instances


@dataclass(frozen=True)
class _FakeByRef:
    value: Any


def _fake_byref(value: Any = None) -> _FakeByRef:
    return _FakeByRef(value=value)


class _StrictInstanceMgr:
    """Enforces 3ds Max 2027's exact 2-arg signature: GetInstances(node, pymxs.byref(None))."""

    def __init__(self, groups: List[List[str]]) -> None:
        self._groups = groups
        self.calls: List[Tuple[Any, Any]] = []

    def GetInstances(self, node: Any, out_ref: Any) -> Tuple[int, List[Any]]:
        self.calls.append((node, out_ref))
        if not isinstance(out_ref, _FakeByRef):
            raise TypeError(
                f"InstanceMgr.GetInstances requires 2nd argument wrapped with pymxs.byref(); got {type(out_ref)}"
            )
        for group in self._groups:
            if node in group:
                return len(group), list(group)
        return 1, [node]


class _FakeRuntime:
    def __init__(self, instance_mgr: _StrictInstanceMgr, handles: dict[Any, int] | None = None) -> None:
        self.InstanceMgr = instance_mgr
        self._handles = handles or {}

    def getHandleByAnim(self, obj: Any) -> int:
        return self._handles[obj]

    def isGroupHead(self, _node: Any) -> bool:
        return False


@dataclass(frozen=True)
class _FakeVec3:
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class _FakeMatrix3:
    row1: _FakeVec3
    row2: _FakeVec3
    row3: _FakeVec3
    row4: _FakeVec3


@dataclass(frozen=True)
class _FakeLayer:
    name: str


class _FakeBaseObject:
    def __init__(self, label: str) -> None:
        self.label = label


class _FakeNode:
    def __init__(
        self,
        name: str,
        base_obj: _FakeBaseObject,
        tx: float = 0.0,
        ty: float = 0.0,
        tz: float = 0.0,
        layer_name: str = "0",
        transform: _FakeMatrix3 | None = None,
    ) -> None:
        self.name = name
        self.baseObject = base_obj
        self.layer = _FakeLayer(layer_name)
        self.parent = None
        self.material = None
        self.isHidden = False
        self.castShadows = True
        self.receiveShadows = True
        self.transform = transform or _FakeMatrix3(
            row1=_FakeVec3(1.0, 0.0, 0.0),
            row2=_FakeVec3(0.0, 1.0, 0.0),
            row3=_FakeVec3(0.0, 0.0, 1.0),
            row4=_FakeVec3(tx, ty, tz),
        )


def _assert_matrix4x4_approx(actual: Tuple[Tuple[float, ...], ...], expected: Tuple[Tuple[float, ...], ...]) -> None:
    assert len(actual) == 4
    for r in range(4):
        assert len(actual[r]) == 4
        for c in range(4):
            assert actual[r][c] == pytest.approx(expected[r][c], abs=1e-9)


def _sample_mesh() -> MeshData:
    return MeshData(
        vertices=[(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
        faces=[(0, 1, 2, 3)],
        normals=[(0.0, 0.0, 1.0)] * 4,
        uvs=[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
        material_ids=[1],
        uv_channel_count=1,
    )


def _build_mock_extractor(rt: _FakeRuntime) -> Tuple[MaxSceneExtractor, List[str]]:
    extractor = object.__new__(MaxSceneExtractor)
    extractor.rt = rt
    extractor._byref = _fake_byref
    extractor._materials = {}
    extractor._mat_handle_to_id = {}
    extractor._layers = {}
    extractor._groups = {}
    extractor._instance_defs = {}
    extractor._baseobj_to_idef = {}
    extractor._issues = []

    mesh_calls: List[str] = []

    def _fake_extract_mesh_local(node: Any, preserve_polygons: bool = True) -> MeshData:
        mesh_calls.append(node.name)
        return _sample_mesh()

    extractor._extract_mesh_local = _fake_extract_mesh_local  # type: ignore[method-assign]
    return extractor, mesh_calls


def test_get_node_instances_passes_two_args_with_byref() -> None:
    mgr = _StrictInstanceMgr(groups=[["Panel_A", "Panel_B"]])
    rt = _FakeRuntime(mgr)

    inst = get_node_instances(rt, "Panel_A", _fake_byref)
    assert inst == ["Panel_A", "Panel_B"]
    assert len(mgr.calls) == 1
    assert mgr.calls[0][0] == "Panel_A"
    assert mgr.calls[0][1] == _FakeByRef(None)

    single = get_node_instances(rt, "UniqueBox", _fake_byref)
    assert single == ["UniqueBox"]


def test_extract_two_instanced_nodes_share_single_idef() -> None:
    shared_base = _FakeBaseObject("PanelBase")
    # 3ds Max Matrix3 uses row vectors: row1/row2/row3 are transformed basis axes, row4 is translation.
    # node_a: +30 deg about Z, translation (100, 200, 300)
    ca, sa = math.cos(math.radians(30.0)), math.sin(math.radians(30.0))
    tm_a = _FakeMatrix3(
        row1=_FakeVec3(ca, sa, 0.0),
        row2=_FakeVec3(-sa, ca, 0.0),
        row3=_FakeVec3(0.0, 0.0, 1.0),
        row4=_FakeVec3(100.0, 200.0, 300.0),
    )
    # node_b: +90 deg about X, translation (1000, 250, -75)
    tm_b = _FakeMatrix3(
        row1=_FakeVec3(1.0, 0.0, 0.0),
        row2=_FakeVec3(0.0, 0.0, 1.0),
        row3=_FakeVec3(0.0, -1.0, 0.0),
        row4=_FakeVec3(1000.0, 250.0, -75.0),
    )
    node_a = _FakeNode("Panel_A", shared_base, transform=tm_a)
    node_b = _FakeNode("Panel_B", shared_base, transform=tm_b)
    mgr = _StrictInstanceMgr(groups=[[node_a, node_b]])
    rt = _FakeRuntime(mgr, handles={node_a: 101, node_b: 102, shared_base: 9001})
    extractor, mesh_calls = _build_mock_extractor(rt)
    opts = ExportOptions(output_3dm_path="synthetic.3dm", preserve_instances=True)

    obj_a = extractor._extract_geometry_node(node_a, "Editable_Poly", opts)
    obj_b = extractor._extract_geometry_node(node_b, "Editable_Poly", opts)

    assert obj_a is not None and obj_b is not None
    assert len(extractor._instance_defs) == 1
    assert "idef_9001" in extractor._instance_defs
    assert obj_a.instance_def_id == "idef_9001"
    assert obj_b.instance_def_id == "idef_9001"
    assert obj_a.mesh is None and obj_b.mesh is None

    expected_a = (
        (ca, -sa, 0.0, 100.0),
        (sa, ca, 0.0, 200.0),
        (0.0, 0.0, 1.0, 300.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    expected_b = (
        (1.0, 0.0, 0.0, 1000.0),
        (0.0, 0.0, -1.0, 250.0),
        (0.0, 1.0, 0.0, -75.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    _assert_matrix4x4_approx(obj_a.transform, expected_a)
    _assert_matrix4x4_approx(obj_b.transform, expected_b)
    assert mesh_calls == ["Panel_A"]
    assert len(mgr.calls) == 2
    assert mgr.calls[0] == (node_a, _FakeByRef(None))
    assert mgr.calls[1] == (node_b, _FakeByRef(None))


def test_extract_unique_node_does_not_create_idef() -> None:
    unique_base = _FakeBaseObject("UniqueBoxBase")
    node = _FakeNode("UniqueBox", unique_base, tx=50.0)
    mgr = _StrictInstanceMgr(groups=[])
    rt = _FakeRuntime(mgr, handles={node: 201, unique_base: 9002})
    extractor, mesh_calls = _build_mock_extractor(rt)
    opts = ExportOptions(output_3dm_path="synthetic.3dm", preserve_instances=True)

    obj = extractor._extract_geometry_node(node, "Editable_Poly", opts)

    assert obj is not None
    assert len(extractor._instance_defs) == 0
    assert obj.instance_def_id is None
    assert obj.mesh is not None
    assert mesh_calls == ["UniqueBox"]
    assert mgr.calls == [(node, _FakeByRef(None))]


def test_extract_preserve_instances_false_exports_independent_meshes() -> None:
    shared_base = _FakeBaseObject("PanelBase")
    node_a = _FakeNode("Panel_A", shared_base, tx=0.0)
    node_b = _FakeNode("Panel_B", shared_base, tx=500.0)
    mgr = _StrictInstanceMgr(groups=[[node_a, node_b]])
    rt = _FakeRuntime(mgr, handles={node_a: 301, node_b: 302, shared_base: 9003})
    extractor, mesh_calls = _build_mock_extractor(rt)
    opts = ExportOptions(output_3dm_path="synthetic.3dm", preserve_instances=False)

    obj_a = extractor._extract_geometry_node(node_a, "Editable_Poly", opts)
    obj_b = extractor._extract_geometry_node(node_b, "Editable_Poly", opts)

    assert obj_a is not None and obj_b is not None
    assert len(extractor._instance_defs) == 0
    assert obj_a.instance_def_id is None and obj_b.instance_def_id is None
    assert obj_a.mesh is not None and obj_b.mesh is not None
    assert mesh_calls == ["Panel_A", "Panel_B"]
    assert mgr.calls == []


def test_get_node_instances_handles_edge_returns() -> None:
    class _EdgeRuntime:
        def __init__(self, value: Any) -> None:
            self.InstanceMgr = type("_Mgr", (), {"GetInstances": lambda _s, _n, _ref: value})()

    assert get_node_instances(_EdgeRuntime(None), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime((0, None)), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime((0, [])), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime((2, 42)), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime(7), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime("not_nodes"), "N", _fake_byref) == []
    assert get_node_instances(_EdgeRuntime((2, ["A", "B"])), "A", _fake_byref) == ["A", "B"]


def test_extract_instanced_nodes_with_distinct_modifiers_split_block_def() -> None:
    @dataclass(frozen=True)
    class _FakeMod:
        name: str
        enabled: bool = True

    shared_base = _FakeBaseObject("PanelBase")
    mod_bend = _FakeMod("Bend", enabled=True)
    node_a = _FakeNode("Panel_A", shared_base, tx=0.0)
    node_a.modifiers = []  # type: ignore[attr-defined]
    node_b = _FakeNode("Panel_B", shared_base, tx=800.0)
    node_b.modifiers = [mod_bend]  # type: ignore[attr-defined]

    mgr = _StrictInstanceMgr(groups=[[node_a, node_b]])
    rt = _FakeRuntime(mgr, handles={node_a: 401, node_b: 402, shared_base: 9004, mod_bend: 5001})
    rt.classOf = lambda obj: type(obj).__name__  # type: ignore[attr-defined]
    extractor, mesh_calls = _build_mock_extractor(rt)
    opts = ExportOptions(output_3dm_path="synthetic.3dm", preserve_instances=True)

    obj_a = extractor._extract_geometry_node(node_a, "Editable_Poly", opts)
    obj_b = extractor._extract_geometry_node(node_b, "Editable_Poly", opts)

    assert obj_a is not None and obj_b is not None
    assert len(extractor._instance_defs) == 2
    assert obj_a.instance_def_id == "idef_9004"
    assert obj_b.instance_def_id == "idef_9004_v2"
    assert mesh_calls == ["Panel_A", "Panel_B"]
    assert any(i.code == "instance_variant_split" for i in extractor._issues)


def test_extract_instanced_nodes_preserve_non_uniform_scale_and_mirror() -> None:
    shared_base = _FakeBaseObject("PanelBase")
    tm_scale = _FakeMatrix3(
        row1=_FakeVec3(2.0, 0.0, 0.0),
        row2=_FakeVec3(0.0, 0.5, 0.0),
        row3=_FakeVec3(0.0, 0.0, 1.5),
        row4=_FakeVec3(10.0, 20.0, 30.0),
    )
    tm_mirror = _FakeMatrix3(
        row1=_FakeVec3(-1.0, 0.0, 0.0),
        row2=_FakeVec3(0.0, 1.0, 0.0),
        row3=_FakeVec3(0.0, 0.0, 1.0),
        row4=_FakeVec3(-500.0, 125.0, 0.0),
    )
    node_a = _FakeNode("Panel_Scale", shared_base, transform=tm_scale)
    node_b = _FakeNode("Panel_Mirror", shared_base, transform=tm_mirror)
    mgr = _StrictInstanceMgr(groups=[[node_a, node_b]])
    rt = _FakeRuntime(mgr, handles={node_a: 501, node_b: 502, shared_base: 9005})
    extractor, mesh_calls = _build_mock_extractor(rt)
    opts = ExportOptions(output_3dm_path="synthetic.3dm", preserve_instances=True)

    obj_a = extractor._extract_geometry_node(node_a, "Editable_Poly", opts)
    obj_b = extractor._extract_geometry_node(node_b, "Editable_Poly", opts)

    assert obj_a is not None and obj_b is not None
    assert len(extractor._instance_defs) == 1
    assert obj_a.instance_def_id == obj_b.instance_def_id == "idef_9005"
    assert mesh_calls == ["Panel_Scale"]
    _assert_matrix4x4_approx(
        obj_a.transform,
        (
            (2.0, 0.0, 0.0, 10.0),
            (0.0, 0.5, 0.0, 20.0),
            (0.0, 0.0, 1.5, 30.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
    )
    _assert_matrix4x4_approx(
        obj_b.transform,
        (
            (-1.0, 0.0, 0.0, -500.0),
            (0.0, 1.0, 0.0, 125.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ),
    )
