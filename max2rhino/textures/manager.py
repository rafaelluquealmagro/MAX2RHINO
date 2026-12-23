"""Portable texture collector for Max2Rhino.

Rules:
- Copy all referenced bitmap textures (including indirect maps from nested/blend/multi-sub materials)
  into `<export_dir>/Textures/` preserving original bytes and resolution.
- Deduplicate identical files by SHA-256 content hash.
- Resolve filename collisions for different file contents without overwriting.
- Rewrite references to portable relative paths (`Textures/<filename>`).
- Record missing files and unconvertible procedural maps explicitly in ExportReport.
- Never modify source files.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from max2rhino.core.schema import (
    ExportCancelledError,
    ExportReport,
    IssueSeverity,
    MaterialData,
    SceneData,
    TextureRef,
)

from .glossiness import invert_glossiness_to_roughness
from .normal_utils import flip_normal_green_channel

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_UDIM_TOKEN_RE = re.compile(r"(<UDIM>|%04d)", re.IGNORECASE)
_UDIM_TILE_NAME_RE = re.compile(r"^(?P<prefix>.*?[._-])(?P<tile>1\d{3})(?P<ext>\.[^.]+)$")
_SPECIAL_FORMATS = {".exr", ".hdr", ".tx"}


def detect_udim_pattern(path_str: str) -> Optional[Tuple[str, str]]:
    """Return `(kind, template_name)` if `path_str` is a UDIM token or numbered tile.

    `kind` is `"token"` for `<UDIM>` / `%04d`, or `"tile"` for `_1001.` / `.1001.` etc.
    """
    name = Path(path_str).name
    if _UDIM_TOKEN_RE.search(name):
        return ("token", name)
    match = _UDIM_TILE_NAME_RE.match(name)
    if match:
        tile_num = int(match.group("tile"))
        if 1001 <= tile_num <= 1999:
            return ("tile", name)
    return None


def _find_udim_tiles(source_path: str) -> List[Path]:
    """Find all existing UDIM tile files matching a `<UDIM>`, `%04d`, or `10xx` filename."""
    src = Path(source_path)
    parent = src.parent
    if not parent.is_dir():
        return []
    name = src.name
    token_match = _UDIM_TOKEN_RE.search(name)
    if token_match:
        prefix = re.escape(name[: token_match.start()])
        suffix = re.escape(name[token_match.end() :])
        pattern = re.compile(rf"^{prefix}(1\d{{3}}){suffix}$", re.IGNORECASE)
    else:
        tile_match = _UDIM_TILE_NAME_RE.match(name)
        if not tile_match:
            return []
        prefix = re.escape(tile_match.group("prefix"))
        ext = re.escape(tile_match.group("ext"))
        pattern = re.compile(rf"^{prefix}(1\d{{3}}){ext}$", re.IGNORECASE)
    tiles = sorted(p for p in parent.iterdir() if p.is_file() and pattern.match(p.name))
    return tiles


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 digest of a file without loading it fully into memory."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _sanitize_filename(filename: str) -> str:
    stem, ext = os.path.splitext(filename)
    stem = _INVALID_CHARS_RE.sub("_", stem).strip(" .") or "texture"
    ext = _INVALID_CHARS_RE.sub("_", ext)
    return f"{stem}{ext}"


def _unique_candidate_name(
    desired_name: str,
    used_names_lower: Set[str],
    content_hash: str,
) -> Tuple[str, bool]:
    """Return a collision-free filename and whether renaming occurred."""
    sanitized = _sanitize_filename(desired_name)
    if sanitized.lower() not in used_names_lower:
        return sanitized, False
    stem, ext = os.path.splitext(sanitized)
    short_hash = content_hash[:8]
    # Try readable numeric suffix first: texture_2.png, texture_3.png, ...
    counter = 2
    while counter < 10000:
        candidate = f"{stem}_{counter}{ext}"
        if candidate.lower() not in used_names_lower:
            return candidate, True
        counter += 1
    candidate = f"{stem}_{short_hash}{ext}"
    return candidate, True


class TextureManager:
    """Collects and deduplicates textures into `<export_dir>/<folder_name>`."""

    def __init__(self, export_dir: str | Path, folder_name: str = "Textures") -> None:
        self.export_dir = Path(export_dir)
        self.folder_name = folder_name
        self.textures_dir = self.export_dir / folder_name
        # SHA-256 -> relative POSIX path ("Textures/name.png")
        self._hash_to_rel: Dict[str, str] = {}
        # Lowercase filename -> SHA-256 (case-insensitive collision safety for Windows/Rhino)
        self._name_lower_to_hash: Dict[str, str] = {}
        # Normalized absolute source path -> (relative_path, sha256)
        self._source_to_entry: Dict[str, Tuple[str, str]] = {}
        self._used_names_lower: Set[str] = set()
        self._inverted_roughness_rel: Set[str] = set()
        self._flipped_normal_rel: Set[str] = set()
        self._warned_udim_keys: Set[str] = set()
        self._warned_special_ext: Set[str] = set()

    def ensure_dir(self) -> Path:
        self.textures_dir.mkdir(parents=True, exist_ok=True)
        return self.textures_dir

    def collect_for_scene(
        self,
        scene: SceneData,
        report: ExportReport,
        *,
        progress_callback: Optional[Callable[[int, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        start_pct: int = 52,
        end_pct: int = 64,
    ) -> None:
        """Process all textures referenced directly or indirectly in the scene."""
        self.ensure_dir()

        total_items = sum(len(m.textures) for m in scene.materials.values()) + sum(
            int(bool(l.dome_texture_path)) + int(bool(l.ies_path)) for l in scene.lights
        )
        done = 0

        def _tick(label: str) -> None:
            nonlocal done
            if cancel_check is not None and cancel_check():
                raise ExportCancelledError("Exportación cancelada durante la copia de texturas.")
            done += 1
            if progress_callback is not None and total_items > 0:
                pct = start_pct + int((done / total_items) * max(1, end_pct - start_pct))
                progress_callback(min(end_pct, pct), f"Copiando textura {done}/{total_items}: {label}")

        # Walk all materials (including Multi/Sub-Object children and Blend/nested graphs)
        for mat in scene.materials.values():
            self._collect_material_textures(mat, scene.materials, report, visited=set(), tick=_tick)

        # Also collect external lighting assets (dome HDRIs, IES profiles)
        for light in scene.lights:
            if light.dome_texture_path:
                _tick(Path(light.dome_texture_path).name)
                rel = self._copy_asset(
                    source_path=light.dome_texture_path,
                    report=report,
                    material_name=None,
                    object_name=light.name,
                    asset_kind="dome_texture",
                )
                if rel:
                    light.raw_params["relative_dome_texture_path"] = rel
            if light.ies_path:
                _tick(Path(light.ies_path).name)
                rel = self._copy_asset(
                    source_path=light.ies_path,
                    report=report,
                    material_name=None,
                    object_name=light.name,
                    asset_kind="ies_profile",
                )
                if rel:
                    light.raw_params["relative_ies_path"] = rel

    def _collect_material_textures(
        self,
        mat: MaterialData,
        all_materials: Dict[str, MaterialData],
        report: ExportReport,
        visited: Set[str],
        tick: Optional[Callable[[str], None]] = None,
    ) -> None:
        if mat.id in visited:
            return
        visited.add(mat.id)

        for tex in mat.textures:
            if tick is not None:
                label = Path(tex.source_path).name if tex.source_path else (tex.procedural_type or tex.slot)
                tick(label)
            self._process_texture_ref(tex, mat.name, report, use_roughness=mat.use_roughness)

        # Follow sub-materials and nested materials so indirect textures are never missed.
        for sub_id in mat.sub_materials.values():
            sub_mat = all_materials.get(sub_id)
            if sub_mat is not None:
                self._collect_material_textures(sub_mat, all_materials, report, visited, tick=tick)
        for nested_id in mat.nested_material_ids:
            nested_mat = all_materials.get(nested_id)
            if nested_mat is not None:
                self._collect_material_textures(nested_mat, all_materials, report, visited, tick=tick)

    def _process_texture_ref(
        self,
        tex: TextureRef,
        material_name: str,
        report: ExportReport,
        *,
        use_roughness: bool = False,
    ) -> None:
        if tex.is_procedural:
            entry = {
                "material_name": material_name,
                "slot": tex.slot,
                "procedural_type": tex.procedural_type or "UnknownProcedural",
                "indirect_chain": list(tex.indirect_chain),
            }
            if entry not in report.procedural_maps:
                report.procedural_maps.append(entry)
                report.add_issue(
                    code="PROCEDURAL_MAP_UNCONVERTED",
                    severity=IssueSeverity.WARNING,
                    message=(
                        f"Mapa procedural '{tex.procedural_type or 'desconocido'}' en slot "
                        f"'{tex.slot}' del material '{material_name}' no puede copiarse como bitmap."
                    ),
                    material_name=material_name,
                    suggestion=(
                        "Convierta (bake) el mapa procedural a bitmap en 3ds Max o use el modo .vrscene "
                        "acompañante en V-Ray for Rhino."
                    ),
                )
            return

        if not tex.source_path:
            tex.exists = False
            report.add_issue(
                code="TEXTURE_EMPTY_PATH",
                severity=IssueSeverity.WARNING,
                message=f"Referencia de textura vacía en slot '{tex.slot}' del material '{material_name}'.",
                material_name=material_name,
            )
            return

        # UDIM token (<UDIM> / %04d) or multi-tile sequence (1001..1999)
        udim_info = detect_udim_pattern(tex.source_path)
        if udim_info is not None:
            udim_kind, template_name = udim_info
            tiles = _find_udim_tiles(tex.source_path)
            if udim_kind == "token" and tiles:
                copied_tiles: List[str] = []
                for tile_path in tiles:
                    tile_rel = self._copy_udim_tile(tile_path, report, material_name)
                    if tile_rel:
                        copied_tiles.append(tile_rel)
                tex.relative_path = f"{self.folder_name}/{template_name}"
                tex.exists = bool(copied_tiles)
                tex.extra["udim_tiles"] = copied_tiles
                tex.extra["is_udim"] = True
                warn_key = f"{material_name}:{template_name}"
                if warn_key not in self._warned_udim_keys:
                    self._warned_udim_keys.add(warn_key)
                    report.add_issue(
                        code="UDIM_TEXTURE_DETECTED",
                        severity=IssueSeverity.WARNING,
                        message=(
                            f"Textura UDIM '{template_name}' detectada en '{material_name}': "
                            f"se copiaron {len(copied_tiles)} tile(s) en '{self.folder_name}/'. "
                            "Verifique el soporte UDIM en el visor nativo de Rhino (V-Ray 7 lo soporta nativamente)."
                        ),
                        material_name=material_name,
                        asset_path=tex.relative_path,
                    )
                return

        rel = self._copy_asset(
            source_path=tex.source_path,
            report=report,
            material_name=material_name,
            object_name=None,
            asset_kind="texture",
            tex_ref=tex,
        )
        if rel:
            tex.relative_path = rel
            tex.exists = True

            # If a single tile (e.g. texture_1001.png) has sibling tiles, copy them all.
            if udim_info is not None and udim_info[0] == "tile":
                tiles = _find_udim_tiles(tex.source_path)
                if len(tiles) >= 2:
                    copied_tiles = []
                    for tile_path in tiles:
                        tile_rel = self._copy_udim_tile(tile_path, report, material_name)
                        if tile_rel:
                            copied_tiles.append(tile_rel)
                    tex.extra["udim_tiles"] = copied_tiles
                    tex.extra["is_udim"] = True
                    warn_key = f"{material_name}:{udim_info[1]}"
                    if warn_key not in self._warned_udim_keys:
                        self._warned_udim_keys.add(warn_key)
                        report.add_issue(
                            code="UDIM_TEXTURE_DETECTED",
                            severity=IssueSeverity.WARNING,
                            message=(
                                f"Secuencia UDIM detectada a partir de '{udim_info[1]}' en '{material_name}': "
                                f"se copiaron {len(copied_tiles)} tile(s) en '{self.folder_name}/'. "
                                "Verifique el mapeado UDIM en el visor nativo de Rhino."
                            ),
                            material_name=material_name,
                            asset_path=rel,
                        )
                    return

            # Optional glossiness -> roughness inversion for native Rhino PBR scene only.
            # The original glossiness bitmap is never modified; _VRAY.3dm and .vrmat keep it untouched.
            if (
                not use_roughness
                and tex.slot.lower() in ("glossiness", "reflection_glossiness")
                and not tex.extra.get("is_udim")
            ):
                inv_path = invert_glossiness_to_roughness(
                    source_path=tex.source_path,
                    textures_dir=self.textures_dir,
                    output_stem=Path(rel).stem,
                )
                if inv_path is not None:
                    inv_rel = f"{self.folder_name}/{inv_path.name}"
                    self._used_names_lower.add(inv_path.name.lower())
                    tex.extra["native_roughness_relative_path"] = inv_rel
                    if inv_rel not in self._inverted_roughness_rel:
                        self._inverted_roughness_rel.add(inv_rel)
                        report.add_issue(
                            code="GLOSSINESS_MAP_INVERTED_FOR_NATIVE",
                            severity=IssueSeverity.INFO,
                            message=(
                                f"Mapa de glossiness '{rel}' invertido automáticamente a '{inv_rel}' "
                                "exclusivamente para el PBR nativo (<Nombre>.3dm). "
                                "El original permanece intacto para _VRAY.3dm y .vrmat."
                            ),
                            material_name=material_name,
                            asset_path=inv_rel,
                        )

            # Optional DirectX -> OpenGL green-channel flip for native Rhino PBR scene only.
            if (
                tex.is_normal_map
                and tex.extra.get("flip_green")
                and not tex.extra.get("is_udim")
            ):
                flipped_path = flip_normal_green_channel(
                    source_path=tex.source_path,
                    textures_dir=self.textures_dir,
                    output_stem=Path(rel).stem,
                )
                if flipped_path is not None:
                    flipped_rel = f"{self.folder_name}/{flipped_path.name}"
                    self._used_names_lower.add(flipped_path.name.lower())
                    tex.extra["native_opengl_normal_relative_path"] = flipped_rel
                    if flipped_rel not in self._flipped_normal_rel:
                        self._flipped_normal_rel.add(flipped_rel)
                        report.add_issue(
                            code="NORMAL_MAP_GREEN_FLIPPED_FOR_NATIVE",
                            severity=IssueSeverity.INFO,
                            message=(
                                f"Normal map '{rel}' con flip_green convertido a '{flipped_rel}' "
                                "para el PBR nativo (<Nombre>.3dm). El original permanece intacto para _VRAY.3dm y .vrmat."
                            ),
                            material_name=material_name,
                            asset_path=flipped_rel,
                        )
        else:
            tex.exists = False

    def _copy_udim_tile(self, tile_path: Path, report: ExportReport, material_name: str) -> Optional[str]:
        """Copy a UDIM tile preserving its exact tile number filename."""
        norm_source = os.path.normpath(os.path.abspath(str(tile_path)))
        if norm_source in self._source_to_entry:
            return self._source_to_entry[norm_source][0]
        if not tile_path.is_file():
            return None
        dest_name = _sanitize_filename(tile_path.name)
        dest_path = self.textures_dir / dest_name
        digest = compute_sha256(tile_path)
        if not dest_path.is_file():
            shutil.copy2(tile_path, dest_path)
        rel_path = f"{self.folder_name}/{dest_name}"
        self._used_names_lower.add(dest_name.lower())
        self._name_lower_to_hash[dest_name.lower()] = digest
        self._hash_to_rel.setdefault(digest, rel_path)
        self._source_to_entry[norm_source] = (rel_path, digest)
        report.copied_textures[str(tile_path)] = rel_path
        self._check_special_format(tile_path, rel_path, report, material_name, None)
        return rel_path

    def _check_special_format(
        self,
        src: Path,
        rel_path: str,
        report: ExportReport,
        material_name: Optional[str],
        object_name: Optional[str],
    ) -> None:
        ext = src.suffix.lower()
        if ext not in _SPECIAL_FORMATS:
            return
        warn_key = f"{rel_path}:{ext}"
        if warn_key in self._warned_special_ext:
            return
        self._warned_special_ext.add(warn_key)
        if ext == ".tx":
            report.add_issue(
                code="SPECIAL_TEXTURE_FORMAT_NOTE",
                severity=IssueSeverity.WARNING,
                message=(
                    f"Textura mip-mapped '{rel_path}' (.tx) copiada íntegramente. "
                    "El visor nativo de Rhino no muestra archivos .tx; use V-Ray 7 o una versión PNG/TIF para viewport."
                ),
                material_name=material_name,
                object_name=object_name,
                asset_path=rel_path,
            )
        else:
            report.add_issue(
                code="SPECIAL_TEXTURE_FORMAT_NOTE",
                severity=IssueSeverity.INFO,
                message=(
                    f"Textura HDR de alto rango dinámico '{rel_path}' ({ext}) copiada sin pérdida. "
                    "Verifique el mapeo de exposición en el visor nativo de Rhino."
                ),
                material_name=material_name,
                object_name=object_name,
                asset_path=rel_path,
            )

    def _copy_asset(
        self,
        source_path: str,
        report: ExportReport,
        material_name: Optional[str],
        object_name: Optional[str],
        asset_kind: str = "texture",
        tex_ref: Optional[TextureRef] = None,
    ) -> Optional[str]:
        norm_source = os.path.normpath(os.path.abspath(source_path))
        src = Path(source_path)

        # Already processed exact source path
        if norm_source in self._source_to_entry:
            rel, digest = self._source_to_entry[norm_source]
            if tex_ref is not None:
                tex_ref.sha256 = digest
            return rel

        if not src.is_file():
            if source_path not in report.missing_textures:
                report.missing_textures.append(source_path)
            report.add_issue(
                code="TEXTURE_FILE_MISSING",
                severity=IssueSeverity.ERROR,
                message=(
                    f"Archivo de {asset_kind} faltante: '{source_path}'"
                    + (f" (material '{material_name}')." if material_name else f" (objeto '{object_name}').")
                ),
                material_name=material_name,
                object_name=object_name,
                asset_path=source_path,
                suggestion="Verifique la ruta original o relinkee el recurso con Asset Tracking en 3ds Max antes de exportar.",
            )
            return None

        digest = compute_sha256(src)
        if tex_ref is not None:
            tex_ref.sha256 = digest

        # Deduplicate identical binary content
        if digest in self._hash_to_rel:
            existing_rel = self._hash_to_rel[digest]
            self._source_to_entry[norm_source] = (existing_rel, digest)
            report.copied_textures[source_path] = existing_rel
            report.deduplicated_textures.append(
                {
                    "source_path": source_path,
                    "reused_relative_path": existing_rel,
                    "sha256": digest,
                }
            )
            report.add_issue(
                code="TEXTURE_DEDUPLICATED",
                severity=IssueSeverity.INFO,
                message=f"Textura idéntica deduplicada: '{src.name}' -> '{existing_rel}' (mismo SHA-256).",
                material_name=material_name,
                object_name=object_name,
                asset_path=source_path,
            )
            return existing_rel

        # Resolve filename collisions for DIFFERENT contents without overwriting
        dest_name, renamed = _unique_candidate_name(src.name, self._used_names_lower, digest)
        dest_path = self.textures_dir / dest_name
        shutil.copy2(src, dest_path)

        rel_path = f"{self.folder_name}/{dest_name}"
        self._hash_to_rel[digest] = rel_path
        self._name_lower_to_hash[dest_name.lower()] = digest
        self._used_names_lower.add(dest_name.lower())
        self._source_to_entry[norm_source] = (rel_path, digest)
        report.copied_textures[source_path] = rel_path
        self._check_special_format(src, rel_path, report, material_name, object_name)

        if renamed:
            if tex_ref is not None:
                tex_ref.collision_renamed = True
            report.collisions_resolved.append(
                {
                    "source_path": source_path,
                    "original_name": src.name,
                    "resolved_relative_path": rel_path,
                    "sha256": digest,
                }
            )
            report.add_issue(
                code="TEXTURE_NAME_COLLISION_RESOLVED",
                severity=IssueSeverity.WARNING,
                message=(
                    f"Colisión de nombre resuelta sin sobrescribir: '{src.name}' "
                    f"(contenido distinto) copiado como '{rel_path}'."
                ),
                material_name=material_name,
                object_name=object_name,
                asset_path=source_path,
            )

        return rel_path
