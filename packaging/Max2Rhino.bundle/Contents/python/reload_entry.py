"""Bundle hot-reload entrypoint executed by Max2RhinoReload macroScript in 3ds Max 2027."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _resolve_python_root() -> str:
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


def _notify_user(title: str, message: str, is_warning: bool = False) -> None:
    try:
        from max2rhino.ui.qt_compat import QtWidgets

        app = QtWidgets.QApplication.instance()
        if app is not None:
            if is_warning:
                QtWidgets.QMessageBox.warning(None, title, message)
            else:
                QtWidgets.QMessageBox.information(None, title, message)
            return
    except Exception:
        pass
    print(f"[{title}] {message}")


def main() -> None:
    root = _resolve_python_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    bundle_dir = Path(__file__).resolve().parents[2]
    os.environ["MAX2RHINO_BUNDLE_DIR"] = str(bundle_dir)

    from max2rhino.dev_reload import format_reload_summary, reload_max2rhino

    result = reload_max2rhino(bundle_dir=bundle_dir, reopen_dialog=True)
    _notify_user(
        "Reload Max2Rhino",
        format_reload_summary(result),
        is_warning=bool(result.restart_required or result.failed_modules),
    )


if __name__ == "__main__":
    main()
