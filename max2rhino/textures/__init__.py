"""Texture packaging, deduplication, collision resolution, and relative path management."""

from .glossiness import invert_glossiness_to_roughness
from .manager import TextureManager, compute_sha256

__all__ = ["TextureManager", "compute_sha256", "invert_glossiness_to_roughness"]
