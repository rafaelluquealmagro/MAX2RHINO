"""Pure-Python polygon reconstruction utilities (unit-testable outside 3ds Max)."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple


def reconstruct_quads_from_triangles(
    triangles: Sequence[Tuple[int, int, int]],
    hidden_edges: Sequence[Tuple[bool, bool, bool]],
    material_ids: Sequence[int],
) -> Tuple[List[Tuple[int, ...]], List[int]]:
    """Merge coplanar adjacent triangle pairs sharing an invisible diagonal edge into quads.

    Matches 3ds Max TriMesh edge visibility flags (`not getEdgeVis(mesh, fi, edge)`):
      edge 0 -> (v0, v1)
      edge 1 -> (v1, v2)
      edge 2 -> (v2, v0)
    Only merges pairs that have identical Material ID and opposite winding on the shared edge.
    """
    num_tris = len(triangles)
    if num_tris == 0 or len(hidden_edges) != num_tris or len(material_ids) != num_tris:
        return [tuple(t) for t in triangles], list(material_ids)

    # Map directed edge (a, b) -> (tri_idx, local_edge_idx, opposite_vert)
    edge_map: Dict[Tuple[int, int], Tuple[int, int, int]] = {}
    for ti, (v0, v1, v2) in enumerate(triangles):
        edges = ((v0, v1, v2), (v1, v2, v0), (v2, v0, v1))
        for ei, (a, b, opp) in enumerate(edges):
            if hidden_edges[ti][ei]:
                edge_map[(a, b)] = (ti, ei, opp)

    used = [False] * num_tris
    out_faces: List[Tuple[int, ...]] = []
    out_mat_ids: List[int] = []

    for ti, (v0, v1, v2) in enumerate(triangles):
        if used[ti]:
            continue
        edges = ((v0, v1, v2), (v1, v2, v0), (v2, v0, v1))
        merged = False
        for ei, (a, b, opp_this) in enumerate(edges):
            if not hidden_edges[ti][ei]:
                continue
            partner = edge_map.get((b, a))
            if partner is None:
                continue
            tj, _ej, opp_other = partner
            if tj == ti or used[tj]:
                continue
            if material_ids[tj] != material_ids[ti]:
                continue
            # Ensure 4 distinct vertices
            if opp_other in (a, b, opp_this):
                continue
            # Consistent winding: tri i = (opp_this, a, b), tri j = (b, a, opp_other)
            # Quad perimeter = (opp_this, a, opp_other, b)
            out_faces.append((opp_this, a, opp_other, b))
            out_mat_ids.append(material_ids[ti])
            used[ti] = True
            used[tj] = True
            merged = True
            break
        if not merged:
            out_faces.append((v0, v1, v2))
            out_mat_ids.append(material_ids[ti])
            used[ti] = True

    return out_faces, out_mat_ids
