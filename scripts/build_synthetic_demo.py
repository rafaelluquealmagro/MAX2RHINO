#!/usr/bin/env python3
"""Generate the synthetic 1,000 mm dual-scene Max2Rhino demo bundle:
  - <Name>.3dm       (native Rhino PBR materials)
  - <Name>_VRAY.3dm  (V-Ray variant referencing <Name>.vrmat)
  - <Name>.vrmat     (portable XML material library)
  - Textures/        (ONE shared folder in root)
  - <Name>.report.json / .report.md
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from max2rhino.core.schema import ExportOptions  # noqa: E402
from max2rhino.pipeline import ExportPipeline  # noqa: E402
from max2rhino.validation.validator import validate_dual_relocated_bundle  # noqa: E402
from tests.synthetic_scene import build_minimal_1000mm_scene  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Build synthetic 1,000 mm dual-scene Max2Rhino demo bundle.")
    parser.add_argument("--output", default=str(REPO_ROOT / "dist" / "synthetic_demo"), help="Output directory")
    parser.add_argument("--name", default="Proyecto_1000mm.3dm", help="Base native .3dm filename")
    args = parser.parse_args()

    out_dir = Path(args.output)
    out_3dm = out_dir / args.name

    with tempfile.TemporaryDirectory(prefix="max2rhino_demo_src_") as src_tmp:
        scene, _ = build_minimal_1000mm_scene(Path(src_tmp))
        report = ExportPipeline().export_from_scene_data(
            scene,
            ExportOptions(output_3dm_path=str(out_3dm)),
        )

    reloc = validate_dual_relocated_bundle(
        report.output_3dm_path,
        report.output_vray_3dm_path,
        vrmat_path=report.vrmat_path,
        expected_units="Millimeters",
    )
    print(f"Export success  : {report.success}")
    print(f"Native .3dm     : {report.output_3dm_path}")
    print(f"V-Ray _VRAY.3dm : {report.output_vray_3dm_path}")
    print(f"VRay .vrmat     : {report.vrmat_path}")
    print(f"Shared Textures : {report.textures_dir}")
    print(
        f"Dual relocation : valid={reloc['valid']}, "
        f"native_quads={reloc['native']['quads_count']}, "
        f"vray_quads={reloc['vray']['quads_count']}"
    )
    return 0 if (report.success and reloc["valid"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
