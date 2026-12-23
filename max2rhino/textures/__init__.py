"""Texture packaging, deduplication, collision resolution, and relative path management."""

from .glossiness import invert_glossiness_to_roughness
from .manager import TextureManager, compute_sha256
from .normal_utils import flip_normal_green_channel

__all__ = ["TextureManager", "compute_sha256", "flip_normal_green_channel", "invert_glossiness_to_roughness"]
