"""Optional companion V-Ray 7 .vrscene export bridge.

IMPORTANT:
- A .vrscene file is NOT a Rhino .3dm file.
- In V-Ray for Rhino there are two completely different import modes:
  1. Proxy Scene (`V-Ray > Objects > Import Proxy or VRScene`): render-time reference only,
     NON-editable geometry and materials, cameras ignored.
  2. V-Ray Scene Importer (`File > Import > .vrscene`): imports as EDITABLE Rhino model
     (meshes, materials, textures, block instances in V-Ray 6/7).
- This bridge generates a non-destructive MAXScript call using officially documented
  `vrayExportVRScene` flags (`stripPaths`, `separateFiles`, `exportLights`, `exportNodes`)
  so users with V-Ray 7 installed on both sides can optionally pair Max2Rhino's editable
  `.3dm` with a native `.vrscene` companion file for complex shaders.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class VRSceneExportPlan:
    """Configuration for generating a companion `.vrscene` export command."""

    output_vrscene_path: str
    strip_paths: bool = True
    separate_files: bool = False
    export_lights: bool = True
    export_nodes: bool = True
    prefix: Optional[str] = None


def _ms_escape_path(path: str) -> str:
    """Escape Windows/POSIX path cleanly for a MAXScript string literal."""
    return str(Path(path)).replace("\\", "\\\\").replace('"', '\\"')


def build_vrscene_export_script(plan: VRSceneExportPlan) -> str:
    """Return a non-destructive MAXScript snippet invoking V-Ray's `vrayExportVRScene`.

    Uses only flags verified against official Chaos V-Ray for 3ds Max documentation.
    Does NOT modify the active `.max` scene, asset paths, or render settings.
    """
    escaped = _ms_escape_path(plan.output_vrscene_path)
    flags = [
        f"stripPaths:{str(plan.strip_paths).lower()}",
        f"separateFiles:{str(plan.separate_files).lower()}",
        f"exportLights:{str(plan.export_lights).lower()}",
        f"exportNodes:{str(plan.export_nodes).lower()}",
    ]
    if plan.prefix:
        safe_prefix = plan.prefix.replace('"', '\\"')
        flags.append(f'prefix:"{safe_prefix}"')

    lines = [
        "(",
        '    if (matchPattern (classOf renderers.current as string) pattern:"VRay*") or (getClassInstances VRayMtl).count > 0 then (',
        f'        local outPath = "{escaped}"',
        "        -- Note: vrayExportVRScene follows V-Ray GPU ActiveShade settings if applicable.",
        "        -- Does NOT alter scene geometry, asset paths, or .max save state.",
        f'        vrayExportVRScene outPath {" ".join(flags)}',
        "        true",
        "    ) else (",
        '        throw "Max2Rhino: V-Ray for 3ds Max is required to export a companion .vrscene file."',
        "    )",
        ")",
    ]
    return "\n".join(lines)


def export_vrscene_companion(
    output_3dm_path: str | Path,
    strip_paths: bool = True,
    separate_files: bool = False,
    export_lights: bool = True,
) -> Optional[str]:
    """Execute companion `.vrscene` export inside 3ds Max 2027 via `pymxs`.

    Returns the written `.vrscene` path on success, or raises RuntimeError if not inside
    3ds Max or if V-Ray is unavailable.
    """
    try:
        from pymxs import runtime as rt  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Companion .vrscene export requires running inside 3ds Max 2027 with V-Ray 7 (pymxs unavailable)."
        ) from exc

    out_path = Path(output_3dm_path).with_suffix(".vrscene")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plan = VRSceneExportPlan(
        output_vrscene_path=str(out_path),
        strip_paths=strip_paths,
        separate_files=separate_files,
        export_lights=export_lights,
    )
    script = build_vrscene_export_script(plan)
    rt.execute(script)
    if not out_path.is_file():
        raise RuntimeError(f"vrayExportVRScene finished without creating expected file: {out_path}")
    return str(out_path)
