"""Optional Pillow-based DirectX -> OpenGL normal map green-channel flip.

Guarantees:
- Never modifies or overwrites the original normal map bitmap.
- Generates `<stem>_opengl.png` inside `<export_dir>/Textures/` exclusively for
  the native Rhino PBR scene (`<Name>.3dm`).
- The `_VRAY.3dm` and `.vrmat` outputs continue referencing the untouched original
  normal map.
- Gracefully returns `None` if Pillow is not installed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def flip_normal_green_channel(
    source_path: str | Path,
    textures_dir: str | Path,
    output_stem: Optional[str] = None,
) -> Optional[Path]:
    """Create a copy of a tangent-space normal map with the green (Y) channel inverted."""
    try:
        from PIL import Image, ImageOps  # type: ignore[import-not-found]
    except ImportError:
        return None

    src = Path(source_path)
    if not src.is_file():
        return None

    out_dir = Path(textures_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = output_stem or src.stem
    out_path = out_dir / f"{stem}_opengl.png"
    if out_path.is_file():
        return out_path

    try:
        with Image.open(src) as img:
            rgb = img.convert("RGB")
            r, g, b = rgb.split()
            g_inv = ImageOps.invert(g)
            merged = Image.merge("RGB", (r, g_inv, b))
            merged.save(out_path, format="PNG")
        return out_path
    except Exception:
        return None
