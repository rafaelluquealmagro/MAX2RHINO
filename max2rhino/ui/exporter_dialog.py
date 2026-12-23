"""Simple, uncluttered 3ds Max 2027 dialog for exporting scenes to editable Rhino `.3dm`.

Design:
- Default view shows only what everyday users need:
  1. Destination `.3dm` file picker
  2. Full scene vs. selection scope
  3. Primary **Export to Rhino** button
  4. Compact status label
- All fine-grained options (dual `.3dm`, `.vrmat`, polygons, instances, lights, cameras,
  proxies, `.vrscene`, units, read-only preview, and dev hot-reload) live behind a
  collapsed-by-default **Opciones avanzadas** section using progressive disclosure.
- All `pymxs` / export calls execute on the main Qt thread to avoid the known
  3ds Max 2027 `DirtyNotificationEventMonitor` worker-thread RuntimeError.
- Never modifies the active 3ds Max scene.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from max2rhino.core.schema import ExportOptions, ExportReport
from max2rhino.pipeline import ExportPipeline
from max2rhino.textures.manager import detect_udim_pattern
from max2rhino.validation.reporter import render_markdown_report

from .qt_compat import QtCore, QtGui, QtWidgets


def _get_max_main_window() -> Optional[QtWidgets.QWidget]:
    try:
        import qtmax  # type: ignore[import-not-found]

        return qtmax.GetQMaxMainWindow()
    except Exception:
        return None


class Max2RhinoDialog(QtWidgets.QDialog):
    """Main export window inside 3ds Max 2027."""

    _SETTINGS_ORG = "MAX2RHINO"
    _SETTINGS_APP = "ExporterDialog"

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent or _get_max_main_window())
        self.setWindowTitle("Max2Rhino — Export to Rhino")
        self.setMinimumWidth(460)
        self._last_output_dir: Optional[str] = None
        self._last_report_md_path: Optional[str] = None
        self._build_ui()
        self._load_settings()
        self.adjustSize()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(14, 14, 14, 14)

        # Short single-line intro
        header = QtWidgets.QLabel(
            "Exporta a <b>.3dm editable</b> + carpeta <b>Textures/</b> (no modifica el .max)."
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        # 1. Destination picker
        dest_row = QtWidgets.QHBoxLayout()
        dest_label = QtWidgets.QLabel("Destino:")
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText(r"<carpeta-destino>\Proyecto.3dm")
        browse_btn = QtWidgets.QPushButton("Examinar...")
        browse_btn.clicked.connect(self._browse_destination)
        dest_row.addWidget(dest_label)
        dest_row.addWidget(self.path_edit, 1)
        dest_row.addWidget(browse_btn)
        layout.addLayout(dest_row)

        # 2. Export scope
        scope_row = QtWidgets.QHBoxLayout()
        scope_label = QtWidgets.QLabel("Exportar:")
        self.radio_full = QtWidgets.QRadioButton("Escena completa")
        self.radio_sel = QtWidgets.QRadioButton("Solo selección")
        self.radio_full.setChecked(True)
        scope_row.addWidget(scope_label)
        scope_row.addWidget(self.radio_full)
        scope_row.addWidget(self.radio_sel)
        scope_row.addStretch(1)
        layout.addLayout(scope_row)

        # 3. Single prominent primary action
        self.export_btn = QtWidgets.QPushButton("Export to Rhino")
        self.export_btn.setMinimumHeight(40)
        self.export_btn.setDefault(True)
        self.export_btn.setStyleSheet("font-weight: bold; font-size: 13px;")
        self.export_btn.clicked.connect(self._on_export_clicked)
        layout.addWidget(self.export_btn)

        # Progress bar (shown only while working; main-thread safe, zero QThread)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # Compact status line
        self.status_label = QtWidgets.QLabel("Listo.")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # Quick-open actions (shown after export finishes)
        self.result_actions = QtWidgets.QWidget()
        result_row = QtWidgets.QHBoxLayout(self.result_actions)
        result_row.setContentsMargins(0, 0, 0, 0)
        self.details_toggle_btn = QtWidgets.QPushButton("▸ Ver detalles")
        self.details_toggle_btn.setFlat(True)
        self.details_toggle_btn.setCheckable(True)
        self.details_toggle_btn.setStyleSheet("text-align: left; padding: 2px 0;")
        self.details_toggle_btn.toggled.connect(self._on_toggle_details)

        self.open_folder_btn = QtWidgets.QPushButton("Abrir carpeta")
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        self.open_report_btn = QtWidgets.QPushButton("Abrir informe")
        self.open_report_btn.clicked.connect(self._open_report_file)

        result_row.addWidget(self.details_toggle_btn)
        result_row.addStretch(1)
        result_row.addWidget(self.open_folder_btn)
        result_row.addWidget(self.open_report_btn)
        self.result_actions.setVisible(False)
        layout.addWidget(self.result_actions)

        # Collapsible details / report viewer (hidden until requested or warning/error)
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(160)
        self.log_view.setVisible(False)
        layout.addWidget(self.log_view, 1)

        # Collapsible Advanced Options (collapsed by default)
        self.advanced_toggle_btn = QtWidgets.QPushButton("▸ Opciones avanzadas")
        self.advanced_toggle_btn.setFlat(True)
        self.advanced_toggle_btn.setCheckable(True)
        self.advanced_toggle_btn.setStyleSheet("text-align: left; padding: 2px 0; color: #555;")
        self.advanced_toggle_btn.toggled.connect(self._on_toggle_advanced)
        layout.addWidget(self.advanced_toggle_btn)

        self.advanced_panel = self._build_advanced_panel()
        self.advanced_panel.setVisible(False)
        layout.addWidget(self.advanced_panel)

    def _build_advanced_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QGroupBox()
        panel_layout = QtWidgets.QVBoxLayout(panel)
        panel_layout.setSpacing(6)

        units_row = QtWidgets.QHBoxLayout()
        units_row.addWidget(QtWidgets.QLabel("Unidades destino:"))
        self.units_combo = QtWidgets.QComboBox()
        self.units_combo.addItem("Mantener unidades de 3ds Max", None)
        for u in ("Millimeters", "Centimeters", "Meters", "Inches", "Feet"):
            self.units_combo.addItem(u, u)
        units_row.addWidget(self.units_combo, 1)
        panel_layout.addLayout(units_row)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)

        self.chk_dual_scenes = QtWidgets.QCheckBox("Doble escena (.3dm + _VRAY.3dm)")
        self.chk_dual_scenes.setToolTip(
            "Genera <Nombre>.3dm (materiales PBR nativos) y <Nombre>_VRAY.3dm "
            "compartiendo una sola carpeta Textures/."
        )
        self.chk_dual_scenes.setChecked(True)

        self.chk_vrmat = QtWidgets.QCheckBox("Biblioteca .vrmat")
        self.chk_vrmat.setToolTip("Genera <Nombre>.vrmat (BRDFVRayMtl con rutas relativas Textures/).")
        self.chk_vrmat.setChecked(True)

        self.chk_preserve_polygons = QtWidgets.QCheckBox("Preservar quads / polígonos")
        self.chk_preserve_polygons.setToolTip("Mantiene quads y triángulos tal cual en 3ds Max.")
        self.chk_preserve_polygons.setChecked(True)

        self.chk_instances = QtWidgets.QCheckBox("Instancias como Bloques")
        self.chk_instances.setToolTip("Convierte instancias de 3ds Max en Block Definitions de Rhino.")
        self.chk_instances.setChecked(True)

        self.chk_multimat = QtWidgets.QCheckBox("Dividir Multi/Sub-Object")
        self.chk_multimat.setToolTip("Divide mallas con Multi/Sub-Object por Material ID en sub-mallas agrupadas.")
        self.chk_multimat.setChecked(True)

        self.chk_lights = QtWidgets.QCheckBox("Exportar luces")
        self.chk_lights.setToolTip("Conversión aproximada a la tabla de luces nativa de Rhino.")
        self.chk_lights.setChecked(True)

        self.chk_cameras = QtWidgets.QCheckBox("Exportar cámaras")
        self.chk_cameras.setToolTip("Exporta cámaras como NamedViews de Rhino.")
        self.chk_cameras.setChecked(True)

        self.chk_proxies = QtWidgets.QCheckBox("Proxies V-Ray (placeholder)")
        self.chk_proxies.setToolTip("Exporta proxies como cajas delimitadoras con su ruta original en UserStrings.")
        self.chk_proxies.setChecked(True)

        self.chk_vrscene = QtWidgets.QCheckBox("Companion .vrscene (opcional)")
        self.chk_vrscene.setToolTip("Exporta también un .vrscene de V-Ray 7 para File > Import editable en Rhino.")
        self.chk_vrscene.setChecked(False)

        items = [
            self.chk_dual_scenes,
            self.chk_vrmat,
            self.chk_preserve_polygons,
            self.chk_instances,
            self.chk_multimat,
            self.chk_lights,
            self.chk_cameras,
            self.chk_proxies,
            self.chk_vrscene,
        ]
        for idx, checkbox in enumerate(items):
            grid.addWidget(checkbox, idx // 2, idx % 2)
        panel_layout.addLayout(grid)

        tools_row = QtWidgets.QHBoxLayout()
        self.preflight_btn = QtWidgets.QPushButton("Vista previa (solo lectura)")
        self.preflight_btn.setToolTip(
            "Analiza la escena sin escribir archivos y muestra conteos, faltantes, procedurales y UDIM."
        )
        self.preflight_btn.clicked.connect(self._on_preflight_clicked)

        self.reload_btn = QtWidgets.QPushButton("Reload Max2Rhino")
        self.reload_btn.setToolTip("Recarga los módulos Python del plugin sin reiniciar 3ds Max 2027.")
        self.reload_btn.clicked.connect(self._on_reload_clicked)

        tools_row.addWidget(self.preflight_btn)
        tools_row.addStretch(1)
        tools_row.addWidget(self.reload_btn)
        panel_layout.addLayout(tools_row)

        return panel

    def _on_toggle_advanced(self, checked: bool) -> None:
        self.advanced_panel.setVisible(checked)
        self.advanced_toggle_btn.setText("▾ Opciones avanzadas" if checked else "▸ Opciones avanzadas")
        self.adjustSize()

    def _on_toggle_details(self, checked: bool) -> None:
        self.log_view.setVisible(checked)
        self.details_toggle_btn.setText("▾ Ocultar detalles" if checked else "▸ Ver detalles")
        self.adjustSize()

    def _show_details(self, text: str, expand: bool = False) -> None:
        self.log_view.setPlainText(text)
        self.result_actions.setVisible(True)
        if expand and not self.details_toggle_btn.isChecked():
            self.details_toggle_btn.setChecked(True)
        self.adjustSize()

    def _collect_options(self, dest: str) -> ExportOptions:
        return ExportOptions(
            output_3dm_path=dest,
            selection_only=self.radio_sel.isChecked(),
            target_units=self.units_combo.currentData(),
            export_lights=self.chk_lights.isChecked(),
            export_cameras=self.chk_cameras.isChecked(),
            export_proxies_as_placeholders=self.chk_proxies.isChecked(),
            preserve_instances=self.chk_instances.isChecked(),
            preserve_polygons=self.chk_preserve_polygons.isChecked(),
            split_multimaterials=self.chk_multimat.isChecked(),
            export_dual_scenes=self.chk_dual_scenes.isChecked(),
            export_vrmat_sidecar=self.chk_vrmat.isChecked(),
            export_vrscene_companion=self.chk_vrscene.isChecked(),
            write_report_files=True,
        )

    def _load_settings(self) -> None:
        try:
            settings = QtCore.QSettings(self._SETTINGS_ORG, self._SETTINGS_APP)
            last_path = settings.value("last_output_path", "")
            if isinstance(last_path, str) and last_path:
                self.path_edit.setText(last_path)
            if settings.contains("selection_only"):
                sel_only = str(settings.value("selection_only", "false")).lower() == "true"
                self.radio_sel.setChecked(sel_only)
                self.radio_full.setChecked(not sel_only)
            checkbox_map = {
                "dual_scenes": self.chk_dual_scenes,
                "vrmat": self.chk_vrmat,
                "preserve_polygons": self.chk_preserve_polygons,
                "instances": self.chk_instances,
                "multimat": self.chk_multimat,
                "lights": self.chk_lights,
                "cameras": self.chk_cameras,
                "proxies": self.chk_proxies,
                "vrscene": self.chk_vrscene,
            }
            for key, widget in checkbox_map.items():
                if settings.contains(key):
                    widget.setChecked(str(settings.value(key)).lower() == "true")
            saved_units = settings.value("target_units", None)
            if saved_units:
                idx = self.units_combo.findData(saved_units)
                if idx >= 0:
                    self.units_combo.setCurrentIndex(idx)
        except Exception:
            pass

    def _save_settings(self) -> None:
        try:
            settings = QtCore.QSettings(self._SETTINGS_ORG, self._SETTINGS_APP)
            settings.setValue("last_output_path", self.path_edit.text().strip())
            settings.setValue("selection_only", self.radio_sel.isChecked())
            settings.setValue("target_units", self.units_combo.currentData() or "")
            settings.setValue("dual_scenes", self.chk_dual_scenes.isChecked())
            settings.setValue("vrmat", self.chk_vrmat.isChecked())
            settings.setValue("preserve_polygons", self.chk_preserve_polygons.isChecked())
            settings.setValue("instances", self.chk_instances.isChecked())
            settings.setValue("multimat", self.chk_multimat.isChecked())
            settings.setValue("lights", self.chk_lights.isChecked())
            settings.setValue("cameras", self.chk_cameras.isChecked())
            settings.setValue("proxies", self.chk_proxies.isChecked())
            settings.setValue("vrscene", self.chk_vrscene.isChecked())
        except Exception:
            pass

    def _browse_destination(self) -> None:
        start = self.path_edit.text().strip() or "Proyecto.3dm"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Guardar archivo Rhino",
            start,
            "Rhino 3D Models (*.3dm)",
        )
        if path:
            if not path.lower().endswith(".3dm"):
                path += ".3dm"
            self.path_edit.setText(path)
            self._save_settings()

    def _open_path_with_os(self, target: Optional[str]) -> None:
        if not target:
            return
        try:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(target))
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Max2Rhino", f"No se pudo abrir '{target}': {exc}")

    def _open_output_folder(self) -> None:
        self._open_path_with_os(self._last_output_dir)

    def _open_report_file(self) -> None:
        self._open_path_with_os(self._last_report_md_path)

    def _set_busy(self, busy: bool) -> None:
        self.export_btn.setEnabled(not busy)
        self.preflight_btn.setEnabled(not busy)
        self.reload_btn.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        if not busy:
            self.adjustSize()

    def _on_reload_clicked(self) -> None:
        import os

        from max2rhino.dev_reload import format_reload_summary, reload_max2rhino

        bundle_dir = os.environ.get("MAX2RHINO_BUNDLE_DIR")
        result = reload_max2rhino(bundle_dir=bundle_dir, reopen_dialog=True)
        summary = format_reload_summary(result)
        if result.restart_required or result.failed_modules:
            QtWidgets.QMessageBox.warning(None, "Reload Max2Rhino", summary)
        else:
            QtWidgets.QMessageBox.information(None, "Reload Max2Rhino", summary)

    def _on_preflight_clicked(self) -> None:
        """Analyze the active 3ds Max scene read-only without writing any output files."""
        dest = self.path_edit.text().strip() or "Proyecto.3dm"
        options = self._collect_options(dest)
        self._save_settings()
        self._set_busy(True)
        self.open_folder_btn.setVisible(bool(self._last_output_dir))
        self.open_report_btn.setVisible(bool(self._last_report_md_path))
        self.progress_bar.setValue(15)
        self.status_label.setText("Analizando escena (solo lectura)...")
        QtWidgets.QApplication.processEvents()
        try:
            from max2rhino.extraction.max_extractor import MaxSceneExtractor

            scene = MaxSceneExtractor().extract(options)
            self.progress_bar.setValue(85)
            missing: list[str] = []
            procedural: list[str] = []
            udims: list[str] = []
            for mat in scene.materials.values():
                for tex in mat.textures:
                    if tex.is_procedural:
                        procedural.append(f"{mat.name}.{tex.slot} ({tex.procedural_type or 'procedural'})")
                    elif tex.source_path:
                        if detect_udim_pattern(tex.source_path) is not None:
                            udims.append(f"{mat.name}.{tex.slot}: {Path(tex.source_path).name}")
                        elif not Path(tex.source_path).is_file():
                            missing.append(f"{mat.name}.{tex.slot}: {tex.source_path}")

            lines = [
                "# Vista previa (solo lectura — no se escribió ningún archivo)",
                "",
                f"- **Escena origen**: `{scene.source_file or '(sin guardar)'}` ({scene.source_units})",
                f"- **Capas**: {len(scene.layers)} | **Grupos**: {len(scene.groups)}",
                f"- **Objetos**: {len(scene.objects)} | **Instancias (Bloques)**: {len(scene.instance_defs)}",
                f"- **Materiales**: {len(scene.materials)} | **Luces**: {len(scene.lights)} | **Cámaras**: {len(scene.cameras)}",
                f"- **Texturas faltantes**: {len(missing)}",
                f"- **Mapas procedurales**: {len(procedural)}",
                f"- **Texturas UDIM detectadas**: {len(udims)}",
            ]
            if missing:
                lines.extend(["", "## Texturas faltantes"] + [f"- `{m}`" for m in missing])
            if procedural:
                lines.extend(["", "## Mapas procedurales"] + [f"- {p}" for p in procedural])
            if udims:
                lines.extend(["", "## Texturas UDIM"] + [f"- `{u}`" for u in udims])

            self.status_label.setText(
                f"Vista previa: {len(scene.objects)} objeto(s), {len(scene.materials)} material(es), "
                f"{len(missing)} faltante(s), {len(procedural)} procedural(es), {len(udims)} UDIM."
            )
            self._show_details("\n".join(lines), expand=True)
        except Exception as exc:
            self.status_label.setText("Error durante la vista previa.")
            self._show_details(f"ERROR:\n{exc}", expand=True)
            QtWidgets.QMessageBox.critical(self, "Max2Rhino — Vista previa", str(exc))
        finally:
            self._set_busy(False)

    def _on_export_clicked(self) -> None:
        dest = self.path_edit.text().strip()
        if not dest:
            QtWidgets.QMessageBox.warning(self, "Max2Rhino", "Seleccione primero una ruta de destino (.3dm).")
            return

        options = self._collect_options(dest)
        self._save_settings()
        self._set_busy(True)
        self.progress_bar.setValue(15)
        self.status_label.setText("Exportando escena (sin modificar el archivo .max)...")
        QtWidgets.QApplication.processEvents()
        try:
            pipeline = ExportPipeline()
            self.progress_bar.setValue(45)
            QtWidgets.QApplication.processEvents()
            report: ExportReport = pipeline.run(options)
            self.progress_bar.setValue(95)
            summary = render_markdown_report(report)

            out_dir = str(Path(report.output_3dm_path).parent)
            self._last_output_dir = out_dir
            report_md = Path(report.output_3dm_path).with_suffix(".report.md")
            self._last_report_md_path = str(report_md) if report_md.is_file() else None
            self.open_folder_btn.setVisible(Path(out_dir).is_dir())
            self.open_report_btn.setVisible(bool(self._last_report_md_path))

            has_issues = bool(report.missing_textures or report.procedural_maps or not report.success)
            if report.success:
                pair_info = (
                    f" + {Path(report.output_vray_3dm_path).name}"
                    if report.output_vray_3dm_path
                    else ""
                )
                self.status_label.setText(
                    f"Listo: {Path(report.output_3dm_path).name}{pair_info} + Textures/"
                    + (
                        f" (faltantes: {len(report.missing_textures)}, procedurales: {len(report.procedural_maps)})"
                        if (report.missing_textures or report.procedural_maps)
                        else ""
                    )
                )
            else:
                self.status_label.setText("Exportación con errores. Revise los detalles.")
            self._show_details(summary, expand=has_issues)
        except Exception as exc:
            self.status_label.setText("Error durante la exportación.")
            self._show_details(f"ERROR:\n{exc}", expand=True)
            QtWidgets.QMessageBox.critical(self, "Max2Rhino — Error", str(exc))
        finally:
            self._set_busy(False)


_DIALOG_REF: Optional[Max2RhinoDialog] = None


def close_dialog_for_reload() -> bool:
    """Close and clear the singleton dialog safely before hot-reloading UI modules."""
    global _DIALOG_REF
    if _DIALOG_REF is None:
        return False
    was_visible = bool(_DIALOG_REF.isVisible())
    try:
        _DIALOG_REF.close()
        _DIALOG_REF.deleteLater()
    except Exception:
        pass
    _DIALOG_REF = None
    return was_visible


def show_dialog() -> Max2RhinoDialog:
    """Create or raise the singleton Max2Rhino dialog inside 3ds Max 2027."""
    global _DIALOG_REF
    if _DIALOG_REF is None:
        _DIALOG_REF = Max2RhinoDialog()
    _DIALOG_REF.show()
    _DIALOG_REF.raise_()
    _DIALOG_REF.activateWindow()
    return _DIALOG_REF
