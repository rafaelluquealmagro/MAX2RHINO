"""Optional Pillow-based inversion of V-Ray glossiness maps into PBR roughness maps.

Guarantees:
- Never modifies or overwrites the original glossiness bitmap.
- Generates `<stem>_roughness.png` inside `<export_dir>/Textures/` exclusively for
  the native Rhino PBR scene (`<Name>.3dm`).
- The `_VRAY.3dm` and `.vrmat` outputs continue referencing the untouched original
  glossiness texture.
- If Pillow is not installed (e.g. a bare 3ds Max Python install), gracefully returns
  `None` so the caller logs the standard inversion warning instead of failing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def invert_glossiness_to_roughness(
    source_path: str | Path,
    textures_dir: str | Path,
    output_stem: Optional[str] = None,
) -> Optional[Path]:
    """Create an inverted grayscale roughness PNG (`1 - glossiness`) in `textures_dir`.

    Returns the output `Path`, or `None` if Pillow is unavailable or inversion fails.
    """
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
    out_path = out_dir / f"{stem}_roughness.png"
    if out_path.is_file():
        return out_path

    try:
        with Image.open(src) as img:
            gray = img.convert("L")
            inverted = ImageOps.invert(gray)
            inverted.save(out_path, format="PNG")
        return out_path
    except Exception:
        return None
