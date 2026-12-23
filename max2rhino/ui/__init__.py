"""3ds Max Qt UI layer (PySide6 primary for 3ds Max 2026/2027, PySide2 fallback)."""

from .exporter_dialog import Max2RhinoDialog, show_dialog

__all__ = ["Max2RhinoDialog", "show_dialog"]
