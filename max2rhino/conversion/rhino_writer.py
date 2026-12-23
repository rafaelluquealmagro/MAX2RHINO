"""Convert neutral SceneData IR into a real, editable Rhinoceros .3dm file via rhino3dm.

Empirically verified against rhino3dm 9.2.0:
- Uses `File3dm.Materials.AddMaterial(mat)` (returns int index).
- Uses `File3dm.AllGroups.AddGroup()` (returns int index), then sets `.Name`.
- Uses `Color4f` for PBR colors and ALWAYS calls `SynchronizeLegacyMaterial()`.
- Sets BOTH `Texture.FileName` and `FileReference.CreateFromFullAndRelativePaths(rel, rel)`
  so relative paths (`Textures/<name>`) serialize reliably without leaking source paths.
- Sets `SaveTextureBitmapsInFile = False` to keep the `.3dm` lightweight and portable.
- Splits Multi/Sub-Object meshes by Material ID into grouped sub-meshes (since native Rhino
  Mesh objects do not carry per-face material indices like Breps).
- Preserves true instancing via Rhino Block Definitions (`InstanceDefinitions` + `InstanceReferenceGeometry`).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import rhino3dm as r3d

from max2rhino.conversion.vrmat_writer import compute_vrmat_asset_urls
from max2rhino.core.material_mapper import map_material_to_pbr
from max2rhino.core.schema import (
    ExportCancelledError,
    ExportOptions,
    ExportReport,
    IssueSeverity,
    LightData,
    MaterialData,
    Matrix4x4,
    MeshData,
    SceneData,
    SceneObject,
    TextureRef,
)
from max2rhino.core.units import (
    default_tolerance_for_units,
    get_unit_scale_factor,
    normalize_unit_name,
    to_rhino_unit_system,
)

_PBR_SLOT_TO_RHINO_TEX_TYPE: Dict[str, r3d.TextureType] = {
    "bitmap": r3d.TextureType.Bitmap,
    "bump": r3d.TextureType.Bump,
    "roughness": r3d.TextureType.PBR_Roughness,
    "metallic": r3d.TextureType.PBR_Metallic,
    "transparency": r3d.TextureType.Transparency,
    "emission": r3d.TextureType.PBR_Emission,
    "clearcoat": r3d.TextureType.PBR_Clearcoat,
    "clearcoat_roughness": r3d.TextureType.PBR_ClearcoatRoughness,
    "clearcoat_bump": r3d.TextureType.PBR_ClearcoatBump,
    "displacement": r3d.TextureType.PBR_Displacement,
    "ao": r3d.TextureType.PBR_AmbientOcclusion,
    "anisotropic": r3d.TextureType.PBR_Anisotropic,
    "anisotropic_rotation": r3d.TextureType.PBR_Anisotropic_Rotation,
    "specular": r3d.TextureType.PBR_Specular,
    "opacity_ior": r3d.TextureType.PBR_OpacityIor,
    "subsurface": r3d.TextureType.PBR_Subsurface,
}


def _matrix_determinant_3x3(mat: Matrix4x4) -> float:
    """Return the determinant of the upper-left 3x3 linear part of a 4x4 affine matrix."""
    a, b, c = mat[0][0], mat[0][1], mat[0][2]
    d, e, f = mat[1][0], mat[1][1], mat[1][2]
    g, h, i = mat[2][0], mat[2][1], mat[2][2]
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _to_rhino_transform(mat: Matrix4x4, scale: float) -> r3d.Transform:
    xf = r3d.Transform.Identity
    xf.M00, xf.M01, xf.M02, xf.M03 = mat[0][0], mat[0][1], mat[0][2], mat[0][3] * scale
    xf.M10, xf.M11, xf.M12, xf.M13 = mat[1][0], mat[1][1], mat[1][2], mat[1][3] * scale
    xf.M20, xf.M21, xf.M22, xf.M23 = mat[2][0], mat[2][1], mat[2][2], mat[2][3] * scale
    xf.M30, xf.M31, xf.M32, xf.M33 = mat[3][0], mat[3][1], mat[3][2], mat[3][3]
    return xf


def _decompose_ngon_to_quads_and_tris(face: Tuple[int, ...]) -> List[Tuple[int, ...]]:
    """Decompose a polygon face into native Rhino quads (4-gons) and at most one triangle (3-gon).

    Examples:
        3-gon -> [(a, b, c)]
        4-gon -> [(a, b, c, d)]
        5-gon -> [(a, b, c, d), (a, d, e)]
        6-gon -> [(a, b, c, d), (a, d, e, f)]
    """
    n = len(face)
    if n <= 4:
        return [face]
    out: List[Tuple[int, ...]] = []
    idx = 1
    while idx + 2 < n:
        out.append((face[0], face[idx], face[idx + 1], face[idx + 2]))
        idx += 2
    if idx + 1 < n:
        out.append((face[0], face[idx], face[idx + 1]))
    return out


def _build_rhino_mesh(mesh_data: MeshData, scale: float, preserve_polygons: bool = True) -> Tuple[r3d.Mesh, int]:
    """Build a Rhino Mesh preserving original triangles and quads. Returns (mesh, decomposed_ngon_count)."""
    rmesh = r3d.Mesh()
    for vx, vy, vz in mesh_data.vertices:
        rmesh.Vertices.Add(vx * scale, vy * scale, vz * scale)

    decomposed_ngons = 0
    for face in mesh_data.faces:
        if len(face) == 3:
            rmesh.Faces.AddFace(face[0], face[1], face[2])
        elif len(face) == 4:
            if preserve_polygons:
                rmesh.Faces.AddFace(face[0], face[1], face[2], face[3])
            else:
                rmesh.Faces.AddFace(face[0], face[1], face[2])
                rmesh.Faces.AddFace(face[0], face[2], face[3])
        elif len(face) > 4:
            decomposed_ngons += 1
            for sub_face in _decompose_ngon_to_quads_and_tris(face):
                if len(sub_face) == 4:
                    rmesh.Faces.AddFace(sub_face[0], sub_face[1], sub_face[2], sub_face[3])
                elif len(sub_face) == 3:
                    rmesh.Faces.AddFace(sub_face[0], sub_face[1], sub_face[2])

    if mesh_data.normals and len(mesh_data.normals) == len(mesh_data.vertices):
        for nx, ny, nz in mesh_data.normals:
            rmesh.Normals.Add(nx, ny, nz)
        rmesh.Normals.UnitizeNormals()
    else:
        rmesh.Normals.ComputeNormals()

    if mesh_data.uvs and len(mesh_data.uvs) == len(mesh_data.vertices):
        for u, v in mesh_data.uvs:
            rmesh.TextureCoordinates.Add(u, v)

    rmesh.Compact()
    return rmesh, decomposed_ngons


def _split_mesh_by_material_id(
    mesh_data: MeshData,
) -> Dict[int, MeshData]:
    """Split a MeshData into one compact sub-mesh per distinct Material ID."""
    if not mesh_data.material_ids or len(mesh_data.material_ids) != len(mesh_data.faces):
        return {1: mesh_data}

    unique_ids = sorted(set(mesh_data.material_ids))
    if len(unique_ids) <= 1:
        return {unique_ids[0]: mesh_data}

    has_normals = len(mesh_data.normals) == len(mesh_data.vertices)
    has_uvs = len(mesh_data.uvs) == len(mesh_data.vertices)

    buckets: Dict[int, MeshData] = {}
    for mid in unique_ids:
        remap: Dict[int, int] = {}
        sub_verts: List[Tuple[float, float, float]] = []
        sub_norms: List[Tuple[float, float, float]] = []
        sub_uvs: List[Tuple[float, float]] = []
        sub_faces: List[Tuple[int, ...]] = []
        sub_mids: List[int] = []

        for face, f_mid in zip(mesh_data.faces, mesh_data.material_ids):
            if f_mid != mid:
                continue
            new_face = []
            for vi in face:
                if vi not in remap:
                    remap[vi] = len(sub_verts)
                    sub_verts.append(mesh_data.vertices[vi])
                    if has_normals:
                        sub_norms.append(mesh_data.normals[vi])
                    if has_uvs:
                        sub_uvs.append(mesh_data.uvs[vi])
                new_face.append(remap[vi])
            sub_faces.append(tuple(new_face))
            sub_mids.append(mid)

        buckets[mid] = MeshData(
            vertices=sub_verts,
            faces=sub_faces,
            normals=sub_norms,
            uvs=sub_uvs,
            material_ids=sub_mids,
            uv_channel_count=mesh_data.uv_channel_count,
        )
    return buckets


def _create_bbox_mesh(bmin: Tuple[float, float, float], bmax: Tuple[float, float, float], scale: float) -> r3d.Mesh:
    x0, y0, z0 = bmin[0] * scale, bmin[1] * scale, bmin[2] * scale
    x1, y1, z1 = bmax[0] * scale, bmax[1] * scale, bmax[2] * scale
    mesh = r3d.Mesh()
    pts = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    for p in pts:
        mesh.Vertices.Add(*p)
    quads = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (2, 3, 7, 6),
        (1, 2, 6, 5),
        (3, 0, 4, 7),
    ]
    for q in quads:
        mesh.Faces.AddFace(*q)
    mesh.Normals.ComputeNormals()
    return mesh


def _build_rhino_texture(tex: TextureRef, rhino_type: r3d.TextureType) -> r3d.Texture:
    rt = r3d.Texture()
    rt.TextureType = rhino_type
    rel = tex.relative_path.replace("\\", "/")
    rt.FileName = rel
    # Empirical rhino3dm 9.2.0 requirement: both fullPath and relativePath must be non-empty.
    # Passing `rel` for both keeps the .3dm 100% portable with zero leaked absolute source paths.
    rt.FileReference = r3d.FileReference.CreateFromFullAndRelativePaths(rel, rel)
    rt.Repeat = r3d.Vector2d(float(tex.repeat_uv[0]), float(tex.repeat_uv[1]))
    rt.Offset = r3d.Vector2d(float(tex.offset_uv[0]), float(tex.offset_uv[1]))
    rt.Rotation = float(tex.rotation_rad)
    rt.TreatAsLinear = bool(tex.treat_as_linear)
    rt.Enabled = True
    return rt


class Rhino3dmWriter:
    """Writes a portable, editable `.3dm` archive using McNeel's `rhino3dm`."""

    def write(
        self,
        scene: SceneData,
        options: ExportOptions,
        report: ExportReport,
        *,
        material_mode: str = "native",
        output_path_override: Optional[str | Path] = None,
        paired_scene_name: Optional[str] = None,
        vrmat_filename: Optional[str] = None,
        record_issues: bool = True,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        start_pct: int = 68,
        end_pct: int = 80,
    ) -> Path:
        target_units = normalize_unit_name(options.target_units or scene.target_units or scene.source_units)
        source_units = normalize_unit_name(scene.source_units)
        scale = get_unit_scale_factor(source_units, target_units)

        f = r3d.File3dm()
        f.ApplicationName = "Max2Rhino"
        f.ApplicationDetails = "Max2Rhino v0.1.0 (3ds Max 2027 / V-Ray 7 -> Rhino 8)"
        f.ApplicationUrl = "https://github.com/rafaelluquealmagro/MAX2RHINO"

        # Settings: real scale, units, external textures (no embedded binary duplication)
        f.Settings.ModelUnitSystem = to_rhino_unit_system(target_units)
        f.Settings.ModelAbsoluteTolerance = default_tolerance_for_units(target_units)
        f.Settings.SaveTextureBitmapsInFile = False

        # Document-level metadata
        f.Strings.SetString("Max2Rhino.Version", "0.1.0")
        f.Strings.SetString("Max2Rhino.SceneVariant", material_mode)
        f.Strings.SetString("Max2Rhino.SourceApp", scene.source_app)
        f.Strings.SetString("Max2Rhino.SourceRenderer", scene.source_renderer)
        f.Strings.SetString("Max2Rhino.SourceUnits", source_units)
        f.Strings.SetString("Max2Rhino.TargetUnits", target_units)
        f.Strings.SetString("Max2Rhino.UnitScaleFactor", str(scale))
        f.Strings.SetString("Max2Rhino.TexturesFolder", options.textures_folder_name)
        f.Strings.SetString("Max2Rhino.SelectionOnly", str(options.selection_only).lower())
        f.Strings.SetString("Max2Rhino.PreservePolygons", str(options.preserve_polygons).lower())
        if paired_scene_name:
            pair_key = "Max2Rhino.PairedVRayScene" if material_mode == "native" else "Max2Rhino.PairedNativeScene"
            f.Strings.SetString(pair_key, paired_scene_name)
        if vrmat_filename and material_mode == "vray":
            f.Strings.SetString("Max2Rhino.VRayMaterialLibrary", vrmat_filename)

        # 1. Layers (preserve parent/child nesting)
        layer_id_to_index = self._write_layers(f, scene)

        # 2. Groups
        group_id_to_index = self._write_groups(f, scene)

        # 3. Materials (skip pure Multi/Sub-Object containers as standalone slots; export their leaves)
        mat_id_to_index = self._write_materials(
            f,
            scene,
            report,
            material_mode=material_mode,
            vrmat_filename=vrmat_filename,
            record_issues=record_issues,
        )

        # 4. Instance definitions (Rhino Block Definitions)
        idef_id_to_index, idef_quads, idef_tris, idef_ngons = self._write_instance_defs(
            f, scene, scale, mat_id_to_index, options, report, record_issues=record_issues
        )

        # 5. Scene objects (meshes, block instances, proxy placeholders)
        exported_meshes = 0
        exported_instances = 0
        exported_proxies = 0
        mirrored_corrected = 0
        split_multimat_count = 0
        total_quads = idef_quads
        total_tris = idef_tris
        total_ngons = idef_ngons
        total_objs = len(scene.objects)
        last_pct = start_pct
        mode_label = "V-Ray" if material_mode == "vray" else "nativo"

        for obj_idx, obj in enumerate(scene.objects, start=1):
            if cancel_check is not None and cancel_check():
                raise ExportCancelledError("Exportación cancelada durante la escritura del archivo .3dm.")
            if progress_callback is not None and total_objs > 0:
                pct = start_pct + int((obj_idx / total_objs) * max(1, end_pct - start_pct))
                if pct != last_pct or obj_idx == total_objs:
                    last_pct = pct
                    progress_callback(min(end_pct, pct), f"Escribiendo .3dm {mode_label} ({obj_idx}/{total_objs}): {obj.name}")

            is_mirrored = _matrix_determinant_3x3(obj.transform) < 0.0

            if obj.instance_def_id and obj.instance_def_id in idef_id_to_index:
                attrs = self._make_object_attributes(obj, layer_id_to_index, group_id_to_index, None)
                attrs.SetUserString("Max2Rhino.GeometryType", "InstanceReference")
                if is_mirrored:
                    attrs.SetUserString("Max2Rhino.MirroredTransform", "true")
                    if record_issues:
                        report.add_issue(
                            code="MIRRORED_INSTANCE_NOTE",
                            severity=IssueSeverity.INFO,
                            message=(
                                f"Instancia '{obj.name}' posee escala negativa / espejo (det < 0). "
                                "Rhino conserva la matriz reflejada; compruebe la orientación de sus caras al renderizar."
                            ),
                            object_name=obj.name,
                        )
                f.Objects.AddInstanceObject(
                    idef_id_to_index[obj.instance_def_id],
                    _to_rhino_transform(obj.transform, scale),
                    attrs,
                )
                exported_instances += 1
                continue

            if obj.proxy is not None:
                if not options.export_proxies_as_placeholders:
                    continue
                bmin = obj.proxy.preview_bbox_min or (-500.0, -500.0, 0.0)
                bmax = obj.proxy.preview_bbox_max or (500.0, 500.0, 1000.0)
                proxy_mesh = _create_bbox_mesh(bmin, bmax, scale)
                proxy_mesh.Transform(_to_rhino_transform(obj.transform, scale))
                if is_mirrored:
                    proxy_mesh.Flip(True, True, True)
                mat_idx = self._resolve_single_material_index(obj.proxy.material_id, mat_id_to_index)
                attrs = self._make_object_attributes(obj, layer_id_to_index, group_id_to_index, mat_idx)
                attrs.SetUserString("Max2Rhino.IsProxyPlaceholder", "true")
                attrs.SetUserString("Max2Rhino.ProxyKind", obj.proxy.proxy_kind)
                attrs.SetUserString("Max2Rhino.ProxyPath", obj.proxy.file_path)
                f.Objects.AddMesh(proxy_mesh, attrs)
                exported_proxies += 1
                continue

            if obj.mesh is None:
                continue

            mat_data = scene.materials.get(obj.material_id) if obj.material_id else None
            is_multimat = (
                mat_data is not None
                and bool(mat_data.sub_materials)
                and options.split_multimaterials
            )
            sub_meshes = _split_mesh_by_material_id(obj.mesh) if is_multimat else {1: obj.mesh}
            did_split = len(sub_meshes) > 1

            # Create a Rhino group when splitting a multi-material mesh so pieces stay organized
            split_group_idx: Optional[int] = None
            if did_split:
                split_group_idx = f.AllGroups.AddGroup()
                f.AllGroups[split_group_idx].Name = f"{obj.name}_MultiMat"
                split_multimat_count += 1
                if record_issues:
                    report.add_issue(
                        code="MULTIMAT_MESH_SPLIT",
                        severity=IssueSeverity.INFO,
                        message=(
                            f"Malla '{obj.name}' con Multi/Sub-Object dividida en {len(sub_meshes)} "
                            f"sub-mallas agrupadas ('{obj.name}_MultiMat') porque Rhino Mesh no soporta "
                            "materiales por cara de forma nativa."
                        ),
                        object_name=obj.name,
                        material_name=mat_data.name if mat_data else None,
                    )

            xf = _to_rhino_transform(obj.transform, scale)
            if is_mirrored:
                mirrored_corrected += 1
                if record_issues:
                    report.add_issue(
                        code="MIRRORED_TRANSFORM_CORRECTED",
                        severity=IssueSeverity.INFO,
                        message=(
                            f"Malla '{obj.name}' tenía escala negativa / espejo (det < 0); "
                            "se invirtió el orden de vértices y normales (Mesh.Flip) para mantener las caras hacia afuera."
                        ),
                        object_name=obj.name,
                    )
            for slot_id, sub_mesh_data in sub_meshes.items():
                rmesh, ngons = _build_rhino_mesh(sub_mesh_data, scale, preserve_polygons=options.preserve_polygons)
                rmesh.Transform(xf)
                if is_mirrored:
                    rmesh.Flip(True, True, True)
                total_quads += rmesh.Faces.QuadCount
                total_tris += rmesh.Faces.TriangleCount
                total_ngons += ngons
                if ngons > 0 and record_issues:
                    report.add_issue(
                        code="NGON_DECOMPOSED_TO_QUADS_TRIS",
                        severity=IssueSeverity.INFO,
                        message=(
                            f"Malla '{obj.name}' contenía {ngons} polígono(s) de 5+ lados (n-gons). "
                            "rhino3dm 9.x no expone escritura directa de n-gons, por lo que se descompusieron "
                            "priorizando quads nativos y como máximo un triángulo por cara."
                        ),
                        object_name=obj.name,
                    )
                if is_multimat and mat_data is not None:
                    target_mat_id = mat_data.sub_materials.get(slot_id)
                else:
                    target_mat_id = obj.material_id
                mat_idx = self._resolve_single_material_index(target_mat_id, mat_id_to_index)
                attrs = self._make_object_attributes(obj, layer_id_to_index, group_id_to_index, mat_idx)
                if is_mirrored:
                    attrs.SetUserString("Max2Rhino.MirroredFlipped", "true")
                if ngons > 0:
                    attrs.SetUserString("Max2Rhino.OriginalNgonCount", str(ngons))
                if did_split:
                    attrs.Name = f"{obj.name}_ID{slot_id}"
                    attrs.SetUserString("Max2Rhino.SourceObject", obj.name)
                    attrs.SetUserString("Max2Rhino.MaterialID", str(slot_id))
                    attrs.SetUserString("Max2Rhino.SplitFromMultiMat", "true")
                    if split_group_idx is not None:
                        attrs.AddToGroup(split_group_idx)
                else:
                    attrs.SetUserString("Max2Rhino.GeometryType", "Mesh")
                f.Objects.AddMesh(rmesh, attrs)
                exported_meshes += 1

        # 6. Lights
        exported_lights = 0
        if options.export_lights:
            exported_lights = self._write_lights(f, scene, scale, layer_id_to_index, report if record_issues else None)

        # 7. Cameras -> Rhino NamedViews
        exported_cameras = 0
        if options.export_cameras:
            exported_cameras = self._write_cameras(f, scene, scale, report if record_issues else None)

        # Write output .3dm archive
        out_path = Path(output_path_override) if output_path_override is not None else Path(options.output_3dm_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        ok = f.Write(str(out_path), options.rhino_version)
        if not ok:
            raise RuntimeError(f"rhino3dm failed to write archive: {out_path}")

        if record_issues or not report.stats:
            report.stats.update(
                {
                    "layers": len(f.Layers),
                    "groups": len(f.AllGroups),
                    "materials": len(f.Materials),
                    "instance_definitions": len(f.InstanceDefinitions),
                    "meshes_written": exported_meshes,
                    "instances_written": exported_instances,
                    "proxies_written": exported_proxies,
                    "mirrored_meshes_corrected": mirrored_corrected,
                    "quads_written": total_quads,
                    "triangles_written": total_tris,
                    "ngons_decomposed": total_ngons,
                    "multimaterial_splits": split_multimat_count,
                    "lights_written": exported_lights,
                    "cameras_written": exported_cameras,
                    "unit_scale_applied": scale,
                }
            )
        return out_path

    def _write_layers(self, f: r3d.File3dm, scene: SceneData) -> Dict[str, int]:
        id_to_index: Dict[str, int] = {}
        layer_map = {l.id: l for l in scene.layers}

        def ensure_layer(lid: str) -> int:
            if lid in id_to_index:
                return id_to_index[lid]
            ldata = layer_map[lid]
            if ldata.parent_id and ldata.parent_id in layer_map:
                parent_idx = ensure_layer(ldata.parent_id)
                parent_uuid = f.Layers[parent_idx].Id
                idx = f.Layers.AddLayer(ldata.name, ldata.color_rgba, parent_uuid)
            else:
                idx = f.Layers.AddLayer(ldata.name, ldata.color_rgba)
            layer_obj = f.Layers[idx]
            layer_obj.IsVisible = ldata.visible
            layer_obj.IsLocked = ldata.locked
            layer_obj.SetUserString("Max2Rhino.LayerId", ldata.id)
            id_to_index[lid] = idx
            return idx

        for ldata in scene.layers:
            ensure_layer(ldata.id)

        if not f.Layers:
            f.Layers.AddDefaultLayer("Default", (0, 0, 0, 255))
        return id_to_index

    def _write_groups(self, f: r3d.File3dm, scene: SceneData) -> Dict[str, int]:
        id_to_index: Dict[str, int] = {}
        for gdata in scene.groups:
            gi = f.AllGroups.AddGroup()
            grp = f.AllGroups[gi]
            grp.Name = gdata.name
            grp.SetUserString("Max2Rhino.GroupId", gdata.id)
            if gdata.parent_id:
                grp.SetUserString("Max2Rhino.ParentGroupId", gdata.parent_id)
            id_to_index[gdata.id] = gi
        return id_to_index

    def _write_materials(
        self,
        f: r3d.File3dm,
        scene: SceneData,
        report: ExportReport,
        *,
        material_mode: str = "native",
        vrmat_filename: Optional[str] = None,
        record_issues: bool = True,
    ) -> Dict[str, int]:
        id_to_index: Dict[str, int] = {}
        asset_urls = compute_vrmat_asset_urls(scene) if (material_mode == "vray" and vrmat_filename) else {}
        for mid, mat_data in scene.materials.items():
            # Multi/Sub-Object containers themselves do not become a single Rhino material.
            if mat_data.sub_materials:
                continue
            mapped = map_material_to_pbr(
                mat_data,
                prefer_inverted_roughness=(material_mode == "native"),
            )
            rm = r3d.Material()
            rm.Name = mat_data.name
            rm.ToPhysicallyBased()
            pb = rm.PhysicallyBased
            pb.BaseColor = r3d.Color4f(*mapped.base_color)
            pb.Metallic = mapped.metallic
            pb.Roughness = mapped.roughness
            pb.Specular = mapped.specular
            pb.ReflectiveIOR = mapped.reflective_ior
            pb.Opacity = mapped.opacity
            pb.OpacityIOR = mapped.opacity_ior
            pb.OpacityRoughness = mapped.opacity_roughness
            pb.Clearcoat = mapped.clearcoat
            pb.ClearcoatRoughness = mapped.clearcoat_roughness
            pb.Anisotropic = mapped.anisotropic
            pb.AnisotropicRotation = mapped.anisotropic_rotation
            pb.Subsurface = mapped.subsurface
            pb.Emission = r3d.Color4f(*mapped.emission)

            for slot_key, tex_ref in mapped.pbr_textures.items():
                rhino_tt = _PBR_SLOT_TO_RHINO_TEX_TYPE.get(slot_key)
                if rhino_tt is None or not tex_ref.relative_path:
                    continue
                rtex = _build_rhino_texture(tex_ref, rhino_tt)
                pb.SetTexture(rtex, rhino_tt)

            # Critical rhino3dm 9.2.0 requirement: sync legacy fields so PBR scalars & texture transforms persist.
            pb.SynchronizeLegacyMaterial()

            # Preserve lossless V-Ray metadata on the Rhino Material
            rm.SetUserString("Max2Rhino.MaterialId", mid)
            rm.SetUserString("Max2Rhino.SourceClass", mat_data.source_class)
            rm.SetUserString("Max2Rhino.Archetype", mapped.material_archetype)
            rm.SetUserString("Max2Rhino.MaterialMode", "vray_variant" if material_mode == "vray" else "native_pbr")
            if material_mode == "vray" and vrmat_filename:
                rm.SetUserString("Max2Rhino.VRayMatLibraryRef", vrmat_filename)
                rm.SetUserString("Max2Rhino.VRayMatAssetUrl", asset_urls.get(mid, f"/{mat_data.name}"))
            snapshot = {
                "name": mat_data.name,
                "source_class": mat_data.source_class,
                "diffuse_color": mat_data.diffuse_color,
                "reflection_color": mat_data.reflection_color,
                "reflection_glossiness": mat_data.reflection_glossiness,
                "use_roughness": mat_data.use_roughness,
                "roughness": mat_data.roughness,
                "metalness": mat_data.metalness,
                "fresnel_reflections": mat_data.fresnel_reflections,
                "fresnel_ior": mat_data.fresnel_ior,
                "refraction_color": mat_data.refraction_color,
                "refraction_glossiness": mat_data.refraction_glossiness,
                "refraction_ior": mat_data.refraction_ior,
                "opacity": mat_data.opacity,
                "emission_color": mat_data.emission_color,
                "emission_multiplier": mat_data.emission_multiplier,
                "clearcoat_amount": mat_data.clearcoat_amount,
                "clearcoat_glossiness": mat_data.clearcoat_glossiness,
                "anisotropy": mat_data.anisotropy,
                "two_sided": mat_data.two_sided,
                "bump_amount": mat_data.bump_amount,
                "textures": [
                    {
                        "slot": t.slot,
                        "relative_path": t.relative_path,
                        "is_procedural": t.is_procedural,
                        "procedural_type": t.procedural_type,
                        "is_indirect": t.is_indirect,
                        "indirect_chain": t.indirect_chain,
                        "is_normal_map": t.is_normal_map,
                        "repeat_uv": t.repeat_uv,
                        "offset_uv": t.offset_uv,
                    }
                    for t in mat_data.textures
                ],
                "raw_params": mat_data.raw_params,
            }
            rm.SetUserString("Max2Rhino.VRaySourceJSON", json.dumps(snapshot, ensure_ascii=False))

            idx = f.Materials.AddMaterial(rm)
            id_to_index[mid] = idx

            if record_issues:
                for code, severity, msg in mapped.notes:
                    report.add_issue(code=code, severity=severity, message=msg, material_name=mat_data.name)

        return id_to_index

    def _write_instance_defs(
        self,
        f: r3d.File3dm,
        scene: SceneData,
        scale: float,
        mat_id_to_index: Dict[str, int],
        options: ExportOptions,
        report: ExportReport,
        *,
        record_issues: bool = True,
    ) -> Tuple[Dict[str, int], int, int, int]:
        id_to_index: Dict[str, int] = {}
        quads_total = 0
        tris_total = 0
        ngons_total = 0
        for idef_id, idef in scene.instance_defs.items():
            mat_data = scene.materials.get(idef.material_id) if idef.material_id else None
            is_multimat = (
                mat_data is not None
                and bool(mat_data.sub_materials)
                and options.split_multimaterials
            )
            sub_meshes = _split_mesh_by_material_id(idef.mesh) if is_multimat else {1: idef.mesh}
            geoms: List[r3d.GeometryBase] = []
            attrs_list: List[r3d.ObjectAttributes] = []
            for slot_id, sub_mesh_data in sub_meshes.items():
                rmesh, ngons = _build_rhino_mesh(sub_mesh_data, scale, preserve_polygons=options.preserve_polygons)
                quads_total += rmesh.Faces.QuadCount
                tris_total += rmesh.Faces.TriangleCount
                ngons_total += ngons
                attrs = r3d.ObjectAttributes()
                attrs.Name = f"{idef.name}_ID{slot_id}" if len(sub_meshes) > 1 else idef.name
                if ngons > 0:
                    attrs.SetUserString("Max2Rhino.OriginalNgonCount", str(ngons))
                    if record_issues:
                        report.add_issue(
                            code="NGON_DECOMPOSED_TO_QUADS_TRIS",
                            severity=IssueSeverity.INFO,
                            message=(
                                f"Definición de bloque '{idef.name}' contenía {ngons} n-gon(s) de 5+ lados "
                                "descompuestos priorizando quads nativos."
                            ),
                            object_name=idef.name,
                        )
                target_mat_id = mat_data.sub_materials.get(slot_id) if (is_multimat and mat_data) else idef.material_id
                mat_idx = self._resolve_single_material_index(target_mat_id, mat_id_to_index)
                if mat_idx is not None:
                    attrs.MaterialIndex = mat_idx
                    attrs.MaterialSource = r3d.ObjectMaterialSource.MaterialFromObject
                geoms.append(rmesh)
                attrs_list.append(attrs)
            bp = r3d.Point3d(
                idef.base_point[0] * scale,
                idef.base_point[1] * scale,
                idef.base_point[2] * scale,
            )
            idx = f.InstanceDefinitions.Add(idef.name, idef.description, bp, geoms, attrs_list)
            id_to_index[idef_id] = idx
        return id_to_index, quads_total, tris_total, ngons_total

    def _resolve_single_material_index(
        self, mat_id: Optional[str], mat_id_to_index: Dict[str, int]
    ) -> Optional[int]:
        if not mat_id:
            return None
        return mat_id_to_index.get(mat_id)

    def _make_object_attributes(
        self,
        obj: SceneObject,
        layer_id_to_index: Dict[str, int],
        group_id_to_index: Dict[str, int],
        mat_idx: Optional[int],
    ) -> r3d.ObjectAttributes:
        attrs = r3d.ObjectAttributes()
        attrs.Name = obj.name
        attrs.Visible = obj.visible
        attrs.CastsShadows = obj.cast_shadows
        attrs.ReceivesShadows = obj.receive_shadows
        if obj.layer_id and obj.layer_id in layer_id_to_index:
            attrs.LayerIndex = layer_id_to_index[obj.layer_id]
        for gid in obj.group_ids:
            if gid in group_id_to_index:
                attrs.AddToGroup(group_id_to_index[gid])
        if mat_idx is not None:
            attrs.MaterialIndex = mat_idx
            attrs.MaterialSource = r3d.ObjectMaterialSource.MaterialFromObject
        if obj.parent_name:
            attrs.SetUserString("Max2Rhino.ParentNode", obj.parent_name)
        attrs.SetUserString("Max2Rhino.SourceObjectId", obj.id)
        for k, v in obj.user_metadata.items():
            attrs.SetUserString(k, str(v))
        return attrs

    def _write_lights(
        self,
        f: r3d.File3dm,
        scene: SceneData,
        scale: float,
        layer_id_to_index: Dict[str, int],
        report: Optional[ExportReport],
    ) -> int:
        count = 0
        for ld in scene.lights:
            lt = r3d.Light()
            lt.Name = ld.name
            lt.IsEnabled = ld.enabled
            lt.Location = r3d.Point3d(ld.position[0] * scale, ld.position[1] * scale, ld.position[2] * scale)
            lt.Direction = r3d.Vector3d(*ld.direction)
            lt.Diffuse = (
                int(max(0.0, min(1.0, ld.color[0])) * 255),
                int(max(0.0, min(1.0, ld.color[1])) * 255),
                int(max(0.0, min(1.0, ld.color[2])) * 255),
                255,
            )
            lt.Intensity = float(ld.intensity)

            if ld.light_type == "spot":
                lt.LightStyle = r3d.LightStyle.WorldSpot
                lt.SpotAngleRadians = math.radians(max(1.0, ld.spot_angle_deg) * 0.5)
                lt.HotSpot = max(0.0, min(1.0, ld.hotspot_deg / max(1.0, ld.spot_angle_deg)))
            elif ld.light_type == "directional":
                lt.LightStyle = r3d.LightStyle.WorldDirectional
            elif ld.light_type == "rect":
                lt.LightStyle = r3d.LightStyle.WorldRectangular
                lt.Width = r3d.Vector3d(ld.width * scale, 0.0, 0.0)
                lt.Length = r3d.Vector3d(0.0, ld.length * scale, 0.0)
            elif ld.light_type == "linear":
                lt.LightStyle = r3d.LightStyle.WorldLinear
                lt.Length = r3d.Vector3d(ld.length * scale, 0.0, 0.0)
            else:
                lt.LightStyle = r3d.LightStyle.WorldPoint
                if report is not None and ld.light_type in ("dome", "ies", "mesh", "sphere", "disc"):
                    report.add_issue(
                        code="LIGHT_TYPE_APPROX",
                        severity=IssueSeverity.WARNING,
                        message=(
                            f"Luz V-Ray '{ld.name}' ({ld.source_class}/{ld.light_type}) aproximada "
                            "como luz puntual en la tabla nativa de Rhino; metadatos originales guardados en UserStrings."
                        ),
                        object_name=ld.name,
                    )

            lt.SetUserString("Max2Rhino.SourceLightClass", ld.source_class)
            lt.SetUserString("Max2Rhino.SourceLightType", ld.light_type)
            if ld.raw_params.get("relative_dome_texture_path"):
                lt.SetUserString("Max2Rhino.DomeTexture", ld.raw_params["relative_dome_texture_path"])
            if ld.raw_params.get("relative_ies_path"):
                lt.SetUserString("Max2Rhino.IESProfile", ld.raw_params["relative_ies_path"])

            attrs = r3d.ObjectAttributes()
            attrs.Name = ld.name
            if ld.layer_id and ld.layer_id in layer_id_to_index:
                attrs.LayerIndex = layer_id_to_index[ld.layer_id]
            f.Objects.Add(lt, attrs)
            count += 1
        return count

    def _write_cameras(
        self,
        f: r3d.File3dm,
        scene: SceneData,
        scale: float,
        report: Optional[ExportReport],
    ) -> int:
        count = 0
        for cam in scene.cameras:
            vi = r3d.ViewInfo()
            vi.Name = cam.name
            vp = vi.Viewport
            loc = r3d.Point3d(cam.position[0] * scale, cam.position[1] * scale, cam.position[2] * scale)
            tgt = r3d.Point3d(cam.target[0] * scale, cam.target[1] * scale, cam.target[2] * scale)
            direction = r3d.Vector3d(tgt.X - loc.X, tgt.Y - loc.Y, tgt.Z - loc.Z)
            if direction.Length < 1e-6:
                direction = r3d.Vector3d(0.0, 1.0, 0.0)
            vp.SetCameraLocation(loc)
            vp.SetCameraDirection(direction)
            vp.SetCameraUp(r3d.Vector3d(*cam.up))
            vp.TargetPoint = tgt
            if cam.is_orthographic:
                vp.ChangeToParallelProjection(True)
            else:
                vp.ChangeToPerspectiveProjection(direction.Length, True, float(cam.lens_mm))
                vp.Camera35mmLensLength = float(cam.lens_mm)
            vp.SetUserString("Max2Rhino.SourceCameraClass", cam.source_class)
            if cam.f_stop is not None:
                vp.SetUserString("Max2Rhino.FStop", str(cam.f_stop))
            if cam.iso is not None:
                vp.SetUserString("Max2Rhino.ISO", str(cam.iso))
            if cam.shutter_speed is not None:
                vp.SetUserString("Max2Rhino.ShutterSpeed", str(cam.shutter_speed))
            f.NamedViews.Add(vi)
            count += 1
            if report is not None and (cam.f_stop is not None or cam.iso is not None or cam.shutter_speed is not None):
                report.add_issue(
                    code="CAMERA_EXPOSURE_NOTE",
                    severity=IssueSeverity.INFO,
                    message=(
                        f"Cámara '{cam.name}' exportada como NamedView (lens={cam.lens_mm:.1f} mm). "
                        "Parámetros de exposición física (f-stop/ISO/shutter) guardados en UserStrings."
                    ),
                    object_name=cam.name,
                )
        return count
