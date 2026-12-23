"""Neutral intermediate representation (IR) for 3ds Max -> Rhino scene transfer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


ColorRGB = Tuple[float, float, float]  # linear or sRGB normalized 0..1
ColorRGBA = Tuple[float, float, float, float]  # 0..1
Vec2 = Tuple[float, float]
Vec3 = Tuple[float, float, float]
# Row-major 4x4 affine matrix
Matrix4x4 = Tuple[
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
]

IDENTITY_MATRIX: Matrix4x4 = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


class IssueSeverity(str, Enum):
    """Severity levels for conversion report issues."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass
class ExportIssue:
    """Single logged limitation, missing asset, procedural map, or warning."""

    code: str
    severity: IssueSeverity
    message: str
    object_name: Optional[str] = None
    material_name: Optional[str] = None
    asset_path: Optional[str] = None
    suggestion: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "object_name": self.object_name,
            "material_name": self.material_name,
            "asset_path": self.asset_path,
            "suggestion": self.suggestion,
        }


@dataclass
class TextureRef:
    """Reference to a bitmap texture (or flagged procedural map) used by a material."""

    slot: str  # diffuse, reflection, glossiness, roughness, metalness, refraction, bump, normal, opacity, emission, clearcoat, etc.
    source_path: str = ""
    relative_path: str = ""  # populated by TextureManager: e.g. "Textures/wood.png"
    is_procedural: bool = False
    procedural_type: Optional[str] = None
    is_indirect: bool = False
    indirect_chain: List[str] = field(default_factory=list)
    repeat_uv: Vec2 = (1.0, 1.0)
    offset_uv: Vec2 = (0.0, 0.0)
    rotation_rad: float = 0.0
    amount: float = 1.0
    is_normal_map: bool = False
    treat_as_linear: bool = False
    exists: bool = False
    sha256: Optional[str] = None
    collision_renamed: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MaterialData:
    """Source material extracted from 3ds Max (VRayMtl, VRayBlendMtl, MultiSub, etc.)."""

    id: str
    name: str
    source_class: str = "VRayMtl"
    diffuse_color: ColorRGB = (0.7, 0.7, 0.7)
    reflection_color: ColorRGB = (0.0, 0.0, 0.0)
    reflection_glossiness: float = 1.0
    use_roughness: bool = False  # V-Ray 5+/7 BRDF "Use roughness" mode
    roughness: Optional[float] = None
    metalness: float = 0.0
    fresnel_reflections: bool = True
    fresnel_ior: float = 1.6
    refraction_color: ColorRGB = (0.0, 0.0, 0.0)
    refraction_glossiness: float = 1.0
    refraction_ior: float = 1.52
    opacity: float = 1.0
    emission_color: ColorRGB = (0.0, 0.0, 0.0)
    emission_multiplier: float = 0.0
    clearcoat_amount: float = 0.0
    clearcoat_glossiness: float = 1.0
    anisotropy: float = 0.0
    anisotropy_rotation: float = 0.0
    subsurface: float = 0.0
    bump_amount: float = 0.3
    two_sided: bool = False
    textures: List[TextureRef] = field(default_factory=list)
    # Multi/Sub-Object support: maps 1-based Material ID -> sub-material id
    sub_materials: Dict[int, str] = field(default_factory=dict)
    # Blend/wrapper material links (e.g. VRayBlendMtl base + coat material IDs)
    nested_material_ids: List[str] = field(default_factory=list)
    # Lossless raw parameter snapshot for Rhino UserStrings / future native V-Ray upgrade
    raw_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LayerData:
    """Scene layer with optional parent layer nesting."""

    id: str
    name: str
    parent_id: Optional[str] = None
    color_rgba: Tuple[int, int, int, int] = (128, 128, 128, 255)
    visible: bool = True
    locked: bool = False


@dataclass
class GroupData:
    """Scene group (3ds Max groups can be nested)."""

    id: str
    name: str
    parent_id: Optional[str] = None


@dataclass
class MeshData:
    """Explicit polygon mesh geometry preserving original quads/triangles (never presented as NURBS)."""

    vertices: List[Vec3] = field(default_factory=list)
    # Each face has 3 vertex indices (triangle), 4 (quad), or 5+ (n-gon decomposed on write with metadata note)
    faces: List[Tuple[int, ...]] = field(default_factory=list)
    # Optional per-vertex normals (matching len(vertices))
    normals: List[Vec3] = field(default_factory=list)
    # Optional per-vertex UV channel 0 (matching len(vertices))
    uvs: List[Vec2] = field(default_factory=list)
    # Optional 1-based 3ds Max Material ID per face (matching len(faces))
    material_ids: List[int] = field(default_factory=list)
    uv_channel_count: int = 1
    # Count of 5+ vertex n-gons present in the original 3ds Max mesh
    original_ngon_count: int = 0

    @property
    def triangle_count(self) -> int:
        return sum(1 for f in self.faces if len(f) == 3)

    @property
    def quad_count(self) -> int:
        return sum(1 for f in self.faces if len(f) == 4)

    @property
    def ngon_count(self) -> int:
        return sum(1 for f in self.faces if len(f) > 4)


@dataclass
class InstanceDef:
    """Shared geometry definition for 3ds Max instanced nodes -> Rhino Block."""

    id: str
    name: str
    mesh: MeshData
    material_id: Optional[str] = None
    base_point: Vec3 = (0.0, 0.0, 0.0)
    description: str = ""


@dataclass
class ProxyRef:
    """Reference to an external V-Ray Proxy (.vrmesh or .vrscene) object."""

    file_path: str
    proxy_kind: str = "vrmesh"  # "vrmesh" | "vrscene"
    preview_bbox_min: Optional[Vec3] = None
    preview_bbox_max: Optional[Vec3] = None
    material_id: Optional[str] = None
    scale_factor: float = 1.0


@dataclass
class SceneObject:
    """Single placed node in the scene (mesh, block instance, or proxy reference)."""

    id: str
    name: str
    layer_id: Optional[str] = None
    group_ids: List[str] = field(default_factory=list)
    parent_name: Optional[str] = None
    transform: Matrix4x4 = IDENTITY_MATRIX
    material_id: Optional[str] = None
    mesh: Optional[MeshData] = None
    instance_def_id: Optional[str] = None
    proxy: Optional[ProxyRef] = None
    visible: bool = True
    cast_shadows: bool = True
    receive_shadows: bool = True
    user_metadata: Dict[str, str] = field(default_factory=dict)


@dataclass
class LightData:
    """Extracted light source (approx. mapped to Rhino Light table)."""

    id: str
    name: str
    source_class: str  # VRayLight, VRaySun, VRayIES, Targetspot, Omnilight, etc.
    light_type: str  # point, spot, directional, rect, sphere, dome, linear, ies
    position: Vec3 = (0.0, 0.0, 0.0)
    direction: Vec3 = (0.0, 0.0, -1.0)
    color: ColorRGB = (1.0, 1.0, 1.0)
    intensity: float = 1.0
    width: float = 0.0
    length: float = 0.0
    radius: float = 0.0
    spot_angle_deg: float = 45.0
    hotspot_deg: float = 30.0
    enabled: bool = True
    ies_path: Optional[str] = None
    dome_texture_path: Optional[str] = None
    layer_id: Optional[str] = None
    raw_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CameraData:
    """Extracted camera -> Rhino NamedView."""

    id: str
    name: str
    source_class: str  # VRayPhysicalCamera, Physical, Targetcamera, Freecamera
    position: Vec3 = (0.0, -1000.0, 500.0)
    target: Vec3 = (0.0, 0.0, 0.0)
    up: Vec3 = (0.0, 0.0, 1.0)
    lens_mm: float = 35.0
    fov_deg: Optional[float] = None
    is_orthographic: bool = False
    f_stop: Optional[float] = None
    iso: Optional[float] = None
    shutter_speed: Optional[float] = None
    raw_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneData:
    """Complete neutral IR snapshot of a 3ds Max scene (or selection)."""

    name: str
    source_file: str = ""
    source_units: str = "Millimeters"
    target_units: str = "Millimeters"
    selection_only: bool = False
    source_app: str = "3ds Max 2027"
    source_renderer: str = "V-Ray 7"
    layers: List[LayerData] = field(default_factory=list)
    groups: List[GroupData] = field(default_factory=list)
    materials: Dict[str, MaterialData] = field(default_factory=dict)
    instance_defs: Dict[str, InstanceDef] = field(default_factory=dict)
    objects: List[SceneObject] = field(default_factory=list)
    lights: List[LightData] = field(default_factory=list)
    cameras: List[CameraData] = field(default_factory=list)
    issues: List[ExportIssue] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class ExportCancelledError(RuntimeError):
    """Raised cleanly when the user cancels an in-progress export."""


@dataclass
class ExportOptions:
    """User-configurable export options shared by CLI, API, and Qt UI."""

    output_3dm_path: str
    selection_only: bool = False
    target_units: Optional[str] = None  # None preserves source_units
    textures_folder_name: str = "Textures"
    export_lights: bool = True
    export_cameras: bool = True
    export_proxies_as_placeholders: bool = True
    preserve_instances: bool = True
    preserve_polygons: bool = True
    split_multimaterials: bool = True
    export_dual_scenes: bool = True  # Writes <Name>.3dm (native Rhino) + <Name>_VRAY.3dm sharing root Textures/
    export_vrmat_sidecar: bool = True  # Writes <Name>.vrmat XML with relative Textures/ paths alongside _VRAY.3dm
    export_vrscene_companion: bool = False
    export_zip_bundle: bool = False  # Optional portable .zip archive containing exported files + Textures/
    write_report_files: bool = True
    rhino_version: int = 8


@dataclass
class ExportReport:
    """Structured result and diagnostics emitted after every export."""

    success: bool
    output_3dm_path: str
    textures_dir: str
    output_vray_3dm_path: Optional[str] = None
    vrmat_path: Optional[str] = None
    zip_bundle_path: Optional[str] = None
    source_file: str = ""
    source_units: str = ""
    target_units: str = ""
    selection_only: bool = False
    vrscene_companion_path: Optional[str] = None
    stats: Dict[str, Any] = field(default_factory=dict)
    copied_textures: Dict[str, str] = field(default_factory=dict)  # source -> relative
    missing_textures: List[str] = field(default_factory=list)
    procedural_maps: List[Dict[str, Any]] = field(default_factory=list)
    collisions_resolved: List[Dict[str, str]] = field(default_factory=list)
    deduplicated_textures: List[Dict[str, str]] = field(default_factory=list)
    validation: Dict[str, Any] = field(default_factory=dict)
    validation_vray: Dict[str, Any] = field(default_factory=dict)
    issues: List[ExportIssue] = field(default_factory=list)

    def add_issue(
        self,
        code: str,
        severity: IssueSeverity,
        message: str,
        object_name: Optional[str] = None,
        material_name: Optional[str] = None,
        asset_path: Optional[str] = None,
        suggestion: Optional[str] = None,
    ) -> None:
        self.issues.append(
            ExportIssue(
                code=code,
                severity=severity,
                message=message,
                object_name=object_name,
                material_name=material_name,
                asset_path=asset_path,
                suggestion=suggestion,
            )
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "output_3dm_path": self.output_3dm_path,
            "output_vray_3dm_path": self.output_vray_3dm_path,
            "vrmat_path": self.vrmat_path,
            "zip_bundle_path": self.zip_bundle_path,
            "textures_dir": self.textures_dir,
            "source_file": self.source_file,
            "source_units": self.source_units,
            "target_units": self.target_units,
            "selection_only": self.selection_only,
            "vrscene_companion_path": self.vrscene_companion_path,
            "stats": self.stats,
            "copied_textures": self.copied_textures,
            "missing_textures": self.missing_textures,
            "procedural_maps": self.procedural_maps,
            "collisions_resolved": self.collisions_resolved,
            "deduplicated_textures": self.deduplicated_textures,
            "validation": self.validation,
            "validation_vray": self.validation_vray,
            "issues": [issue.to_dict() for issue in self.issues],
        }
