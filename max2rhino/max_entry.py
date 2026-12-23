"""Entrypoint script to launch Max2Rhino inside Autodesk 3ds Max 2027."""

from __future__ import annotations

import os
import sys


def launch() -> None:
    """Ensure repo root is importable and open the Max2Rhino exporter dialog."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)

    from max2rhino.ui.exporter_dialog import show_dialog

    show_dialog()


if __name__ == "__main__":
    launch()
