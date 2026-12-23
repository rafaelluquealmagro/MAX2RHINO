"""Command-line utilities for Max2Rhino (validation, dual-bundle checks, version).

Examples:
    python -m max2rhino version
    python -m max2rhino validate path/to/Proyecto.3dm --units Millimeters
    python -m max2rhino validate-dual path/to/Proyecto.3dm path/to/Proyecto_VRAY.3dm --vrmat path/to/Proyecto.vrmat
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Sequence, Set

import rhino3dm as r3d

from max2rhino import __version__
from max2rhino.validation.validator import validate_3dm_bundle, validate_dual_relocated_bundle


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"Max2Rhino {__version__}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    result = validate_3dm_bundle(
        Path(args.file_3dm),
        textures_folder_name=args.textures_folder,
        expected_units=args.units,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("valid") else 1


def _check_vrmat_url_alignment(vray_path: Path, vrmat_path: Path) -> List[str]:
    """Verify every `Max2Rhino.VRayMatAssetUrl` in `_VRAY.3dm` matches an `<Asset url=...>` in `.vrmat`."""
    errors: List[str] = []
    if not vrmat_path.is_file():
        return [f".vrmat file not found: {vrmat_path}"]

    tree = ET.parse(vrmat_path)
    root = tree.getroot()
    vrmat_urls: Set[str] = {
        elem.attrib["url"]
        for elem in root.findall("Asset")
        if elem.attrib.get("type") == "material" and "url" in elem.attrib
    }

    doc = r3d.File3dm.Read(str(vray_path))
    if doc is None:
        return [f"Could not read V-Ray .3dm: {vray_path}"]

    for mat in doc.Materials:
        url = mat.GetUserString("Max2Rhino.VRayMatAssetUrl")
        if url and url not in vrmat_urls:
            errors.append(
                f"Material '{mat.Name}' references VRayMatAssetUrl='{url}' not found in '{vrmat_path.name}'"
            )
    return errors


def _cmd_validate_dual(args: argparse.Namespace) -> int:
    native_path = Path(args.native_3dm)
    vray_path = Path(args.vray_3dm)
    vrmat_path = Path(args.vrmat) if args.vrmat else None

    if args.relocate:
        dual_res = validate_dual_relocated_bundle(
            native_path,
            vray_path,
            textures_folder_name=args.textures_folder,
            vrmat_path=vrmat_path,
            expected_units=args.units,
        )
        native_res = dual_res["native"]
        vray_res = dual_res["vray"]
    else:
        native_res = validate_3dm_bundle(
            native_path,
            textures_folder_name=args.textures_folder,
            expected_units=args.units,
        )
        vray_res = validate_3dm_bundle(
            vray_path,
            textures_folder_name=args.textures_folder,
            expected_units=args.units,
        )

    pair_errors: List[str] = []
    if native_res.get("valid") and vray_res.get("valid"):
        for field_name in ("layers_count", "placed_objects_count", "quads_count", "triangles_count"):
            if native_res.get(field_name) != vray_res.get(field_name):
                pair_errors.append(
                    f"Mismatch in {field_name}: native={native_res.get(field_name)}, vray={vray_res.get(field_name)}"
                )
        if vrmat_path is not None:
            pair_errors.extend(_check_vrmat_url_alignment(vray_path, vrmat_path))

    payload = {
        "valid": bool(native_res.get("valid") and vray_res.get("valid") and not pair_errors),
        "relocated_test": bool(args.relocate),
        "native": native_res,
        "vray": vray_res,
        "pair_errors": pair_errors,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if payload["valid"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="max2rhino",
        description="Max2Rhino CLI — validación portable de paquetes .3dm y escenas duales.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ver = sub.add_parser("version", help="Muestra la versión instalada de Max2Rhino.")
    p_ver.set_defaults(func=_cmd_version)

    p_val = sub.add_parser("validate", help="Valida un archivo .3dm y su carpeta Textures/.")
    p_val.add_argument("file_3dm", help="Ruta al archivo .3dm")
    p_val.add_argument("--units", default=None, help="Unidades esperadas (p. ej. Millimeters)")
    p_val.add_argument("--textures-folder", default="Textures", help="Nombre de la subcarpeta de texturas")
    p_val.set_defaults(func=_cmd_validate)

    p_dual = sub.add_parser("validate-dual", help="Valida el par <Nombre>.3dm + <Nombre>_VRAY.3dm (+ opcional .vrmat).")
    p_dual.add_argument("native_3dm", help="Ruta a <Nombre>.3dm")
    p_dual.add_argument("vray_3dm", help="Ruta a <Nombre>_VRAY.3dm")
    p_dual.add_argument("--vrmat", default=None, help="Ruta opcional a <Nombre>.vrmat")
    p_dual.add_argument("--units", default=None, help="Unidades esperadas (p. ej. Millimeters)")
    p_dual.add_argument("--textures-folder", default="Textures", help="Nombre de la subcarpeta de texturas")
    p_dual.add_argument(
        "--relocate",
        action="store_true",
        help="Copia el paquete a una carpeta temporal aislada antes de validar.",
    )
    p_dual.set_defaults(func=_cmd_validate_dual)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
