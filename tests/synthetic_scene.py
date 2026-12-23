"""Synthetic 1,000 mm scene builder using 100% procedurally generated Pillow assets.

No client files, commercial textures, or proprietary assets are used.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, Tuple

from PIL import Image, ImageDraw

from max2rhino.core.schema import (
    CameraData,
    GroupData,
    InstanceDef,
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


def _translation_matrix(tx: float, ty: float, tz: float, yaw_deg: float = 0.0) -> Matrix4x4:
    rad = math.radians(yaw_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (
        (c, -s, 0.0, tx),
        (s, c, 0.0, ty),
        (0.0, 0.0, 1.0, tz),
        (0.0, 0.0, 0.0, 1.0),
    )


def make_box_mesh(size_x: float = 1000.0, size_y: float = 1000.0, size_z: float = 1000.0) -> MeshData:
    """Create a closed 1,000 mm cube (default) as 6 quad faces with normals, UVs, and MatIDs."""
    # Separate vertices per face for crisp flat normals and clean [0..1] UV mapping.
    faces_spec = [
        # (v0, v1, v2, v3, normal, mat_id)
        ((0, 0, 0), (size_x, 0, 0), (size_x, size_y, 0), (0, size_y, 0), (0, 0, -1), 1),  # bottom
        ((0, 0, size_z), (size_x, 0, size_z), (size_x, size_y, size_z), (0, size_y, size_z), (0, 0, 1), 1),  # top
        ((0, 0, 0), (size_x, 0, 0), (size_x, 0, size_z), (0, 0, size_z), (0, -1, 0), 2),  # front
        ((size_x, 0, 0), (size_x, size_y, 0), (size_x, size_y, size_z), (size_x, 0, size_z), (1, 0, 0), 2),  # right
        ((size_x, size_y, 0), (0, size_y, 0), (0, size_y, size_z), (size_x, size_y, size_z), (0, 1, 0), 2),  # back
        ((0, size_y, 0), (0, 0, 0), (0, 0, size_z), (0, size_y, size_z), (-1, 0, 0), 2),  # left
    ]
    verts = []
    norms = []
    uvs = []
    faces = []
    mat_ids = []
    for v0, v1, v2, v3, n, mid in faces_spec:
        base = len(verts)
        verts.extend([v0, v1, v2, v3])
        norms.extend([n, n, n, n])
        uvs.extend([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])
        faces.append((base, base + 1, base + 2, base + 3))
        mat_ids.append(mid)
    return MeshData(vertices=verts, faces=faces, normals=norms, uvs=uvs, material_ids=mat_ids, uv_channel_count=1)


def generate_synthetic_textures(asset_root: Path) -> Dict[str, Path]:
    """Generate small deterministic PNG textures (no external downloads/assets)."""
    dir_a = asset_root / "source_a"
    dir_b = asset_root / "source_b"
    dir_dup = asset_root / "source_dup"
    for d in (dir_a, dir_b, dir_dup):
        d.mkdir(parents=True, exist_ok=True)

    # Primary bitmap texture (256x256 checkerboard + stripe)
    checker_path = dir_a / "albedo.png"
    img = Image.new("RGB", (256, 256), (180, 145, 110))
    draw = ImageDraw.Draw(img)
    for y in range(0, 256, 32):
        for x in range(0, 256, 32):
            if ((x // 32) + (y // 32)) % 2 == 0:
                draw.rectangle([x, y, x + 31, y + 31], fill=(120, 88, 60))
    img.save(checker_path)

    # Exact byte-for-byte duplicate of albedo.png in another folder (tests SHA-256 deduplication)
    dup_path = dir_dup / "albedo_copy.png"
    dup_path.write_bytes(checker_path.read_bytes())

    # DIFFERENT image with the SAME filename `albedo.png` (tests collision resolution without overwrite)
    collision_path = dir_b / "albedo.png"
    img2 = Image.new("RGB", (128, 128), (40, 110, 190))
    draw2 = ImageDraw.Draw(img2)
    draw2.line([(0, 0), (127, 127)], fill=(230, 240, 255), width=8)
    img2.save(collision_path)

    # Synthetic tangent-space normal map (flat blue + central bump square)
    normal_path = dir_a / "panel_normal.png"
    nimg = Image.new("RGB", (128, 128), (128, 128, 255))
    ndraw = ImageDraw.Draw(nimg)
    ndraw.rectangle([40, 40, 88, 88], fill=(160, 128, 245))
    nimg.save(normal_path)

    # Synthetic roughness map
    rough_path = dir_a / "panel_roughness.png"
    rimg = Image.new("L", (128, 128), 96)
    rdraw = ImageDraw.Draw(rimg)
    rdraw.rectangle([0, 0, 63, 63], fill=180)
    rimg.save(rough_path)

    return {
        "albedo": checker_path,
        "albedo_duplicate": dup_path,
        "albedo_collision": collision_path,
        "normal": normal_path,
        "roughness": rough_path,
        "missing": asset_root / "does_not_exist" / "missing_wall.png",
    }


def build_minimal_1000mm_scene(asset_root: Path) -> Tuple[SceneData, Dict[str, Path]]:
    """Phase 1 core synthetic test scene:
    - 1,000 mm units
    - 2 repeated/instanced objects (sharing one InstanceDef)
    - 1 bitmap texture
    - 1 V-Ray glass material
    """
    textures = generate_synthetic_textures(asset_root)

    layers = [
        LayerData(id="lay_arch", name="Architecture", color_rgba=(180, 180, 180, 255)),
        LayerData(id="lay_glazing", name="Glazing", parent_id="lay_arch", color_rgba=(120, 200, 240, 255)),
        LayerData(id="lay_panels", name="Panels", parent_id="lay_arch", color_rgba=(210, 160, 90, 255)),
    ]
    groups = [
        GroupData(id="grp_panels", name="RepeatedPanels"),
    ]
    materials = {
        "mat_wood": MaterialData(
            id="mat_wood",
            name="VRay_WoodBitmap",
            source_class="VRayMtl",
            diffuse_color=(0.7, 0.55, 0.4),
            reflection_color=(0.25, 0.25, 0.25),
            reflection_glossiness=0.72,
            fresnel_ior=1.52,
            textures=[
                TextureRef(
                    slot="diffuse",
                    source_path=str(textures["albedo"]),
                    repeat_uv=(2.0, 2.0),
                )
            ],
        ),
        "mat_glass": MaterialData(
            id="mat_glass",
            name="VRay_ClearGlass",
            source_class="VRayMtl",
            diffuse_color=(0.95, 0.99, 1.0),
            reflection_color=(0.9, 0.9, 0.9),
            reflection_glossiness=0.98,
            refraction_color=(0.95, 0.98, 1.0),
            refraction_glossiness=0.99,
            refraction_ior=1.52,
            fresnel_ior=1.52,
            opacity=1.0,
        ),
    }

    unit_box = make_box_mesh(1000.0, 1000.0, 1000.0)
    instance_defs = {
        "idef_panel": InstanceDef(
            id="idef_panel",
            name="Panel_1000mm_Def",
            mesh=make_box_mesh(1000.0, 200.0, 1000.0),
            material_id="mat_wood",
            description="Synthetic 1000mm repeated panel",
        )
    }
    objects = [
        SceneObject(
            id="obj_glass_cube",
            name="GlassCube_1000mm",
            layer_id="lay_glazing",
            parent_name="Root_Assembly",
            transform=_translation_matrix(0.0, 0.0, 0.0),
            material_id="mat_glass",
            mesh=unit_box,
        ),
        SceneObject(
            id="obj_panel_a",
            name="Panel_Repeated_A",
            layer_id="lay_panels",
            group_ids=["grp_panels"],
            parent_name="Root_Assembly",
            transform=_translation_matrix(1500.0, 0.0, 0.0),
            instance_def_id="idef_panel",
        ),
        SceneObject(
            id="obj_panel_b",
            name="Panel_Repeated_B",
            layer_id="lay_panels",
            group_ids=["grp_panels"],
            parent_name="Root_Assembly",
            transform=_translation_matrix(3000.0, 500.0, 0.0, yaw_deg=45.0),
            instance_def_id="idef_panel",
        ),
    ]
    cameras = [
        CameraData(
            id="cam_main",
            name="Cam_Synthetic_Main",
            source_class="VRayPhysicalCamera",
            position=(5000.0, -4500.0, 2800.0),
            target=(1500.0, 250.0, 500.0),
            lens_mm=35.0,
            f_stop=8.0,
            iso=100.0,
            shutter_speed=125.0,
        )
    ]

    scene = SceneData(
        name="Max2Rhino_Synthetic_1000mm",
        source_file=str(asset_root / "synthetic_1000mm.max"),
        source_units="Millimeters",
        target_units="Millimeters",
        layers=layers,
        groups=groups,
        materials=materials,
        instance_defs=instance_defs,
        objects=objects,
        cameras=cameras,
    )
    return scene, textures


def build_comprehensive_scene(asset_root: Path) -> Tuple[SceneData, Dict[str, Path]]:
    """Extended synthetic scene exercising materials, multi-mat split, collisions, missing & procedural maps, lights, cameras, and proxies."""
    scene, textures = build_minimal_1000mm_scene(asset_root)
    scene.name = "Max2Rhino_Synthetic_Full"

    # Mirror
    scene.materials["mat_mirror"] = MaterialData(
        id="mat_mirror",
        name="VRay_Mirror",
        source_class="VRayMtl",
        reflection_color=(0.98, 0.98, 0.98),
        reflection_glossiness=1.0,
        fresnel_reflections=False,
    )
    # Brushed Metal with normal + roughness + indirect ColorCorrection wrapper
    scene.materials["mat_metal"] = MaterialData(
        id="mat_metal",
        name="VRay_BrushedMetal",
        source_class="VRayMtl",
        diffuse_color=(0.8, 0.72, 0.55),
        reflection_color=(0.92, 0.85, 0.68),
        metalness=1.0,
        use_roughness=True,
        roughness=0.28,
        textures=[
            TextureRef(
                slot="diffuse",
                source_path=str(textures["albedo_duplicate"]),  # identical SHA-256 -> deduplicate!
                is_indirect=True,
                indirect_chain=["ColorCorrection"],
            ),
            TextureRef(
                slot="normal",
                source_path=str(textures["normal"]),
                is_indirect=True,
                indirect_chain=["VRayNormalMap"],
                is_normal_map=True,
            ),
            TextureRef(
                slot="roughness",
                source_path=str(textures["roughness"]),
            ),
        ],
    )
    # Collision + missing + procedural material
    scene.materials["mat_collision"] = MaterialData(
        id="mat_collision",
        name="VRay_BluePanel_Collision",
        source_class="VRayMtl",
        textures=[
            TextureRef(slot="diffuse", source_path=str(textures["albedo_collision"])),  # same name `albedo.png`, different bytes!
            TextureRef(slot="bump", source_path=str(textures["missing"])),  # missing file -> ERROR logged
            TextureRef(slot="ao", is_procedural=True, procedural_type="VRayDirt"),  # procedural -> WARNING logged
        ],
    )
    # Multi/Sub-Object material assigning ID 1 -> wood, ID 2 -> collision blue panel
    scene.materials["mat_multi"] = MaterialData(
        id="mat_multi",
        name="MultiSub_Wall",
        source_class="Multimaterial",
        sub_materials={1: "mat_wood", 2: "mat_collision"},
    )
    # Add Multi/Sub-Object mesh + proxy + lights
    scene.objects.append(
        SceneObject(
            id="obj_multimat",
            name="MultiMatBox_1000mm",
            layer_id="lay_arch",
            transform=_translation_matrix(-1800.0, 0.0, 0.0),
            material_id="mat_multi",
            mesh=make_box_mesh(1000.0, 1000.0, 1000.0),
        )
    )
    scene.objects.append(
        SceneObject(
            id="obj_mirror",
            name="MirrorPanel",
            layer_id="lay_glazing",
            transform=_translation_matrix(0.0, 1800.0, 0.0),
            material_id="mat_mirror",
            mesh=make_box_mesh(1000.0, 50.0, 1000.0),
        )
    )
    scene.objects.append(
        SceneObject(
            id="obj_metal",
            name="MetalBlock",
            layer_id="lay_arch",
            transform=_translation_matrix(1500.0, 1800.0, 0.0),
            material_id="mat_metal",
            mesh=make_box_mesh(600.0, 600.0, 600.0),
        )
    )
    scene.objects.append(
        SceneObject(
            id="obj_proxy",
            name="Proxy_Tree_Placeholder",
            layer_id="lay_arch",
            transform=_translation_matrix(-3500.0, 1000.0, 0.0),
            proxy=ProxyRef(
                file_path=str(asset_root / "synthetic_tree.vrmesh"),
                proxy_kind="vrmesh",
                preview_bbox_min=(-400.0, -400.0, 0.0),
                preview_bbox_max=(400.0, 400.0, 2200.0),
            ),
        )
    )
    scene.lights.extend(
        [
            LightData(
                id="lt_spot",
                name="Spot_Key",
                source_class="Targetspot",
                light_type="spot",
                position=(2000.0, -2000.0, 3500.0),
                direction=(-0.5, 0.5, -0.7),
                spot_angle_deg=55.0,
                hotspot_deg=30.0,
                intensity=1.5,
            ),
            LightData(
                id="lt_rect",
                name="VRayRect_Fill",
                source_class="VRayLight",
                light_type="rect",
                position=(-2000.0, -1500.0, 2000.0),
                width=1200.0,
                length=800.0,
                intensity=2.0,
            ),
            LightData(
                id="lt_dome",
                name="VRayDome_Env",
                source_class="VRayLight",
                light_type="dome",
                position=(0.0, 0.0, 4000.0),
                dome_texture_path=str(textures["albedo"]),
            ),
        ]
    )
    return scene, textures
