"""Regression tests for 3ds Max 2027 pymxs API signatures (without requiring 3ds Max)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Tuple

from max2rhino.extraction.max_extractor import get_node_instances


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
    def __init__(self, instance_mgr: _StrictInstanceMgr) -> None:
        self.InstanceMgr = instance_mgr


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
