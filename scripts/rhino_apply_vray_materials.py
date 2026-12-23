"""Run inside Rhino 8 + V-Ray 7 on `<Name>_VRAY.3dm` to load `<Name>.vrmat` and bind materials.

This keeps `<Name>.3dm` (native Rhino PBR materials) completely untouched and upgrades
`<Name>_VRAY.3dm` inside V-Ray for Rhino using the shared root `Textures/` folder.

Steps performed:
1. Loads `<Name>.vrmat` into `vray.Scene` using `scene.LoadSettings(vrmat_path)`.
2. Matches each Rhino material carrying `Max2Rhino.VRayMatAssetUrl` against the imported
   V-Ray plugin asset URLs (consistent with `compute_vrmat_asset_urls` in `vrmat_writer.py`).
3. Logs bound, missing, or manually-required assignments transparently.

Note: Requires host verification inside Windows Rhinoceros 8 + V-Ray 7.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def apply_vrmat_library_in_rhino() -> Dict[str, object]:
    import scriptcontext as sc  # type: ignore[import-not-found]

    doc = sc.doc
    if not doc.Path:
        raise RuntimeError("Abra primero el archivo <Nombre>_VRAY.3dm guardado en disco.")

    doc_dir = os.path.dirname(doc.Path)
    vrmat_name = doc.Strings.GetValue("Max2Rhino.VRayMaterialLibrary")
    if not vrmat_name:
        base_stem = os.path.splitext(os.path.basename(doc.Path))[0]
        if base_stem.upper().endswith("_VRAY"):
            base_stem = base_stem[:-5]
        vrmat_name = base_stem + ".vrmat"

    vrmat_path = os.path.join(doc_dir, vrmat_name)
    if not os.path.isfile(vrmat_path):
        raise FileNotFoundError(f"No se encontró la biblioteca V-Ray: {vrmat_path}")

    try:
        import rhVRay as vray  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "No se pudo importar 'rhVRay'. Asegúrese de ejecutar este script dentro de Rhino 8 con V-Ray 7 instalado.\n"
            f"Alternativamente, importe '{vrmat_path}' desde V-Ray Asset Editor > Import Asset File."
        ) from exc

    # Map Rhino material index -> expected V-Ray asset URL written by Max2Rhino
    url_by_mat_index: Dict[int, str] = {}
    name_by_mat_index: Dict[int, str] = {}
    for mat in doc.Materials:
        if mat.IsDeleted:
            continue
        asset_url = mat.GetUserString("Max2Rhino.VRayMatAssetUrl")
        if asset_url:
            url_by_mat_index[mat.Index] = asset_url
            name_by_mat_index[mat.Index] = mat.Name

    scene = vray.Scene
    bound: List[str] = []
    unmatched: List[str] = []
    manual_notes: List[str] = []

    with scene.Transaction():
        scene.LoadSettings(vrmat_path)

        # Build index of available V-Ray material plugins after LoadSettings
        available_vray_mats: Dict[str, object] = {}
        for vmat in getattr(scene, "Materials", []):
            vname = getattr(vmat, "Name", None) or getattr(getattr(vmat, "_plugin_interface", None), "Name", None)
            if vname:
                available_vray_mats[str(vname)] = vmat
                if not str(vname).startswith("/"):
                    available_vray_mats[f"/{vname}"] = vmat

        for mat_idx, expected_url in url_by_mat_index.items():
            mat_name = name_by_mat_index.get(mat_idx, f"idx_{mat_idx}")
            vmat = available_vray_mats.get(expected_url) or available_vray_mats.get(expected_url.lstrip("/"))
            if vmat is None:
                unmatched.append(f"{mat_name} ({expected_url})")
                continue

            # Try assigning the V-Ray material to the Rhino document Material / objects referencing mat_idx
            assigned_any = False
            try:
                vmat_id = getattr(vmat, "Id", None) or getattr(vmat, "RhinoId", None)
                if vmat_id is not None:
                    rh_mat = doc.Materials[mat_idx]
                    rh_mat.RenderMaterialInstanceId = vmat_id
                    rh_mat.CommitChanges()
                    assigned_any = True
            except Exception as exc:
                manual_notes.append(f"{mat_name}: {exc}")

            if assigned_any:
                bound.append(f"{mat_name} -> {expected_url}")
            else:
                manual_notes.append(
                    f"{mat_name}: asset '{expected_url}' cargado en V-Ray Asset Editor; "
                    "si su versión de rhVRay no expone RenderMaterialInstanceId, asígnelo manualmente."
                )

    summary = {
        "vrmat_path": vrmat_path,
        "bound_materials": bound,
        "unmatched_materials": unmatched,
        "manual_notes": manual_notes,
    }
    print("=== Max2Rhino V-Ray Material Binding Summary ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("[Max2Rhino] Verifique las rutas relativas en V-Ray File Path Editor y guarde la escena _VRAY.3dm.")
    return summary


if __name__ == "__main__":
    apply_vrmat_library_in_rhino()
