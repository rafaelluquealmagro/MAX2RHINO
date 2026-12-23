"""Abstract interface for scene extractors producing neutral SceneData IR."""

from __future__ import annotations

from abc import ABC, abstractmethod

from max2rhino.core.schema import ExportOptions, SceneData


class SceneExtractor(ABC):
    """Extract a SceneData snapshot without mutating the source scene."""

    @abstractmethod
    def extract(self, options: ExportOptions) -> SceneData:
        """Return a complete SceneData IR representing the scene or selection."""
        raise NotImplementedError
