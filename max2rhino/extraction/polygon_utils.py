"""Pure-Python polygon, UV-seam, and smoothing-group utilities (unit-testable outside 3ds Max)."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

Vec2 = Tuple[float, float]
Vec3 = Tuple[float, float, float]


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


def _sub3(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross3(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalize3(v: Vec3) -> Vec3:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _compute_face_normal(vertices: Sequence[Vec3], face: Sequence[int]) -> Vec3:
    """Newell's method face normal (robust for quads and non-triangular n-gons)."""
    nx = ny = nz = 0.0
    n = len(face)
    for i in range(n):
        c = vertices[face[i]]
        nxt = vertices[face[(i + 1) % n]]
        nx += (c[1] - nxt[1]) * (c[2] + nxt[2])
        ny += (c[2] - nxt[2]) * (c[0] + nxt[0])
        nz += (c[0] - nxt[0]) * (c[1] + nxt[1])
    return _normalize3((nx, ny, nz))


def expand_uv_seams(
    vertices: Sequence[Vec3],
    faces: Sequence[Tuple[int, ...]],
    face_uv_indices: Optional[Sequence[Tuple[int, ...]]],
    uv_coords: Optional[Sequence[Vec2]],
    normals: Optional[Sequence[Vec3]] = None,
) -> Tuple[List[Vec3], List[Tuple[int, ...]], List[Vec2], List[Vec3]]:
    """Duplicate vertices strictly along UV seams so every face corner keeps its exact UV.

    Preserves polygon arity (triangles, quads, n-gons) and face order identically.
    When `face_uv_indices` or `uv_coords` is empty, inputs are returned unchanged.
    """
    has_normals = bool(normals) and len(normals) == len(vertices)
    if not face_uv_indices or not uv_coords or len(face_uv_indices) != len(faces):
        return (
            list(vertices),
            [tuple(f) for f in faces],
            [],
            list(normals) if has_normals and normals is not None else [],
        )

    out_verts: List[Vec3] = []
    out_uvs: List[Vec2] = []
    out_norms: List[Vec3] = []
    out_faces: List[Tuple[int, ...]] = []
    key_to_new_idx: Dict[Tuple[int, int], int] = {}

    for face, uv_face in zip(faces, face_uv_indices):
        if len(uv_face) != len(face):
            new_face = []
            for v_idx in face:
                key = (v_idx, -1)
                if key not in key_to_new_idx:
                    key_to_new_idx[key] = len(out_verts)
                    out_verts.append(vertices[v_idx])
                    out_uvs.append((0.0, 0.0))
                    if has_normals and normals is not None:
                        out_norms.append(normals[v_idx])
                new_face.append(key_to_new_idx[key])
            out_faces.append(tuple(new_face))
            continue

        new_face = []
        for v_idx, t_idx in zip(face, uv_face):
            key = (v_idx, t_idx)
            if key not in key_to_new_idx:
                key_to_new_idx[key] = len(out_verts)
                out_verts.append(vertices[v_idx])
                if 0 <= t_idx < len(uv_coords):
                    out_uvs.append(uv_coords[t_idx])
                else:
                    out_uvs.append((0.0, 0.0))
                if has_normals and normals is not None:
                    out_norms.append(normals[v_idx])
            new_face.append(key_to_new_idx[key])
        out_faces.append(tuple(new_face))

    return out_verts, out_faces, out_uvs, out_norms


def compute_normals_from_smoothing_groups(
    vertices: Sequence[Vec3],
    faces: Sequence[Tuple[int, ...]],
    smoothing_groups: Sequence[int],
    face_uv_indices: Optional[Sequence[Tuple[int, ...]]] = None,
) -> Tuple[List[Vec3], List[Tuple[int, ...]], List[Vec3], Optional[List[Tuple[int, ...]]]]:
    """Compute crisp/smooth vertex normals from 3ds Max smoothing-group bitmasks.

    Rules matching 3ds Max:
    - A face with smoothing group `0` is flat-shaded (hard edges on all corners).
    - Two corners sharing vertex `v` are smoothed together only if `(sg_a & sg_b) != 0`.
    - Vertices across incompatible smoothing groups are split so Rhino preserves hard edges.

    Returns `(new_vertices, new_faces, new_normals, new_face_uv_indices)`.
    """
    if not faces or len(smoothing_groups) != len(faces):
        return (
            list(vertices),
            [tuple(f) for f in faces],
            [],
            [tuple(u) for u in face_uv_indices] if face_uv_indices is not None else None,
        )

    face_normals = [_compute_face_normal(vertices, f) for f in faces]
    has_uv_faces = bool(face_uv_indices) and len(face_uv_indices) == len(faces)

    # Group face indices by original vertex index
    vert_to_faces: Dict[int, List[int]] = {}
    for fi, face in enumerate(faces):
        for v_idx in face:
            vert_to_faces.setdefault(v_idx, []).append(fi)

    # For each (face_idx, corner_pos), compute the blended normal over compatible smoothing-group faces
    # and deduplicate output vertices by (orig_v_idx, quantized_normal).
    out_verts: List[Vec3] = []
    out_norms: List[Vec3] = []
    out_faces: List[Tuple[int, ...]] = []
    out_uv_faces: Optional[List[Tuple[int, ...]]] = [] if has_uv_faces else None
    key_to_idx: Dict[Tuple[int, int, int, int], int] = {}

    for fi, face in enumerate(faces):
        sg_i = int(smoothing_groups[fi])
        new_face: List[int] = []
        for v_idx in face:
            if sg_i == 0:
                nrm = face_normals[fi]
            else:
                sx = sy = sz = 0.0
                for fj in vert_to_faces[v_idx]:
                    sg_j = int(smoothing_groups[fj])
                    if (sg_i & sg_j) != 0:
                        fn = face_normals[fj]
                        sx += fn[0]
                        sy += fn[1]
                        sz += fn[2]
                nrm = _normalize3((sx, sy, sz))

            # Quantize to 1e-4 to merge identical normals cleanly without leaking float noise
            qkey = (v_idx, round(nrm[0] * 10000), round(nrm[1] * 10000), round(nrm[2] * 10000))
            if qkey not in key_to_idx:
                key_to_idx[qkey] = len(out_verts)
                out_verts.append(vertices[v_idx])
                out_norms.append(nrm)
            new_face.append(key_to_idx[qkey])

        out_faces.append(tuple(new_face))
        if out_uv_faces is not None and face_uv_indices is not None:
            out_uv_faces.append(tuple(face_uv_indices[fi]))

    return out_verts, out_faces, out_norms, out_uv_faces
