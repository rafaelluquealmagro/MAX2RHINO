"""Portable `.zip` bundle packager for sharing exported `.3dm` + `Textures/` archives.

Includes ONLY the exported artifacts inside `<export_dir>`:
- `<Name>.3dm`
- `<Name>_VRAY.3dm` (if present)
- `<Name>.vrmat` (if present)
- `<Name>.report.json` / `<Name>.report.md` (if present)
- `<textures_folder_name>/**` (preserving relative folder layout)

Never includes source `.max` paths, parent directories, or unrelated files in `<export_dir>`.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import List, Optional

from max2rhino.core.schema import ExportReport


def create_portable_zip_bundle(
    report: ExportReport,
    textures_folder_name: str = "Textures",
    output_zip_path: Optional[str | Path] = None,
) -> Path:
    """Create a portable `.zip` archive from the artifacts recorded in `report`."""
    native_3dm = Path(report.output_3dm_path)
    bundle_dir = native_3dm.parent
    zip_path = Path(output_zip_path) if output_zip_path else native_3dm.with_suffix(".zip")

    candidate_files: List[Path] = [native_3dm]
    if report.output_vray_3dm_path:
        candidate_files.append(Path(report.output_vray_3dm_path))
    if report.vrmat_path:
        candidate_files.append(Path(report.vrmat_path))
    for suffix in (".report.json", ".report.md"):
        candidate_files.append(native_3dm.with_suffix(suffix))

    tex_dir = bundle_dir / textures_folder_name
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        added_arcnames = set()
        for fpath in candidate_files:
            if fpath.is_file():
                arcname = fpath.name
                if arcname not in added_arcnames:
                    zf.write(fpath, arcname=arcname)
                    added_arcnames.add(arcname)

        if tex_dir.is_dir():
            for child in sorted(tex_dir.rglob("*")):
                if child.is_file():
                    rel = child.relative_to(bundle_dir).as_posix()
                    if rel not in added_arcnames:
                        zf.write(child, arcname=rel)
                        added_arcnames.add(rel)

    return zip_path
