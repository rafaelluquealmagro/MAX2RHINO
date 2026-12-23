# PROJECT_MAP.md — Max2Rhino Architecture Map

## Data Flow

```text
3ds Max 2027 (pymxs, non-destructive)
        │
        ▼
max2rhino/extraction/max_extractor.py ──► SceneData (neutral IR)
   (optional: vrscene_bridge.py)               │
                                               ▼
                              max2rhino/textures/manager.py
                              (copy to Textures/, SHA-256 dedup,
                               collision rename, relative paths,
                               missing/procedural tracking)
                                               │
                                               ▼
                              max2rhino/core/material_mapper.py
                              (VRayMtl / Blend / MultiSub → PBR
                               + lossless V-Ray JSON UserString)
                                               │
                                               ▼
                              max2rhino/conversion/rhino_writer.py
                              (rhino3dm File3dm v8: mm/units,
                               nested layers, groups, meshes,
                               normals, UVs, multi-mat split,
                               block instances, lights,
                               NamedViews, UserStrings)
                                               │
                         ┌─────────────────────┴─────────────────────┐
                         ▼                                           ▼
            <dest>/<Name>.3dm + Textures/          max2rhino/validation/validator.py
                                                   + reporter.py (.report.json / .md)
```

## Directory Layout

| Path | Responsibility |
| --- | --- |
| `max2rhino/core/schema.py` | Neutral intermediate representation (`SceneData`, `SceneObject`, `MeshData`, `InstanceDef`, `MaterialData`, `TextureRef`, `LightData`, `CameraData`, `ProxyRef`, `ExportIssue`, `ExportReport`). |
| `max2rhino/core/units.py` | 3ds Max ↔ Rhino unit mapping and exact scale factors (supports `Millimeters`, `Centimeters`, `Meters`, `Inches`, `Feet`, etc.). |
| `max2rhino/core/material_mapper.py` | Translates V-Ray 7 materials (`VRayMtl`, `VRayBlendMtl`, `VRay2SidedMtl`, `VRayLightMtl`, `Multi/Sub-Object`, `PhysicalMaterial`, `Standard`) into Rhino PBR parameters + preserves full raw V-Ray parameter snapshot in `UserStrings`. |
| `max2rhino/textures/manager.py` | Copies textures to `<output>/Textures/` at original resolution, deduplicates via SHA-256, resolves name collisions deterministically, handles UDIM tile sequences, flags `.exr`/`.hdr`/`.tx`, triggers optional glossiness inversion, rewrites references to `Textures/<filename>`, tracks missing files and procedural maps. |
| `max2rhino/textures/glossiness.py` | Optional Pillow-based non-destructive inverter generating `<stem>_roughness.png` exclusively for native Rhino PBR while leaving original glossiness intact for `_VRAY.3dm`/`.vrmat`. |
| `max2rhino/extraction/base.py` | Abstract `SceneExtractor` contract. |
| `max2rhino/extraction/max_extractor.py` | Non-destructive 3ds Max 2027 `pymxs` extractor (direct `polyop` read with smoothing groups & UV seam splits for unmodified `Editable_Poly` + `snapshotAsMesh` UV-seam split & quad reconstruction, layers, nested groups, node hierarchy, instances, V-Ray shader trees, indirect textures, lights, cameras, V-Ray proxies). |
| `max2rhino/extraction/polygon_utils.py` | Pure-Python quad reconstruction (`not getEdgeVis`), UV seam vertex splitting (`expand_uv_seams`), and smoothing-group normal calculation (`compute_normals_from_smoothing_groups`). |
| `max2rhino/extraction/vrscene_bridge.py` | Optional companion V-Ray 7 `vrayExportVRScene` helper (explicitly marks `.vrscene` companion mode and keeps it distinct from editable `.3dm` and Proxy Scene references). |
| `max2rhino/conversion/rhino_writer.py` | Builds and writes editable Rhino 8 `.3dm` via `rhino3dm`, preserving quads/triangles (quad-prioritized n-gon decomposition), multi-material mesh splitting by Material ID, block definitions/instances, nested layers, groups, lights, NamedViews, canonical `VRayMatAssetUrl`, and relative texture refs. Supports `native` and `vray` modes. |
| `max2rhino/conversion/vrmat_writer.py` | Writes portable `<Name>.vrmat` XML material library (`MtlSingleBRDF` + `BRDFVRayMtl`) with relative `Textures/` paths and exports shared `compute_vrmat_asset_urls()`. |
| `max2rhino/conversion/rhino_loader.py` | Companion script for Rhino 8 + V-Ray 7 to optionally inspect metadata or import a companion `.vrscene` via the editable `File > Import` workflow. |
| `max2rhino/validation/validator.py` | Reads back exported `.3dm`, validates archive readability, units, polygon counts, instance integrity, materials, relative texture paths (no source-path leakage), and file existence on disk. Includes `validate_relocated_bundle` and `validate_dual_relocated_bundle`. |
| `max2rhino/validation/reporter.py` | Renders `ExportReport` to JSON and Markdown summaries (covering both native and `_VRAY.3dm` outputs). |
| `max2rhino/ui/qt_compat.py` | Qt compatibility layer targeting PySide6 (3ds Max 2026/2027) with PySide2 fallback. |
| `max2rhino/ui/exporter_dialog.py` | 3ds Max dialog: destination `.3dm` picker, full scene / selection radio, dual-scene / `.vrmat` / polygon checkboxes, **Vista previa** read-only pre-flight check, **Export to Rhino** and **Reload Max2Rhino** buttons, main-thread `QProgressBar`, `QSettings` persistence, and **Abrir carpeta** / **Abrir informe** actions. |
| `max2rhino/__main__.py` | CLI entrypoint (`python -m max2rhino version | validate | validate-dual`). |
| `max2rhino/pipeline.py` | `ExportPipeline` emitting `<Name>.3dm` (native), `<Name>_VRAY.3dm` (V-Ray variant), `<Name>.vrmat`, and ONE shared root `Textures/` folder. |
| `max2rhino/max_entry.py` | Entrypoint invoked inside 3ds Max 2027. |
| `max2rhino/dev_reload.py` | Safe hot-reloader for `max2rhino.*` modules with explicit restart-required detection. |
| `packaging/Max2Rhino.bundle/` | Official Autodesk ApplicationPlugins bundle for 3ds Max 2027 (`PackageContents.xml`, `Max2Rhino.mcr`, `Max2Rhino_SetupMenu.ms`, `launch_entry.py`, `reload_entry.py`). |
| `scripts/install-dev.ps1` | Windows installer deploying only `Max2Rhino.bundle` with validation, backup, rollback, and optional `-DevLink` / `-InstallDependencies`. |
| `scripts/update-dev.ps1` | Safe Windows updater requiring clean Git tree, reviewed `-TargetRef`, validation, backup, rollback, and restart notification. |
| `scripts/uninstall-dev.ps1` | Safe Windows uninstaller removing ONLY `Max2Rhino.bundle` with optional backup and `-DryRun`. |
| `scripts/Max2Rhino_Install.ms` | Optional standalone MAXScript macroscript installer for 3ds Max 2027. |
| `scripts/rhino_verify_scene.py` | Verification script to execute inside Rhino 8 on Windows. |
| `scripts/rhino_apply_vray_materials.py` | Helper script to run inside Rhino 8 + V-Ray 7 on `<Name>_VRAY.3dm` to load `<Name>.vrmat` and bind materials via `Max2Rhino.VRayMatAssetUrl`. |
| `scripts/build_synthetic_demo.py` | CLI generator producing the synthetic 1,000 mm demo bundle (`.3dm`, `_VRAY.3dm`, `.vrmat`, `Textures/`, `.report.json`, `.report.md`). |
| `scripts/build_max_test_scene.ms` | MAXScript generator creating the 1,000 mm `Editable_Poly` + V-Ray glass + instanced panel + synthetic bitmap scene inside 3ds Max 2027. |
| `.github/workflows/ci.yml` | GitHub Actions CI (Node 24 actions `checkout@v6` / `setup-python@v6`) running `pytest`, demo relocation + CLI smoke check (Ubuntu), and PowerShell parser + dry-run checks (Windows). |
| `tests/` | Automated `pytest` suite (22 tests) using synthetic in-memory/temp Pillow assets. |
| `docs/FEASIBILITY_AND_APIS.md` | Verified API capabilities and limitations across 3ds Max 2027, V-Ray 7, and Rhino 8. |
| `docs/DEV_INSTALL_WINDOWS.md` | Windows developer guide for local install, update, uninstall, rollback, and hot-reload. |
