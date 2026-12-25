"""Non-destructive 3ds Max 2027 scene extractor built on official `pymxs` API.

Design notes:
- Targets 3ds Max 2027 (Python 3.13 + pymxs + PySide6). Zero `MaxPlus` usage.
- MUST run on the main Python thread (3ds Max 2027 `DirtyNotificationEventMonitor` caveat).
- Read-only: uses `snapshotAsMesh` (and frees temporary TriMesh via `rt.delete`), never alters
  active selection, asset paths, modifiers, or `maxFileName` / save state.
- Walks full material graphs recursively to discover indirect bitmap references inside
  `VRayBlendMtl`, `VRay2SidedMtl`, `MultiMaterial`, `ColorCorrection`, `Composite`,
  `VRayNormalMap`, `VRayColor2Bump`, `VRayBitmap`, `Bitmaptexture`, etc.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from max2rhino.core.schema import (
    CameraData,
    ExportCancelledError,
    ExportIssue,
    ExportOptions,
    GroupData,
    InstanceDef,
    IssueSeverity,
    LayerData,
    LightData,
    MaterialData,
    Matrix4x4,
    MeshData,
    ProxyRef,
    SceneData,
    SceneObject,
    TextureRef,
)
from max2rhino.core.units import normalize_unit_name

from .base import SceneExtractor
from .polygon_utils import (
    compute_normals_from_smoothing_groups,
    expand_uv_seams,
    reconstruct_quads_from_triangles,
)

# Known procedural texture classes that cannot be copied as flat bitmap files.
_PROCEDURAL_MAP_CLASSES = frozenset(
    {
        "Noise",
        "Cellular",
        "Dent",
        "Gradient",
        "Gradient_Ramp",
        "Marble",
        "Smoke",
        "Speckle",
        "Splat",
        "Stucco",
        "Swirl",
        "Waves",
        "Wood",
        "Falloff",
        "VRayDirt",
        "VRayEdgesTex",
        "VRaySky",
        "VRayTriplanarTex",
        "VRayCurvature",
        "VRayDistanceTex",
        "VRayMultiSubTex",
        "Tiles",
        "Checker",
    }
)

# Wrapper/composite maps whose sub-texmaps must be traversed recursively for indirect bitmaps.
_WRAPPER_MAP_CLASSES = frozenset(
    {
        "Color_Correction",
        "ColorCorrection",
        "RGB_Multiply",
        "Mix",
        "CompositeTexturemap",
        "Output",
        "VRayNormalMap",
        "Normal_Bump",
        "VRayColor2Bump",
        "VRayCompTex",
        "VRayColor",
        "Mask",
        "Blend",
    }
)


def _color_to_rgb(val: Any, default: Tuple[float, float, float] = (0.7, 0.7, 0.7)) -> Tuple[float, float, float]:
    if val is None:
        return default
    try:
        return (
            max(0.0, min(1.0, float(val.r) / 255.0)),
            max(0.0, min(1.0, float(val.g) / 255.0)),
            max(0.0, min(1.0, float(val.b) / 255.0)),
        )
    except Exception:
        return default


def _matrix3_to_4x4(tm: Any) -> Matrix4x4:
    """Convert a 3ds Max row-vector Matrix3 to a row-major 4x4 affine matrix (column-vector convention)."""
    r1, r2, r3, r4 = tm.row1, tm.row2, tm.row3, tm.row4
    return (
        (float(r1.x), float(r2.x), float(r3.x), float(r4.x)),
        (float(r1.y), float(r2.y), float(r3.y), float(r4.y)),
        (float(r1.z), float(r2.z), float(r3.z), float(r4.z)),
        (0.0, 0.0, 0.0, 1.0),
    )


def _safe_getattr(obj: Any, name: str, default: Any = None) -> Any:
    try:
        return getattr(obj, name)
    except Exception:
        return default


def get_node_instances(rt: Any, node: Any, byref_fn: Any) -> List[Any]:
    """Return all instance nodes sharing `node`'s base object via 3ds Max's 2-arg by-ref API.

    MAXScript signature: `<DWORD>InstanceMgr.GetInstances <node>source <&node array>instances`.
    In `pymxs` (3ds Max 2021-2027), `&` output parameters require `pymxs.byref(None)`,
    and the call returns `(count, instances)`.
    """
    result = rt.InstanceMgr.GetInstances(node, byref_fn(None))
    if result is None:
        return []
    if isinstance(result, tuple) and len(result) == 2:
        count, instances = result
        if instances is None or isinstance(instances, (str, bytes)):
            return []
        try:
            items = list(instances)
        except TypeError:
            return []
        if isinstance(count, int) and not isinstance(count, bool) and count <= 0 and not items:
            return []
        return items
    if isinstance(result, (str, bytes)):
        return []
    try:
        return list(result)
    except TypeError:
        return []


def _node_modifier_signature(rt: Any, node: Any) -> Tuple[Tuple[str, bool, int], ...]:
    """Return a deterministic signature for a node's modifier stack (read-only)."""
    mods = _safe_getattr(node, "modifiers", None)
    if mods is None:
        return ()
    mod_list: List[Any]
    try:
        mod_list = list(mods)
    except TypeError:
        count = _safe_getattr(mods, "count", None)
        if count is None:
            return ()
        try:
            mod_list = [mods[i] for i in range(int(count))]
        except Exception:
            return ()
    sig: List[Tuple[str, bool, int]] = []
    for mod in mod_list:
        mod_cls = str(rt.classOf(mod)) if hasattr(rt, "classOf") else type(mod).__name__
        enabled = bool(_safe_getattr(mod, "enabled", True))
        try:
            mod_handle = int(rt.getHandleByAnim(mod)) if hasattr(rt, "getHandleByAnim") else 0
        except Exception:
            mod_handle = 0
        sig.append((mod_cls, enabled, mod_handle))
    return tuple(sig)


class MaxSceneExtractor(SceneExtractor):
    """Extract live 3ds Max 2027 scene state via `pymxs` into SceneData IR."""

    def __init__(self) -> None:
        try:
            import pymxs  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "MaxSceneExtractor requires 3ds Max 2027 (`pymxs` module not available in this Python environment)."
            ) from exc
        self.rt = pymxs.runtime
        self._byref = pymxs.byref
        self._materials: Dict[str, MaterialData] = {}
        self._mat_handle_to_id: Dict[int, str] = {}
        self._layers: Dict[str, LayerData] = {}
        self._groups: Dict[str, GroupData] = {}
        self._instance_defs: Dict[str, InstanceDef] = {}
        self._baseobj_to_idef: Dict[Any, str] = {}
        self._baseobj_variant_counts: Dict[int, int] = {}
        self._issues: List[ExportIssue] = []

    def extract(
        self,
        options: ExportOptions,
        *,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> SceneData:
        rt = self.rt
        self._materials.clear()
        self._mat_handle_to_id.clear()
        self._layers.clear()
        self._groups.clear()
        self._instance_defs.clear()
        self._baseobj_to_idef.clear()
        self._issues.clear()

        def _report(pct: int, msg: str) -> None:
            if progress_callback is not None:
                progress_callback(max(0, min(100, int(pct))), msg)

        def _check_cancel() -> None:
            if cancel_check is not None and cancel_check():
                raise ExportCancelledError("Exportación cancelada durante la extracción de la escena.")

        # Detect source units (read-only)
        raw_unit = str(_safe_getattr(rt.units, "SystemType", "millimeters"))
        try:
            source_units = normalize_unit_name(raw_unit)
        except ValueError:
            source_units = "Millimeters"
            self._issues.append(
                ExportIssue(
                    code="UNIT_FALLBACK",
                    severity=IssueSeverity.WARNING,
                    message=f"Unidad de sistema '{raw_unit}' no reconocida; se asumirá Millimeters.",
                )
            )
        target_units = normalize_unit_name(options.target_units) if options.target_units else source_units

        source_file = str(rt.maxFilePath or "") + str(rt.maxFileName or "")
        scene_name = str(rt.maxFileName or "MaxScene").rsplit(".", 1)[0] or "MaxScene"

        # Gather nodes non-destructively (never alter rt.selection)
        raw_nodes = list(rt.selection) if options.selection_only else list(rt.objects)
        if options.selection_only and not raw_nodes:
            self._issues.append(
                ExportIssue(
                    code="EMPTY_SELECTION",
                    severity=IssueSeverity.ERROR,
                    message="La opción 'Export selection only' está activa pero no hay objetos seleccionados.",
                )
            )

        # Extract layers
        _check_cancel()
        _report(5, "Leyendo capas y jerarquías...")
        self._extract_layers()

        objects: List[SceneObject] = []
        lights: List[LightData] = []
        cameras: List[CameraData] = []

        total_nodes = len(raw_nodes)
        last_pct = 5
        for idx, node in enumerate(raw_nodes, start=1):
            _check_cancel()
            if total_nodes > 0:
                pct = 6 + int((idx / total_nodes) * 44)
                if pct != last_pct or idx == total_nodes:
                    last_pct = pct
                    node_name = str(_safe_getattr(node, "name", f"nodo_{idx}"))
                    _report(pct, f"Extrayendo {idx}/{total_nodes}: {node_name}")

            super_cls = str(rt.superClassOf(node))
            cls_name = str(rt.classOf(node))

            # Skip group heads as geometry; record group membership separately
            if bool(_safe_getattr(rt, "isGroupHead", lambda _: False)(node)):
                self._ensure_group(node)
                continue

            if super_cls == "GeometryClass":
                scene_obj = self._extract_geometry_node(node, cls_name, options)
                if scene_obj is not None:
                    objects.append(scene_obj)
            elif super_cls == "light" and options.export_lights:
                light_data = self._extract_light_node(node, cls_name)
                if light_data is not None:
                    lights.append(light_data)
            elif super_cls == "camera" and options.export_cameras:
                cam_data = self._extract_camera_node(node, cls_name)
                if cam_data is not None:
                    cameras.append(cam_data)

        _report(50, f"Escena leída: {len(objects)} objeto(s), {len(self._materials)} material(es).")
        return SceneData(
            name=scene_name,
            source_file=source_file,
            source_units=source_units,
            target_units=target_units,
            selection_only=options.selection_only,
            source_app=f"3ds Max {self._detect_max_year()}",
            source_renderer=str(rt.classOf(rt.renderers.current)),
            layers=list(self._layers.values()),
            groups=list(self._groups.values()),
            materials=dict(self._materials),
            instance_defs=dict(self._instance_defs),
            objects=objects,
            lights=lights,
            cameras=cameras,
            issues=list(self._issues),
        )

    def _detect_max_year(self) -> str:
        try:
            ver = self.rt.maxVersion()
            # maxVersion()[0] is e.g. 29000 for 3ds Max 2027
            major = int(ver[0]) // 1000
            return str(1998 + major)
        except Exception:
            return "2027"

    def _extract_layers(self) -> None:
        rt = self.rt
        count = int(rt.LayerManager.count)
        for i in range(count):
            layer = rt.LayerManager.getLayer(i)
            lid = f"layer_{i}_{layer.name}"
            parent = layer.getParent()
            parent_id = None
            if parent is not None:
                parent_id = self._find_layer_id_by_name(str(parent.name))
            wire = _safe_getattr(layer, "wireColor")
            rgba = (
                int(_safe_getattr(wire, "r", 128)),
                int(_safe_getattr(wire, "g", 128)),
                int(_safe_getattr(wire, "b", 128)),
                255,
            )
            self._layers[lid] = LayerData(
                id=lid,
                name=str(layer.name),
                parent_id=parent_id,
                color_rgba=rgba,
                visible=bool(_safe_getattr(layer, "on", True)),
                locked=bool(_safe_getattr(layer, "lock", False)),
            )

    def _find_layer_id_by_name(self, name: str) -> Optional[str]:
        for lid, ldata in self._layers.items():
            if ldata.name == name:
                return lid
        return None

    def _ensure_group(self, group_head: Any) -> str:
        rt = self.rt
        handle = int(rt.getHandleByAnim(group_head))
        gid = f"grp_{handle}"
        if gid not in self._groups:
            parent_node = _safe_getattr(group_head, "parent")
            parent_gid = None
            if parent_node is not None and bool(rt.isGroupHead(parent_node)):
                parent_gid = self._ensure_group(parent_node)
            self._groups[gid] = GroupData(
                id=gid,
                name=str(group_head.name),
                parent_id=parent_gid,
            )
        return gid

    def _collect_node_group_ids(self, node: Any) -> List[str]:
        rt = self.rt
        group_ids: List[str] = []
        current = _safe_getattr(node, "parent")
        while current is not None:
            if bool(rt.isGroupHead(current)):
                group_ids.append(self._ensure_group(current))
            current = _safe_getattr(current, "parent")
        return group_ids

    def _extract_geometry_node(self, node: Any, cls_name: str, options: ExportOptions) -> Optional[SceneObject]:
        rt = self.rt
        handle = int(rt.getHandleByAnim(node))
        layer_name = str(node.layer.name) if _safe_getattr(node, "layer") is not None else "0"
        layer_id = self._find_layer_id_by_name(layer_name)
        group_ids = self._collect_node_group_ids(node)
        parent_node = _safe_getattr(node, "parent")
        parent_name = str(parent_node.name) if parent_node is not None else None
        mat_id = self._extract_material(_safe_getattr(node, "material"))
        tm = _matrix3_to_4x4(node.transform)

        # V-Ray Proxy detection (never confuse with editable Rhino mesh!)
        if cls_name in ("VRayProxy", "VRayScene"):
            if not options.export_proxies_as_placeholders:
                self._issues.append(
                    ExportIssue(
                        code="PROXY_SKIPPED",
                        severity=IssueSeverity.WARNING,
                        message=f"Proxy V-Ray '{node.name}' ({cls_name}) omitido por configuración.",
                        object_name=str(node.name),
                    )
                )
                return None
            file_path = str(_safe_getattr(node, "filename", "") or _safe_getattr(node, "filePath", ""))
            proxy_kind = "vrscene" if cls_name == "VRayScene" else "vrmesh"
            bb = rt.nodeGetBoundingBox(node, rt.Matrix3(1))
            bmin = (float(bb[0].x), float(bb[0].y), float(bb[0].z))
            bmax = (float(bb[1].x), float(bb[1].y), float(bb[1].z))
            self._issues.append(
                ExportIssue(
                    code="PROXY_EXPORTED_AS_PLACEHOLDER",
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"Objeto proxy '{node.name}' ({cls_name}) exportado como placeholder de bounding box "
                        f"con referencia '{file_path}' en UserStrings. No es geometría editable."
                    ),
                    object_name=str(node.name),
                    asset_path=file_path,
                )
            )
            return SceneObject(
                id=f"obj_{handle}",
                name=str(node.name),
                layer_id=layer_id,
                group_ids=group_ids,
                parent_name=parent_name,
                transform=tm,
                material_id=mat_id,
                proxy=ProxyRef(
                    file_path=file_path,
                    proxy_kind=proxy_kind,
                    preview_bbox_min=bmin,
                    preview_bbox_max=bmax,
                    material_id=mat_id,
                    scale_factor=float(_safe_getattr(node, "scale", 1.0) or 1.0),
                ),
                visible=not bool(_safe_getattr(node, "isHidden", False)),
                user_metadata={"Max2Rhino.MaxClass": cls_name},
            )

        # Instance detection via shared baseObject handle + modifier/material variant key
        base_obj = _safe_getattr(node, "baseObject")
        base_handle = int(rt.getHandleByAnim(base_obj)) if base_obj is not None else handle
        is_instanced = False
        if options.preserve_instances and base_obj is not None:
            instances = get_node_instances(rt, node, self._byref)
            if len(instances) > 1:
                is_instanced = True

        variant_key = (
            base_handle,
            mat_id or "",
            _node_modifier_signature(rt, node),
        )
        if is_instanced and variant_key in self._baseobj_to_idef:
            return SceneObject(
                id=f"obj_{handle}",
                name=str(node.name),
                layer_id=layer_id,
                group_ids=group_ids,
                parent_name=parent_name,
                transform=tm,
                material_id=mat_id,
                instance_def_id=self._baseobj_to_idef[variant_key],
                visible=not bool(_safe_getattr(node, "isHidden", False)),
                cast_shadows=bool(_safe_getattr(node, "castShadows", True)),
                receive_shadows=bool(_safe_getattr(node, "receiveShadows", True)),
                user_metadata={"Max2Rhino.MaxClass": cls_name},
            )

        # Read-only polygon-preserving mesh extraction
        tri_mesh = self._extract_mesh_local(node, preserve_polygons=options.preserve_polygons)
        if tri_mesh is None:
            return None

        if is_instanced:
            variant_counts = getattr(self, "_baseobj_variant_counts", None)
            if variant_counts is None:
                variant_counts = {}
                self._baseobj_variant_counts = variant_counts
            variant_index = variant_counts.get(base_handle, 0) + 1
            variant_counts[base_handle] = variant_index
            if variant_index == 1:
                idef_id = f"idef_{base_handle}"
            else:
                idef_id = f"idef_{base_handle}_v{variant_index}"
                self._issues.append(
                    ExportIssue(
                        severity="info",
                        code="instance_variant_split",
                        message=(
                            f"Instanced node '{node.name}' shares baseObject #{base_handle} "
                            f"but differs in modifier stack or material; created separate block '{idef_id}'."
                        ),
                        object_name=str(node.name),
                    )
                )
            self._instance_defs[idef_id] = InstanceDef(
                id=idef_id,
                name=f"{node.name}_Def",
                mesh=tri_mesh,
                material_id=mat_id,
                base_point=(0.0, 0.0, 0.0),
                description=f"Instanced from 3ds Max node {node.name}",
            )
            self._baseobj_to_idef[variant_key] = idef_id
            return SceneObject(
                id=f"obj_{handle}",
                name=str(node.name),
                layer_id=layer_id,
                group_ids=group_ids,
                parent_name=parent_name,
                transform=tm,
                material_id=mat_id,
                instance_def_id=idef_id,
                visible=not bool(_safe_getattr(node, "isHidden", False)),
                cast_shadows=bool(_safe_getattr(node, "castShadows", True)),
                receive_shadows=bool(_safe_getattr(node, "receiveShadows", True)),
                user_metadata={"Max2Rhino.MaxClass": cls_name},
            )

        return SceneObject(
            id=f"obj_{handle}",
            name=str(node.name),
            layer_id=layer_id,
            group_ids=group_ids,
            parent_name=parent_name,
            transform=tm,
            material_id=mat_id,
            mesh=tri_mesh,
            visible=not bool(_safe_getattr(node, "isHidden", False)),
            cast_shadows=bool(_safe_getattr(node, "castShadows", True)),
            receive_shadows=bool(_safe_getattr(node, "receiveShadows", True)),
            user_metadata={"Max2Rhino.MaxClass": cls_name},
        )

    def _extract_mesh_local(self, node: Any, preserve_polygons: bool = True) -> Optional[MeshData]:
        """Extract local-space polygon mesh non-destructively.

        Strategy:
        1. If `preserve_polygons` is True and `node` is an unmodified `Editable_Poly`,
           read polygons directly via `rt.polyop` (preserves triangles, quads, and 5+ n-gons
           with zero scene copy or undo impact).
        2. Otherwise take a read-only `snapshotAsMesh` (freed in `finally`) and reconstruct
           quads from invisible diagonal edges (`not rt.getEdgeVis(...)`).
        """
        if preserve_polygons:
            mods = _safe_getattr(node, "modifiers")
            has_mods = bool(mods) and len(list(mods)) > 0
            base_obj = _safe_getattr(node, "baseObject")
            base_cls = str(self.rt.classOf(base_obj)) if base_obj is not None else ""
            if not has_mods and base_cls == "Editable_Poly":
                poly_mesh = self._read_editable_poly_local(node)
                if poly_mesh is not None:
                    return poly_mesh
        return self._snapshot_mesh_local(node, preserve_polygons=preserve_polygons)

    def _read_editable_poly_local(self, node: Any) -> Optional[MeshData]:
        """Read unmodified Editable_Poly directly via `polyop` (preserves quads & n-gons)."""
        rt = self.rt
        try:
            inv_tm = rt.inverse(node.transform)
            num_verts = int(rt.polyop.getNumVerts(node))
            num_faces = int(rt.polyop.getNumFaces(node))
            if num_verts == 0 or num_faces == 0:
                return None

            vertices: List[Tuple[float, float, float]] = []
            for vi in range(1, num_verts + 1):
                p = rt.polyop.getVert(node, vi) * inv_tm
                vertices.append((float(p.x), float(p.y), float(p.z)))

            faces: List[Tuple[int, ...]] = []
            mat_ids: List[int] = []
            smoothing_groups: List[int] = []
            has_uv = bool(rt.polyop.getMapSupport(node, 1))
            uv_coords: List[Tuple[float, float]] = []
            face_uv_indices: List[Tuple[int, ...]] = []
            if has_uv:
                num_tverts = int(rt.polyop.getNumMapVerts(node, 1))
                for ti in range(1, num_tverts + 1):
                    tv = rt.polyop.getMapVert(node, 1, ti)
                    uv_coords.append((float(tv.x), float(tv.y)))
            ngon_count = 0

            for fi in range(1, num_faces + 1):
                fverts = [int(v) - 1 for v in list(rt.polyop.getFaceVerts(node, fi))]
                if len(fverts) < 3:
                    continue
                if len(fverts) > 4:
                    ngon_count += 1
                faces.append(tuple(fverts))
                mat_ids.append(int(rt.polyop.getFaceMatID(node, fi)))
                raw_sg = rt.polyop.getFaceSmoothGroup(node, fi)
                smoothing_groups.append(int(raw_sg) & 0xFFFFFFFF if raw_sg is not None else 0)
                if has_uv:
                    tfverts = [int(t) - 1 for t in list(rt.polyop.getMapFace(node, 1, fi))]
                    face_uv_indices.append(tuple(tfverts))

            # 1. Compute crisp/smooth normals from 3ds Max smoothing groups (splits hard edges)
            vertices, faces, normals, sg_uv_faces = compute_normals_from_smoothing_groups(
                vertices,
                faces,
                smoothing_groups,
                face_uv_indices if has_uv else None,
            )

            # 2. Split vertices strictly along UV seams while keeping exact polygon arity & normals
            uvs: List[Tuple[float, float]] = []
            if has_uv and sg_uv_faces:
                vertices, faces, uvs, normals = expand_uv_seams(
                    vertices,
                    faces,
                    sg_uv_faces,
                    uv_coords,
                    normals=normals,
                )

            return MeshData(
                vertices=vertices,
                faces=faces,
                normals=normals,
                uvs=uvs if has_uv else [],
                material_ids=mat_ids,
                uv_channel_count=1 if has_uv else 0,
                original_ngon_count=ngon_count,
            )
        except Exception as exc:
            self._issues.append(
                ExportIssue(
                    code="POLYOP_FALLBACK_TO_TRIMESH",
                    severity=IssueSeverity.INFO,
                    message=f"Lectura directa polyop falló en '{node.name}' ({exc}); usando snapshotAsMesh con reconstrucción de quads.",
                    object_name=str(node.name),
                )
            )
            return None

    def _snapshot_mesh_local(self, node: Any, preserve_polygons: bool = True) -> Optional[MeshData]:
        """Take a non-destructive TriMesh snapshot in local node space and optionally reconstruct quads."""
        rt = self.rt
        mesh_obj = None
        try:
            mesh_obj = rt.snapshotAsMesh(node)
            if mesh_obj is None:
                return None
            inv_tm = rt.inverse(node.transform)
            num_verts = int(rt.getNumVerts(mesh_obj))
            num_faces = int(rt.getNumFaces(mesh_obj))
            if num_verts == 0 or num_faces == 0:
                return None

            vertices: List[Tuple[float, float, float]] = []
            normals: List[Tuple[float, float, float]] = []
            for vi in range(1, num_verts + 1):
                p = rt.getVert(mesh_obj, vi) * inv_tm
                vertices.append((float(p.x), float(p.y), float(p.z)))
                n = rt.getNormal(mesh_obj, vi)
                # Rotate normal back to local space (ignore translation)
                ln = rt.normalize(rt.point3(
                    n.x * inv_tm.row1.x + n.y * inv_tm.row2.x + n.z * inv_tm.row3.x,
                    n.x * inv_tm.row1.y + n.y * inv_tm.row2.y + n.z * inv_tm.row3.y,
                    n.x * inv_tm.row1.z + n.y * inv_tm.row2.z + n.z * inv_tm.row3.z,
                ))
                normals.append((float(ln.x), float(ln.y), float(ln.z)))

            tris: List[Tuple[int, int, int]] = []
            hidden_edges: List[Tuple[bool, bool, bool]] = []
            tri_mat_ids: List[int] = []
            has_uv = bool(rt.meshop.getMapSupport(mesh_obj, 1))
            uv_coords: List[Tuple[float, float]] = []
            face_uv_indices: List[Tuple[int, ...]] = []
            if has_uv:
                num_tverts = int(rt.meshop.getNumMapVerts(mesh_obj, 1))
                for ti in range(1, num_tverts + 1):
                    tv = rt.meshop.getMapVert(mesh_obj, 1, ti)
                    uv_coords.append((float(tv.x), float(tv.y)))

            for fi in range(1, num_faces + 1):
                f = rt.getFace(mesh_obj, fi)
                v0, v1, v2 = int(f.x) - 1, int(f.y) - 1, int(f.z) - 1
                tris.append((v0, v1, v2))
                tri_mat_ids.append(int(rt.getFaceMatID(mesh_obj, fi)))
                if preserve_polygons:
                    hidden_edges.append(
                        (
                            not bool(rt.getEdgeVis(mesh_obj, fi, 1)),
                            not bool(rt.getEdgeVis(mesh_obj, fi, 2)),
                            not bool(rt.getEdgeVis(mesh_obj, fi, 3)),
                        )
                    )
                if has_uv:
                    tf = rt.meshop.getMapFace(mesh_obj, 1, fi)
                    face_uv_indices.append((int(tf.x) - 1, int(tf.y) - 1, int(tf.z) - 1))

            # Split UV seams BEFORE reconstructing quads so seams are never merged across islands.
            uvs: List[Tuple[float, float]] = []
            tri_faces: List[Tuple[int, ...]] = [tuple(t) for t in tris]
            if has_uv and uv_coords:
                vertices, tri_faces, uvs, normals = expand_uv_seams(
                    vertices,
                    tri_faces,
                    face_uv_indices,
                    uv_coords,
                    normals=normals,
                )

            if preserve_polygons:
                split_tris = [(f[0], f[1], f[2]) for f in tri_faces]
                faces, mat_ids = reconstruct_quads_from_triangles(split_tris, hidden_edges, tri_mat_ids)
            else:
                faces, mat_ids = tri_faces, tri_mat_ids

            return MeshData(
                vertices=vertices,
                faces=faces,
                normals=normals,
                uvs=uvs if has_uv else [],
                material_ids=mat_ids,
                uv_channel_count=1 if has_uv else 0,
            )
        except Exception as exc:
            self._issues.append(
                ExportIssue(
                    code="MESH_SNAPSHOT_FAILED",
                    severity=IssueSeverity.ERROR,
                    message=f"No se pudo extraer la malla de '{node.name}': {exc}",
                    object_name=str(node.name),
                )
            )
            return None
        finally:
            if mesh_obj is not None:
                try:
                    rt.delete(mesh_obj)
                except Exception:
                    pass

    def _extract_material(self, max_mat: Any) -> Optional[str]:
        if max_mat is None:
            return None
        rt = self.rt
        handle = int(rt.getHandleByAnim(max_mat))
        if handle in self._mat_handle_to_id:
            return self._mat_handle_to_id[handle]

        mat_id = f"mat_{handle}"
        self._mat_handle_to_id[handle] = mat_id
        cls_name = str(rt.classOf(max_mat))
        mat_name = str(_safe_getattr(max_mat, "name", f"Material_{handle}"))

        data = MaterialData(id=mat_id, name=mat_name, source_class=cls_name)
        self._materials[mat_id] = data

        # Multi/Sub-Object material
        if cls_name == "Multimaterial":
            sub_list = _safe_getattr(max_mat, "materialList", [])
            mat_ids = _safe_getattr(max_mat, "materialIDList", [])
            for idx, sub in enumerate(sub_list or []):
                if sub is None:
                    continue
                sub_id = self._extract_material(sub)
                if sub_id is not None:
                    slot_num = int(mat_ids[idx]) if idx < len(mat_ids) else (idx + 1)
                    data.sub_materials[slot_num] = sub_id
            return mat_id

        # VRayBlendMtl / VRay2SidedMtl nested graphs
        if cls_name in ("VRayBlendMtl", "VRay2SidedMtl"):
            base_mat = _safe_getattr(max_mat, "baseMtl") or _safe_getattr(max_mat, "frontMtl")
            if base_mat is not None:
                base_id = self._extract_material(base_mat)
                if base_id:
                    data.nested_material_ids.append(base_id)
            coats = _safe_getattr(max_mat, "coatMtl", [])
            for coat in coats or []:
                if coat is not None:
                    cid = self._extract_material(coat)
                    if cid:
                        data.nested_material_ids.append(cid)
            back_mat = _safe_getattr(max_mat, "backMtl")
            if back_mat is not None:
                bid = self._extract_material(back_mat)
                if bid:
                    data.nested_material_ids.append(bid)
            if cls_name == "VRay2SidedMtl":
                data.two_sided = True

        # Extract scalar & color parameters (VRayMtl + PhysicalMaterial + Standard)
        if cls_name == "VRayMtl":
            data.diffuse_color = _color_to_rgb(_safe_getattr(max_mat, "Diffuse"))
            data.reflection_color = _color_to_rgb(_safe_getattr(max_mat, "Reflection"), (0.0, 0.0, 0.0))
            data.reflection_glossiness = float(_safe_getattr(max_mat, "reflection_glossiness", 1.0))
            data.use_roughness = bool(_safe_getattr(max_mat, "brdf_useRoughness", False))
            if data.use_roughness:
                # In V-Ray 5+/7 "Use roughness" mode, reflection_glossiness stores roughness directly
                # (0.0 = mirror, 1.0 = matte). Raw value is also preserved in raw_params for auditing.
                data.roughness = data.reflection_glossiness
            data.metalness = float(_safe_getattr(max_mat, "reflection_metalness", 0.0))
            data.fresnel_reflections = bool(_safe_getattr(max_mat, "reflection_fresnel", True))
            data.fresnel_ior = float(_safe_getattr(max_mat, "reflection_ior", 1.6))
            data.refraction_color = _color_to_rgb(_safe_getattr(max_mat, "Refraction"), (0.0, 0.0, 0.0))
            data.refraction_glossiness = float(_safe_getattr(max_mat, "refraction_glossiness", 1.0))
            data.refraction_ior = float(_safe_getattr(max_mat, "refraction_ior", 1.52))
            data.emission_color = _color_to_rgb(_safe_getattr(max_mat, "selfIllumination"), (0.0, 0.0, 0.0))
            data.emission_multiplier = float(_safe_getattr(max_mat, "selfIllumination_multiplier", 1.0))
            data.clearcoat_amount = float(_safe_getattr(max_mat, "coat_amount", 0.0))
            data.clearcoat_glossiness = float(_safe_getattr(max_mat, "coat_glossiness", 1.0))
            data.anisotropy = float(_safe_getattr(max_mat, "anisotropy", 0.0))
            data.anisotropy_rotation = float(_safe_getattr(max_mat, "anisotropy_rotation", 0.0))
            data.bump_amount = float(_safe_getattr(max_mat, "texmap_bump_multiplier", 30.0)) / 100.0
            # Extract V-Ray texture slots recursively (including indirect graphs)
            slot_props = [
                ("diffuse", "texmap_diffuse"),
                ("reflection", "texmap_reflection"),
                ("glossiness", "texmap_reflectionGlossiness"),
                ("metalness", "texmap_metalness"),
                ("refraction", "texmap_refraction"),
                ("opacity", "texmap_opacity"),
                ("bump", "texmap_bump"),
                ("emission", "texmap_self_illumination"),
                ("clearcoat", "texmap_coat_amount"),
                ("clearcoat_roughness", "texmap_coat_glossiness"),
                ("displacement", "texmap_displacement"),
                ("anisotropy", "texmap_anisotropy"),
            ]
            for slot_name, prop_name in slot_props:
                texmap = _safe_getattr(max_mat, prop_name)
                if texmap is not None:
                    self._collect_texmap_recursive(
                        texmap, slot_name, data.textures, chain=[], mat_data=data
                    )
            data.raw_params = {
                "class": cls_name,
                "brdf_useRoughness": data.use_roughness,
                "reflection_glossiness": data.reflection_glossiness,
                "reflection_metalness": data.metalness,
                "reflection_ior": data.fresnel_ior,
                "reflection_fresnel": data.fresnel_reflections,
                "refraction_ior": data.refraction_ior,
                "refraction_glossiness": data.refraction_glossiness,
                "coat_amount": data.clearcoat_amount,
                "coat_glossiness": data.clearcoat_glossiness,
            }
        elif cls_name == "VRayLightMtl":
            data.emission_color = _color_to_rgb(_safe_getattr(max_mat, "color"), (1.0, 1.0, 1.0))
            data.emission_multiplier = float(_safe_getattr(max_mat, "multiplier", 1.0))
            texmap = _safe_getattr(max_mat, "texmap")
            if texmap is not None:
                self._collect_texmap_recursive(texmap, "emission", data.textures, chain=[], mat_data=data)
        elif cls_name == "PhysicalMaterial":
            data.diffuse_color = _color_to_rgb(_safe_getattr(max_mat, "base_color"))
            data.metalness = float(_safe_getattr(max_mat, "metalness", 0.0))
            data.roughness = float(_safe_getattr(max_mat, "roughness", 0.5))
            data.use_roughness = True
            data.refraction_ior = float(_safe_getattr(max_mat, "trans_ior", 1.52))
            data.opacity = 1.0 - float(_safe_getattr(max_mat, "transparency", 0.0))
            for slot_name, prop_name in [
                ("diffuse", "base_color_map"),
                ("roughness", "roughness_map"),
                ("metalness", "metalness_map"),
                ("bump", "bump_map"),
                ("emission", "emit_color_map"),
                ("opacity", "transparency_map"),
            ]:
                texmap = _safe_getattr(max_mat, prop_name)
                if texmap is not None:
                    self._collect_texmap_recursive(texmap, slot_name, data.textures, chain=[], mat_data=data)
        else:
            # Generic Standard / legacy fallback
            data.diffuse_color = _color_to_rgb(_safe_getattr(max_mat, "diffuse"))
            data.opacity = float(_safe_getattr(max_mat, "opacity", 100.0)) / 100.0
            diff_map = _safe_getattr(max_mat, "diffuseMap")
            if diff_map is not None:
                self._collect_texmap_recursive(diff_map, "diffuse", data.textures, chain=[], mat_data=data)
            bump_map = _safe_getattr(max_mat, "bumpMap")
            if bump_map is not None:
                self._collect_texmap_recursive(bump_map, "bump", data.textures, chain=[], mat_data=data)

        return mat_id

    def _collect_texmap_recursive(
        self,
        texmap: Any,
        slot: str,
        out_list: List[TextureRef],
        chain: List[str],
        depth: int = 0,
        mat_data: Optional[MaterialData] = None,
        flip_green: bool = False,
    ) -> None:
        if texmap is None or depth > 8:
            return
        rt = self.rt
        cls_name = str(rt.classOf(texmap))
        is_indirect = len(chain) > 0

        # VRayColor: extract its solid RGB directly instead of silently dropping it.
        if cls_name == "VRayColor":
            raw_col = _safe_getattr(texmap, "color") or _safe_getattr(texmap, "rgb")
            rgb = _color_to_rgb(raw_col, (0.7, 0.7, 0.7))
            if mat_data is not None and not is_indirect:
                slot_low = slot.lower()
                if slot_low in ("diffuse", "base_color", "albedo"):
                    mat_data.diffuse_color = rgb
                elif slot_low in ("reflection", "specular"):
                    mat_data.reflection_color = rgb
                elif slot_low in ("refraction",):
                    mat_data.refraction_color = rgb
                elif slot_low in ("emission", "self_illumination"):
                    mat_data.emission_color = rgb
                self._issues.append(
                    ExportIssue(
                        code="VRAY_COLOR_FLATTENED",
                        severity=IssueSeverity.INFO,
                        message=(
                            f"Nodo VRayColor en slot '{slot}' del material '{mat_data.name}' "
                            f"convertido a color sólido RGB ({rgb[0]:.2f}, {rgb[1]:.2f}, {rgb[2]:.2f})."
                        ),
                        material_name=mat_data.name,
                    )
                )
            elif mat_data is not None:
                self._issues.append(
                    ExportIssue(
                        code="VRAY_COLOR_NESTED_NOTE",
                        severity=IssueSeverity.INFO,
                        message=(
                            f"Nodo VRayColor anidado ({' > '.join(chain)}) en slot '{slot}' del "
                            f"material '{mat_data.name}' no puede aplanarse automáticamente; revise en Rhino."
                        ),
                        material_name=mat_data.name,
                    )
                )
            return

        if cls_name in ("Bitmaptexture", "VRayBitmap", "VRayHDRI"):
            filename = str(
                _safe_getattr(texmap, "filename", "")
                or _safe_getattr(texmap, "HDRIMapName", "")
                or ""
            )
            coords = _safe_getattr(texmap, "coords")
            u_tile = float(_safe_getattr(coords, "U_Tiling", 1.0)) if coords else 1.0
            v_tile = float(_safe_getattr(coords, "V_Tiling", 1.0)) if coords else 1.0
            u_off = float(_safe_getattr(coords, "U_Offset", 0.0)) if coords else 0.0
            v_off = float(_safe_getattr(coords, "V_Offset", 0.0)) if coords else 0.0
            w_ang = float(_safe_getattr(coords, "W_Angle", 0.0)) if coords else 0.0
            map_channel = int(_safe_getattr(coords, "mapChannel", 1) or 1) if coords else 1

            extra: Dict[str, Any] = {}
            if flip_green:
                extra["flip_green"] = True
            if map_channel != 1:
                extra["map_channel"] = map_channel
                self._issues.append(
                    ExportIssue(
                        code="UV_CHANNEL_NON_PRIMARY_WARNING",
                        severity=IssueSeverity.WARNING,
                        message=(
                            f"La textura '{filename}' en slot '{slot}'"
                            + (f" del material '{mat_data.name}'" if mat_data else "")
                            + f" usa Map Channel {map_channel}. Actualmente Max2Rhino exporta solo el canal UV 1."
                        ),
                        material_name=mat_data.name if mat_data else None,
                        asset_path=filename,
                    )
                )

            out_list.append(
                TextureRef(
                    slot=slot,
                    source_path=filename,
                    is_indirect=is_indirect,
                    indirect_chain=list(chain),
                    repeat_uv=(u_tile, v_tile),
                    offset_uv=(u_off, v_off),
                    rotation_rad=math.radians(w_ang),
                    is_normal_map=any("normal" in c.lower() for c in chain),
                    extra=extra,
                )
            )
            return

        if cls_name in _PROCEDURAL_MAP_CLASSES:
            out_list.append(
                TextureRef(
                    slot=slot,
                    is_procedural=True,
                    procedural_type=cls_name,
                    is_indirect=is_indirect,
                    indirect_chain=list(chain),
                )
            )
            # Still inspect sub-maps inside e.g. VRayTriplanarTex or Falloff for indirect bitmaps
            for sub_prop in ("texture_map_x", "map1", "map2", "color1", "color2", "occluded_color", "unoccluded_color"):
                sub = _safe_getattr(texmap, sub_prop)
                if sub is not None and str(rt.superClassOf(sub)) == "textureMap":
                    self._collect_texmap_recursive(
                        sub, slot, out_list, chain + [cls_name], depth + 1, mat_data=mat_data, flip_green=flip_green
                    )
            return

        # Propagate flip_green from VRayNormalMap / Normal_Bump down to nested bitmap
        node_flip_green = flip_green or bool(_safe_getattr(texmap, "flip_green", False)) or bool(
            _safe_getattr(texmap, "flipgreen", False)
        )

        # Wrapper / composite maps (ColorCorrection, VRayNormalMap, Composite, Mix, etc.)
        new_chain = chain + [cls_name]
        found_sub = False
        for prop in (
            "map",
            "normal_map",
            "bump_map",
            "additional_bump",
            "map1",
            "map2",
            "mask",
            "sourceA",
            "sourceB",
        ):
            sub = _safe_getattr(texmap, prop)
            if sub is not None and str(rt.superClassOf(sub)) == "textureMap":
                found_sub = True
                target_slot = "normal" if prop == "normal_map" else slot
                self._collect_texmap_recursive(
                    sub,
                    target_slot,
                    out_list,
                    new_chain,
                    depth + 1,
                    mat_data=mat_data,
                    flip_green=node_flip_green if prop == "normal_map" else flip_green,
                )

        map_list = _safe_getattr(texmap, "mapList")
        if map_list:
            for sub in map_list:
                if sub is not None and str(rt.superClassOf(sub)) == "textureMap":
                    found_sub = True
                    self._collect_texmap_recursive(
                        sub, slot, out_list, new_chain, depth + 1, mat_data=mat_data, flip_green=flip_green
                    )

        if not found_sub and cls_name not in _WRAPPER_MAP_CLASSES:
            out_list.append(
                TextureRef(
                    slot=slot,
                    is_procedural=True,
                    procedural_type=cls_name,
                    is_indirect=is_indirect,
                    indirect_chain=list(chain),
                )
            )

    def _extract_light_node(self, node: Any, cls_name: str) -> Optional[LightData]:
        rt = self.rt
        handle = int(rt.getHandleByAnim(node))
        pos = node.position
        fwd = -node.transform.row3
        layer_name = str(node.layer.name) if _safe_getattr(node, "layer") is not None else "0"
        light_type = "point"
        if cls_name == "VRayLight":
            t = int(_safe_getattr(node, "type", 0))
            light_type = {0: "rect", 1: "dome", 2: "sphere", 3: "mesh", 4: "disc"}.get(t, "rect")
        elif cls_name == "VRaySun":
            light_type = "directional"
        elif cls_name == "VRayIES":
            light_type = "ies"
        elif "spot" in cls_name.lower():
            light_type = "spot"
        elif "dir" in cls_name.lower():
            light_type = "directional"

        ies_path = str(_safe_getattr(node, "ies_file", "") or "") or None
        dome_path = None
        if light_type == "dome":
            texmap = _safe_getattr(node, "texmap")
            if texmap is not None:
                dome_path = str(_safe_getattr(texmap, "filename", "") or _safe_getattr(texmap, "HDRIMapName", "") or "") or None

        return LightData(
            id=f"light_{handle}",
            name=str(node.name),
            source_class=cls_name,
            light_type=light_type,
            position=(float(pos.x), float(pos.y), float(pos.z)),
            direction=(float(fwd.x), float(fwd.y), float(fwd.z)),
            color=_color_to_rgb(_safe_getattr(node, "color"), (1.0, 1.0, 1.0)),
            intensity=float(_safe_getattr(node, "multiplier", 1.0)),
            width=float(_safe_getattr(node, "size0", 0.0) or 0.0),
            length=float(_safe_getattr(node, "size1", 0.0) or 0.0),
            radius=float(_safe_getattr(node, "size0", 0.0) or 0.0),
            spot_angle_deg=float(_safe_getattr(node, "falloff", 45.0) or 45.0),
            hotspot_deg=float(_safe_getattr(node, "hotspot", 30.0) or 30.0),
            enabled=bool(_safe_getattr(node, "on", True)),
            ies_path=ies_path,
            dome_texture_path=dome_path,
            layer_id=self._find_layer_id_by_name(layer_name),
        )

    def _extract_camera_node(self, node: Any, cls_name: str) -> Optional[CameraData]:
        rt = self.rt
        handle = int(rt.getHandleByAnim(node))
        pos = node.position
        target_node = _safe_getattr(node, "target")
        if target_node is not None:
            tpos = target_node.position
            target = (float(tpos.x), float(tpos.y), float(tpos.z))
        else:
            fwd = -node.transform.row3
            target = (float(pos.x + fwd.x * 1000.0), float(pos.y + fwd.y * 1000.0), float(pos.z + fwd.z * 1000.0))
        up_vec = node.transform.row2
        fov = _safe_getattr(node, "fov")
        fov_deg = float(fov) if fov is not None else None
        # Derive 35mm focal length from horizontal FOV when lens not exposed directly
        lens = _safe_getattr(node, "focal_length")
        if lens is None and fov_deg is not None and 0.1 < fov_deg < 179.0:
            lens = 18.0 / math.tan(math.radians(fov_deg) / 2.0)
        return CameraData(
            id=f"cam_{handle}",
            name=str(node.name),
            source_class=cls_name,
            position=(float(pos.x), float(pos.y), float(pos.z)),
            target=target,
            up=(float(up_vec.x), float(up_vec.y), float(up_vec.z)),
            lens_mm=float(lens or 35.0),
            fov_deg=fov_deg,
            is_orthographic=bool(_safe_getattr(node, "orthoProjection", False)),
            f_stop=_safe_getattr(node, "f_number"),
            iso=_safe_getattr(node, "ISO"),
            shutter_speed=_safe_getattr(node, "shutter_speed"),
        )
