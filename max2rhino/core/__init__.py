"""Core intermediate representation, unit conversion, and V-Ray material mapping."""

from .material_mapper import MappedMaterial, map_material_to_pbr
from .schema import (
    CameraData,
    ExportIssue,
    ExportOptions,
    ExportReport,
    GroupData,
    InstanceDef,
    IssueSeverity,
    LayerData,
    LightData,
    MaterialData,
    MeshData,
    ProxyRef,
    SceneData,
    SceneObject,
    TextureRef,
)
from .units import UNIT_SCALE_TO_MM, get_unit_scale_factor, to_rhino_unit_system

__all__ = [
    "CameraData",
    "ExportIssue",
    "ExportOptions",
    "ExportReport",
    "GroupData",
    "InstanceDef",
    "IssueSeverity",
    "LayerData",
    "LightData",
    "MappedMaterial",
    "MaterialData",
    "MeshData",
    "ProxyRef",
    "SceneData",
    "SceneObject",
    "TextureRef",
    "UNIT_SCALE_TO_MM",
    "get_unit_scale_factor",
    "map_material_to_pbr",
    "to_rhino_unit_system",
]
