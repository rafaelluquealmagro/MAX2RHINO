"""Companion script to run inside Rhino 8 (with optional V-Ray 7 for Rhino).

Purpose:
- Verify an exported Max2Rhino `.3dm` + `Textures/` bundle directly inside Rhino 8.
- Inspect preserved `Max2Rhino.VRaySourceJSON` metadata on materials.
- Optionally guide/invoke the editable `File > Import` workflow for a companion `.vrscene`
  (explicitly distinct from `Import Proxy or VRScene`).

Note:
- Requires running inside Rhino 8 Python (`rhinoscriptsyntax` / `Rhino` / `scriptcontext`).
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List


def inspect_active_rhino_document() -> Dict[str, Any]:
    """Summarize active Rhino document units, objects, blocks, materials, and texture links."""
    import Rhino  # type: ignore[import-not-found]
    import scriptcontext as sc  # type: ignore[import-not-found]

    doc = sc.doc
    doc_dir = os.path.dirname(doc.Path) if doc.Path else ""
    materials_info: List[Dict[str, Any]] = []

    for mat in doc.Materials:
        if mat.IsDeleted:
            continue
        raw_json = mat.GetUserString("Max2Rhino.VRaySourceJSON")
        vray_meta = json.loads(raw_json) if raw_json else None
        bmp = mat.GetBitmapTexture()
        bmp_path = bmp.FileName if bmp else None
        materials_info.append(
            {
                "name": mat.Name,
                "is_pbr": mat.IsPhysicallyBased,
                "has_vray_metadata": vray_meta is not None,
                "bitmap_path": bmp_path,
                "bitmap_exists_relative": (
                    bool(bmp_path and doc_dir and os.path.isfile(os.path.join(doc_dir, bmp_path)))
                ),
            }
        )

    return {
        "path": doc.Path,
        "units": str(doc.ModelUnitSystem),
        "object_count": doc.Objects.Count,
        "layer_count": doc.Layers.Count,
        "block_def_count": doc.InstanceDefinitions.Count,
        "named_view_count": doc.NamedViews.Count,
        "materials": materials_info,
    }


def import_vrscene_editable(vrscene_path: str) -> bool:
    """Invoke Rhino's editable `File > Import` command on a companion `.vrscene` file.

    Uses `_-Import` (NOT `vrayProxyImport`) so geometry and materials remain editable.
    """
    import Rhino  # type: ignore[import-not-found]

    if not os.path.isfile(vrscene_path):
        raise FileNotFoundError(f"Companion .vrscene not found: {vrscene_path}")
    escaped = os.path.abspath(vrscene_path).replace('"', '\\"')
    cmd = f'_-Import "{escaped}" _Enter'
    return bool(Rhino.RhinoApp.RunScript(cmd, True))
