"""Run inside Rhino 8 (`_RunPythonScript`) to verify an imported Max2Rhino `.3dm` bundle."""

from __future__ import annotations

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from max2rhino.conversion.rhino_loader import inspect_active_rhino_document  # noqa: E402


def main() -> None:
    summary = inspect_active_rhino_document()
    print("=== Max2Rhino Rhino 8 Verification ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
