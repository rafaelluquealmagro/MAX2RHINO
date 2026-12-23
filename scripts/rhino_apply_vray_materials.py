"""Run inside Rhino 8 + V-Ray 7 on `<Name>_VRAY.3dm` to apply native V-Ray materials from `<Name>.vrmat`.

This keeps `<Name>.3dm` (native Rhino PBR materials) completely untouched and upgrades
`<Name>_VRAY.3dm` inside V-Ray for Rhino using the shared root `Textures/` folder.

Note: Requires host verification inside Windows Rhinoceros 8 + V-Ray 7.
"""

from __future__ import annotations

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def apply_vrmat_library_in_rhino() -> None:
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

    scene = vray.Scene
    with scene.Transaction():
        scene.LoadSettings(vrmat_path)
    print(f"[Max2Rhino] Biblioteca V-Ray cargada desde: {vrmat_path}")
    print("[Max2Rhino] Verifique las rutas relativas en V-Ray File Path Editor y guarde la escena _VRAY.3dm.")


if __name__ == "__main__":
    apply_vrmat_library_in_rhino()
