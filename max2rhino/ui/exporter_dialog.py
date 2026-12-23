"""Minimal, clear 3ds Max 2027 dialog for exporting scenes to editable Rhino `.3dm`.

Design safety:
- All `pymxs` / export calls execute on the main Qt thread to avoid the known
  3ds Max 2027 `DirtyNotificationEventMonitor` worker-thread RuntimeError.
- Never modifies the active 3ds Max scene.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from max2rhino.core.schema import ExportOptions, ExportReport
from max2rhino.pipeline import ExportPipeline
from max2rhino.validation.reporter import render_markdown_report

from .qt_compat import QtWidgets


def _get_max_main_window() -> Optional[QtWidgets.QWidget]:
    try:
        import qtmax  # type: ignore[import-not-found]

        return qtmax.GetQMaxMainWindow()
    except Exception:
        return None


class Max2RhinoDialog(QtWidgets.QDialog):
    """Main export window inside 3ds Max 2027."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent or _get_max_main_window())
        self.setWindowTitle("Max2Rhino — Export to Rhino (.3dm)")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)

        # Header
        header = QtWidgets.QLabel(
            "<b>Max2Rhino v0.1</b> — Exporta a <code>.3dm</code> editable + subcarpeta <code>Textures/</code> "
            "(no modifica la escena original)."
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        # Destination picker
        dest_group = QtWidgets.QGroupBox("Destino")
        dest_layout = QtWidgets.QHBoxLayout(dest_group)
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText(r"<carpeta-destino>\Proyecto.3dm")
        browse_btn = QtWidgets.QPushButton("Examinar...")
        browse_btn.clicked.connect(self._browse_destination)
        dest_layout.addWidget(self.path_edit, 1)
        dest_layout.addWidget(browse_btn)
        layout.addWidget(dest_group)

        # Export scope
        scope_group = QtWidgets.QGroupBox("Contenido")
        scope_layout = QtWidgets.QHBoxLayout(scope_group)
        self.radio_full = QtWidgets.QRadioButton("Escena completa")
        self.radio_sel = QtWidgets.QRadioButton("Solo selección")
        self.radio_full.setChecked(True)
        scope_layout.addWidget(self.radio_full)
        scope_layout.addWidget(self.radio_sel)
        scope_layout.addStretch(1)
        layout.addWidget(scope_group)

        # Options
        opts_group = QtWidgets.QGroupBox("Opciones")
        opts_layout = QtWidgets.QFormLayout(opts_group)

        self.units_combo = QtWidgets.QComboBox()
        self.units_combo.addItem("Mantener unidades de 3ds Max", None)
        for u in ("Millimeters", "Centimeters", "Meters", "Inches", "Feet"):
            self.units_combo.addItem(u, u)
        opts_layout.addRow("Unidades destino:", self.units_combo)

        self.chk_dual_scenes = QtWidgets.QCheckBox(
            "Generar doble escena: <Nombre>.3dm (nativo Rhino) + <Nombre>_VRAY.3dm (comparten Textures/)"
        )
        self.chk_dual_scenes.setChecked(True)
        opts_layout.addRow(self.chk_dual_scenes)

        self.chk_vrmat = QtWidgets.QCheckBox(
            "Generar biblioteca <Nombre>.vrmat (BRDFVRayMtl con rutas relativas Textures/)"
        )
        self.chk_vrmat.setChecked(True)
        opts_layout.addRow(self.chk_vrmat)

        self.chk_preserve_polygons = QtWidgets.QCheckBox(
            "Preservar polígonos originales (quads/triángulos tal cual en 3ds Max)"
        )
        self.chk_preserve_polygons.setChecked(True)
        opts_layout.addRow(self.chk_preserve_polygons)

        self.chk_instances = QtWidgets.QCheckBox("Preservar instancias como Bloques de Rhino")
        self.chk_instances.setChecked(True)
        opts_layout.addRow(self.chk_instances)

        self.chk_multimat = QtWidgets.QCheckBox("Dividir Multi/Sub-Object por Material ID (mallas agrupadas)")
        self.chk_multimat.setChecked(True)
        opts_layout.addRow(self.chk_multimat)

        self.chk_lights = QtWidgets.QCheckBox("Exportar luces (conversión aproximada)")
        self.chk_lights.setChecked(True)
        opts_layout.addRow(self.chk_lights)

        self.chk_cameras = QtWidgets.QCheckBox("Exportar cámaras como NamedViews")
        self.chk_cameras.setChecked(True)
        opts_layout.addRow(self.chk_cameras)

        self.chk_proxies = QtWidgets.QCheckBox("Exportar proxies V-Ray como placeholders (bbox + ruta)")
        self.chk_proxies.setChecked(True)
        opts_layout.addRow(self.chk_proxies)

        self.chk_vrscene = QtWidgets.QCheckBox(
            "Generar companion .vrscene opcional (V-Ray 7; para File > Import editable)"
        )
        self.chk_vrscene.setChecked(False)
        opts_layout.addRow(self.chk_vrscene)

        layout.addWidget(opts_group)

        # Action buttons
        btn_row = QtWidgets.QHBoxLayout()
        self.export_btn = QtWidgets.QPushButton("Export to Rhino")
        self.export_btn.setMinimumHeight(36)
        self.export_btn.clicked.connect(self._on_export_clicked)
        self.reload_btn = QtWidgets.QPushButton("Reload Max2Rhino")
        self.reload_btn.setMinimumHeight(36)
        self.reload_btn.setToolTip(
            "Recarga los módulos Python de Max2Rhino sin reiniciar 3ds Max 2027 "
            "(avisa expresamente si algún cambio requiere reiniciar)."
        )
        self.reload_btn.clicked.connect(self._on_reload_clicked)
        btn_row.addWidget(self.export_btn, 2)
        btn_row.addWidget(self.reload_btn, 1)
        layout.addLayout(btn_row)

        # Status & report summary
        self.status_label = QtWidgets.QLabel("Listo.")
        layout.addWidget(self.status_label)

        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(180)
        layout.addWidget(self.log_view, 1)

    def _browse_destination(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Guardar archivo Rhino",
            self.path_edit.text() or "Proyecto.3dm",
            "Rhino 3D Models (*.3dm)",
        )
        if path:
            if not path.lower().endswith(".3dm"):
                path += ".3dm"
            self.path_edit.setText(path)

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

    def _on_export_clicked(self) -> None:
        dest = self.path_edit.text().strip()
        if not dest:
            QtWidgets.QMessageBox.warning(self, "Max2Rhino", "Seleccione primero una ruta de destino (.3dm).")
            return

        options = ExportOptions(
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

        self.export_btn.setEnabled(False)
        self.status_label.setText("Exportando escena (sin modificar el archivo .max)...")
        QtWidgets.QApplication.processEvents()
        try:
            pipeline = ExportPipeline()
            report: ExportReport = pipeline.run(options)
            summary = render_markdown_report(report)
            self.log_view.setPlainText(summary)
            if report.success:
                pair_info = (
                    f" + {Path(report.output_vray_3dm_path).name}"
                    if report.output_vray_3dm_path
                    else ""
                )
                self.status_label.setText(
                    f"Exportado: {Path(report.output_3dm_path).name}{pair_info} + Textures/ "
                    f"(faltantes: {len(report.missing_textures)}, procedurales: {len(report.procedural_maps)})"
                )
            else:
                self.status_label.setText("Exportación completada con errores. Revise el informe.")
        except Exception as exc:
            self.status_label.setText("Error durante la exportación.")
            self.log_view.setPlainText(f"ERROR:\n{exc}")
            QtWidgets.QMessageBox.critical(self, "Max2Rhino — Error", str(exc))
        finally:
            self.export_btn.setEnabled(True)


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
