"""Bundle launcher executed by Max2RhinoExport macroScript in 3ds Max 2027."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _resolve_python_root() -> str:
    """Resolve import root from dev_config.json (if DevLink) or bundle Contents/python."""
    py_dir = Path(__file__).resolve().parent
    contents_dir = py_dir.parent
    cfg_path = contents_dir / "dev_config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if cfg.get("source_mode") == "link" and cfg.get("repo_root"):
                repo_root = Path(cfg["repo_root"])
                if (repo_root / "max2rhino" / "__init__.py").is_file():
                    return str(repo_root)
        except Exception:
            pass
    return str(py_dir)


def main() -> None:
    root = _resolve_python_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    os.environ["MAX2RHINO_BUNDLE_DIR"] = str(Path(__file__).resolve().parents[2])

    from max2rhino.ui.exporter_dialog import show_dialog

    show_dialog()


if __name__ == "__main__":
    main()
