# AGENTS.md — Max2Rhino Development Guidelines

## Scope & Product Boundary
- **Repository**: `MAX2RHINO` (MIT License)
- **Direction**: **3ds Max 2027 (with V-Ray 7) → Rhinoceros 8 (`.3dm`) ONLY**.
- **Out of scope for v0.1**: SketchUp support and reverse conversion (Rhino → 3ds Max).

## Core Architectural Principles
1. **Non-destructive export**: The source 3ds Max scene (`.max` file, asset paths, selection, active modifiers, undo history, dirty state) MUST NEVER be modified during export.
2. **No silent drops**: Missing bitmap files, unsupported procedural maps, V-Ray proxies, unsupported light/camera properties, and approximate conversions MUST be recorded in the export report (`ExportReport`).
3. **Honest geometry representation**: Export polygon meshes as Rhino `Mesh` objects—never claim or disguise a mesh as a NURBS surface.
4. **Editable `.3dm` vs. Proxy Scene**: Never confuse a V-Ray Proxy Scene (`.vrscene` render-time reference, non-editable) with an editable Rhino `.3dm` model.
5. **Portable `Textures/` bundle**:
   - Output layout: `<dir>/<Name>.3dm` + `<dir>/Textures/<files>`.
   - Deduplicate identical textures via SHA-256 hash.
   - Resolve filename collisions for different contents without overwriting.
   - Preserve original image resolution (byte-for-byte copy).
   - Reference textures via relative paths (`Textures/<filename>`) with zero leaked source absolute paths.
6. **Modular separation**:
   - `max2rhino/core/`: neutral IR schema, unit conversion, V-Ray → PBR material mapping.
   - `max2rhino/textures/`: copying, hashing, deduplication, collision resolution, relative path rewriting.
   - `max2rhino/extraction/`: 3ds Max `pymxs` extractor + optional `vrscene` bridge.
   - `max2rhino/conversion/`: `rhino3dm` `.3dm` writer + Rhino 8 companion loader.
   - `max2rhino/validation/`: post-export `.3dm` validator + relocation check + JSON/Markdown reporter.
   - `max2rhino/ui/`: PySide6 (with PySide2 fallback) 3ds Max dialog.
7. **3ds Max 2027 safety**:
   - Target Python 3.13 + `pymxs` + `PySide6`. Do NOT use deprecated `MaxPlus`.
   - Do NOT call `pymxs`/MAXScript from `QThread` worker threads (known 3ds Max 2027 `DirtyNotificationEventMonitor` crash/race).
   - Wrap MAXScript `&` output parameters with `pymxs.byref(None)` (e.g., `count, instances = rt.InstanceMgr.GetInstances(node, pymxs.byref(None))`).
8. **`rhino3dm` 9.x verified invariants**:
   - Use `File3dm.Materials.AddMaterial(mat)` (returns `int`).
   - Use `File3dm.AllGroups.AddGroup()` (returns `int`), then set `.Name`.
   - Use `Material.ToPhysicallyBased()`, `Color4f` values, and ALWAYS call `PhysicallyBased.SynchronizeLegacyMaterial()` before writing so PBR scalars and texture transforms serialize.
   - Set BOTH `Texture.FileName = "Textures/<name>"` and `Texture.FileReference = FileReference.CreateFromFullAndRelativePaths("Textures/<name>", "Textures/<name>")` (empty `fullPath` drops the texture on write in `rhino3dm 9.2.0`).
   - Filter `Attributes.IsInstanceDefinitionObject` when counting placed scene objects.

## Assets, Privacy & Security
- **Never commit or publish personal data, usernames, local paths, drive letters, emails, or machine-specific references** (e.g., personal clone directories or export folders). Always use generic placeholders (`<ruta-del-repo>`, `<carpeta-destino>`) or dynamic path detection (e.g., `$PSScriptRoot`, `getSourceFileName()`).
- Never commit client scenes, commercial textures, credentials, or third-party proprietary files.
- All automated tests use procedurally generated synthetic assets (e.g., via Pillow in temporary directories).

## Testing & Verification
- Run automated tests: `pytest -v`.
- Always clearly distinguish **verified** results (e.g., automated `rhino3dm` round-trip and relocation tests) from **pending** host verification inside 3ds Max 2027 + V-Ray 7 + Rhino 8 on Windows.
