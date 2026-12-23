"""Qt compatibility shim favoring PySide6 (3ds Max 2025-2027) with PySide2 fallback."""

from __future__ import annotations

try:
    from PySide6 import QtCore, QtGui, QtWidgets  # type: ignore[import-not-found]

    QT_BINDING = "PySide6"
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore[import-not-found]

    QT_BINDING = "PySide2"

__all__ = ["QT_BINDING", "QtCore", "QtGui", "QtWidgets"]
