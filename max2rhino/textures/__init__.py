"""Texture packaging, deduplication, collision resolution, and relative path management."""

from .manager import TextureManager, compute_sha256

__all__ = ["TextureManager", "compute_sha256"]
