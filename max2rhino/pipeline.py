"""High-level export pipeline coordinating extraction, shared root Textures/, dual .3dm output, validation, and reporting.

Default bundle layout (sharing ONE root `Textures/` folder):
  <dir>/<Name>.3dm             -> Native Rhino PBR materials
  <dir>/<Name>_VRAY.3dm        -> V-Ray variant (identical layers, names, polygons, units, instances + V-Ray metadata)
  <dir>/<Name>.vrmat           -> Portable XML material library (BRDFVRayMtl, relative Textures/ paths)
  <dir>/<Name>.report.json     -> Structured diagnostics
  <dir>/<Name>.report.md       -> Human-readable diagnostics
  <dir>/Textures/              -> Shared deduplicated textures at original resolution
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Callable, Optional, Tuple

from max2rhino.conversion.rhino_writer import Rhino3dmWriter
from max2rhino.conversion.vrmat_writer import write_vrmat_library
from max2rhino.core.schema import ExportCancelledError, ExportOptions, ExportReport, IssueSeverity, SceneData
from max2rhino.core.units import normalize_unit_name
from max2rhino.extraction.base import SceneExtractor
from max2rhino.extraction.vrscene_bridge import export_vrscene_companion
from max2rhino.textures.manager import TextureManager
from max2rhino.validation.packager import create_portable_zip_bundle
from max2rhino.validation.reporter import write_report_files
from max2rhino.validation.validator import validate_3dm_bundle

ProgressCallback = Callable[[int, str], None]
CancelCheck = Callable[[], bool]


def _emit_progress(callback: Optional[ProgressCallback], percent: int, message: str) -> None:
    if callback is not None:
        callback(max(0, min(100, int(percent))), message)


def _check_cancel(cancel_check: Optional[CancelCheck], phase: str = "") -> None:
    if cancel_check is not None and cancel_check():
        msg = f"Exportación cancelada ({phase})." if phase else "Exportación cancelada."
        raise ExportCancelledError(msg)


def resolve_dual_scene_paths(requested_path: str | Path) -> Tuple[Path, Path, Path]:
    """Return `(native_3dm, vray_3dm, vrmat_path)` without ever doubling the `_VRAY` suffix."""
    p = Path(requested_path)
    if p.suffix.lower() != ".3dm":
        p = p.with_suffix(".3dm")
    stem = p.stem
    if stem.upper().endswith("_VRAY") and len(stem) > 5:
        stem = stem[:-5]
    native_3dm = p.parent / f"{stem}.3dm"
    vray_3dm = p.parent / f"{stem}_VRAY.3dm"
    vrmat_path = p.parent / f"{stem}.vrmat"
    return native_3dm, vray_3dm, vrmat_path


class ExportPipeline:
    """Executes the full Max2Rhino export flow without modifying the source scene."""

    def __init__(self, extractor: Optional[SceneExtractor] = None) -> None:
        self.extractor = extractor

    def export_from_scene_data(
        self,
        scene: SceneData,
        options: ExportOptions,
        *,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> ExportReport:
        """Run texture packaging, dual `.3dm` writing, `.vrmat` sidecar, validation, reporting, and optional `.zip`."""
        _check_cancel(cancel_check, "inicio")
        native_3dm, vray_3dm, vrmat_path = resolve_dual_scene_paths(options.output_3dm_path)
        out_dir = native_3dm.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        textures_dir = out_dir / options.textures_folder_name
        target_units = normalize_unit_name(options.target_units or scene.target_units or scene.source_units)
        source_units = normalize_unit_name(scene.source_units)

        report = ExportReport(
            success=False,
            output_3dm_path=str(native_3dm),
            output_vray_3dm_path=str(vray_3dm) if options.export_dual_scenes else None,
            textures_dir=str(textures_dir),
            source_file=scene.source_file,
            source_units=source_units,
            target_units=target_units,
            selection_only=options.selection_only,
            issues=list(scene.issues),
        )

        # 1. Collect & deduplicate ALL textures ONCE into shared root Textures/
        _emit_progress(progress_callback, 52, "Copiando y deduplicando texturas en Textures/...")
        tex_manager = TextureManager(out_dir, folder_name=options.textures_folder_name)
        tex_manager.collect_for_scene(
            scene,
            report,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
            start_pct=52,
            end_pct=64,
        )

        _check_cancel(cancel_check, "vrmat")
        # 2. Optionally write portable `.vrmat` XML material library referencing relative Textures/
        vrmat_filename: Optional[str] = None
        if options.export_vrmat_sidecar and (options.export_dual_scenes or scene.materials):
            _emit_progress(progress_callback, 65, "Generando biblioteca V-Ray (.vrmat)...")
            written_vrmat = write_vrmat_library(scene, vrmat_path)
            report.vrmat_path = str(written_vrmat)
            vrmat_filename = written_vrmat.name

        _check_cancel(cancel_check, "escritura .3dm")
        # 3. Write native Rhino `.3dm` (`<Name>.3dm`)
        _emit_progress(progress_callback, 68, f"Escribiendo {native_3dm.name} (materiales nativos)...")
        writer = Rhino3dmWriter()
        written_native = writer.write(
            scene,
            options,
            report,
            material_mode="native",
            output_path_override=native_3dm,
            paired_scene_name=vray_3dm.name if options.export_dual_scenes else None,
            vrmat_filename=None,
            record_issues=True,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
            start_pct=68,
            end_pct=80,
        )

        # 4. Validate native `.3dm`
        _check_cancel(cancel_check, "validación nativa")
        _emit_progress(progress_callback, 81, f"Validando {native_3dm.name}...")
        validation_native = validate_3dm_bundle(
            written_native,
            textures_folder_name=options.textures_folder_name,
            expected_units=target_units,
        )
        report.validation = validation_native
        all_valid = bool(validation_native.get("valid", False))

        # 5. Write V-Ray variant (`<Name>_VRAY.3dm`) sharing EXACT SAME root Textures/
        if options.export_dual_scenes:
            _check_cancel(cancel_check, "escritura _VRAY.3dm")
            _emit_progress(progress_callback, 84, f"Escribiendo {vray_3dm.name} (variante V-Ray)...")
            written_vray = writer.write(
                scene,
                options,
                report,
                material_mode="vray",
                output_path_override=vray_3dm,
                paired_scene_name=native_3dm.name,
                vrmat_filename=vrmat_filename,
                record_issues=False,
                progress_callback=progress_callback,
                cancel_check=cancel_check,
                start_pct=84,
                end_pct=92,
            )
            _emit_progress(progress_callback, 93, f"Validando {vray_3dm.name}...")
            validation_vray = validate_3dm_bundle(
                written_vray,
                textures_folder_name=options.textures_folder_name,
                expected_units=target_units,
            )
            report.validation_vray = validation_vray
            all_valid = all_valid and bool(validation_vray.get("valid", False))
            report.add_issue(
                code="VRAY_VARIANT_NOTE",
                severity=IssueSeverity.INFO,
                message=(
                    f"Escena V-Ray generada en '{written_vray.name}' compartiendo '{options.textures_folder_name}/' "
                    "con la escena nativa. Los parámetros V-Ray originales están en UserStrings"
                    + (f" y en '{vrmat_filename}'" if vrmat_filename else "")
                    + ". La activación de shaders nativos del Asset Editor de V-Ray 7 requiere ejecutar "
                    "`scripts/rhino_apply_vray_materials.py` dentro de Rhino 8 + V-Ray 7 (pendiente de prueba en Windows)."
                ),
            )

        report.success = all_valid
        if not report.success:
            for err in validation_native.get("errors", []):
                report.add_issue(code="VALIDATION_FAILED", severity=IssueSeverity.ERROR, message=f"[nativo] {err}")
            for err in report.validation_vray.get("errors", []):
                report.add_issue(code="VALIDATION_FAILED", severity=IssueSeverity.ERROR, message=f"[V-Ray] {err}")

        # 6. Write report files alongside native `.3dm`
        if options.write_report_files:
            _emit_progress(progress_callback, 95, "Guardando informe (.report.json / .report.md)...")
            write_report_files(report)

        # 7. Optional portable ZIP bundle
        if options.export_zip_bundle:
            _check_cancel(cancel_check, "empaquetado ZIP")
            _emit_progress(progress_callback, 97, "Creando archivo .zip portable...")
            zip_path = create_portable_zip_bundle(
                report,
                textures_folder_name=options.textures_folder_name,
            )
            report.zip_bundle_path = str(zip_path)
            report.add_issue(
                code="ZIP_BUNDLE_CREATED",
                severity=IssueSeverity.INFO,
                message=f"Paquete portable ZIP generado: '{zip_path.name}'.",
                asset_path=zip_path.name,
            )
            if options.write_report_files:
                write_report_files(report)

        _emit_progress(progress_callback, 100, "Exportación completada.")
        return report

    def run(
        self,
        options: ExportOptions,
        *,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> ExportReport:
        """Extract live scene from configured SceneExtractor and run full export pipeline."""
        if self.extractor is None:
            from max2rhino.extraction.max_extractor import MaxSceneExtractor

            self.extractor = MaxSceneExtractor()

        _check_cancel(cancel_check, "inicio")
        _emit_progress(progress_callback, 3, "Leyendo escena de 3ds Max 2027...")
        extract_sig = inspect.signature(self.extractor.extract)
        kwargs: dict = {}
        if "progress_callback" in extract_sig.parameters:
            kwargs["progress_callback"] = progress_callback
        if "cancel_check" in extract_sig.parameters:
            kwargs["cancel_check"] = cancel_check
        scene = self.extractor.extract(options, **kwargs)

        report = self.export_from_scene_data(
            scene,
            options,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
        )

        if options.export_vrscene_companion:
            _check_cancel(cancel_check, "vrscene")
            _emit_progress(progress_callback, 99, "Exportando companion .vrscene...")
            try:
                base_for_vrscene = report.output_vray_3dm_path or report.output_3dm_path
                vrscene_path = export_vrscene_companion(
                    output_3dm_path=base_for_vrscene,
                    strip_paths=True,
                )
                report.vrscene_companion_path = vrscene_path
                report.add_issue(
                    code="VRSCENE_COMPANION_EXPORTED",
                    severity=IssueSeverity.INFO,
                    message=(
                        f"Companion .vrscene exportado en '{vrscene_path}'. "
                        "Use `File > Import` en Rhino 8 + V-Ray 7 para importación editable (NO Proxy Scene)."
                    ),
                    asset_path=vrscene_path,
                )
            except Exception as exc:
                report.add_issue(
                    code="VRSCENE_COMPANION_FAILED",
                    severity=IssueSeverity.WARNING,
                    message=f"No se pudo generar el companion .vrscene: {exc}",
                )
            if options.write_report_files:
                write_report_files(report)
            _emit_progress(progress_callback, 100, "Exportación completada.")

        return report
