"""Modern, uncluttered 3ds Max 2027 dialog for exporting scenes to editable Rhino `.3dm`.

Design:
- Dark-theme-native stylesheet scoped strictly to `#Max2RhinoDialog` so it matches
  3ds Max 2027 seamlessly without affecting any host widgets.
- Minimal default view: destination `.3dm` (auto-suggested from the active `.max` name),
  full scene vs. selection, prominent **Export to Rhino** action, and a sleek real-time
  progress bar with live phase text and cooperative **Cancelar** button.
- Fine-grained settings, optional portable `.zip`, read-only preview (including IES/HDRI
  checks), environment diagnostics, and dev hot-reload live behind a collapsed-by-default
  **Opciones avanzadas** section.
- All `pymxs` / export calls execute on the main Qt thread to avoid the known
  3ds Max 2027 `DirtyNotificationEventMonitor` worker-thread RuntimeError.
- Never modifies the active 3ds Max scene.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from max2rhino import __version__
from max2rhino.core.schema import ExportCancelledError, ExportOptions, ExportReport
from max2rhino.pipeline import ExportPipeline
from max2rhino.textures.manager import detect_udim_pattern
from max2rhino.validation.reporter import render_markdown_report

from .qt_compat import QT_BINDING, QtCore, QtGui, QtWidgets

# Scoped exclusively to #Max2RhinoDialog so host 3ds Max widgets remain untouched.
_DIALOG_STYLESHEET = """
QDialog#Max2RhinoDialog {
    background-color: #20242a;
    color: #e6ebf2;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12px;
}
QLabel {
    color: #d8dee9;
    background: transparent;
}
QLabel#BrandTitle {
    color: #ffffff;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 0.3px;
}
QLabel#VersionBadge {
    background-color: #163a45;
    color: #56d4e6;
    border: 1px solid #246474;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 600;
}
QLabel#BrandSubtitle {
    color: #96a2b3;
    font-size: 11px;
}
QLabel#FieldLabel {
    color: #aeb8c6;
    font-weight: 600;
    font-size: 11px;
}
QLabel#StatusLabel {
    color: #b7c2d0;
    font-size: 11px;
}
QLabel#StatusLabel[state="ok"] {
    color: #5fd69b;
}
QLabel#StatusLabel[state="warn"] {
    color: #f3c15f;
}
QLabel#StatusLabel[state="error"] {
    color: #ff7b7b;
}
QFrame#MainCard, QFrame#AdvancedCard {
    background-color: #292e36;
    border: 1px solid #383f4b;
    border-radius: 10px;
}
QLineEdit {
    background-color: #1a1d22;
    color: #edf2f7;
    border: 1px solid #3c4452;
    border-radius: 6px;
    padding: 7px 10px;
    selection-background-color: #1f8fb0;
}
QLineEdit:focus {
    border: 1px solid #38bdd4;
}
QComboBox {
    background-color: #1a1d22;
    color: #edf2f7;
    border: 1px solid #3c4452;
    border-radius: 6px;
    padding: 5px 8px;
}
QComboBox:hover {
    border-color: #546074;
}
QComboBox QAbstractItemView {
    background-color: #1e2228;
    color: #edf2f7;
    border: 1px solid #3c4452;
    selection-background-color: #1f8fb0;
}
QRadioButton, QCheckBox {
    color: #d8dee9;
    spacing: 7px;
    background: transparent;
}
QRadioButton::indicator, QCheckBox::indicator {
    width: 15px;
    height: 15px;
}
QRadioButton::indicator {
    border-radius: 8px;
    border: 1.5px solid #5c677a;
    background-color: #1a1d22;
}
QRadioButton::indicator:checked {
    border: 4px solid #29b6cf;
    background-color: #ffffff;
}
QCheckBox::indicator {
    border-radius: 4px;
    border: 1.5px solid #5c677a;
    background-color: #1a1d22;
}
QCheckBox::indicator:checked {
    border-color: #29b6cf;
    background-color: #29b6cf;
}
QPushButton {
    background-color: #343b46;
    color: #e6ebf2;
    border: 1px solid #47505f;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #3f4855;
    border-color: #5d687b;
}
QPushButton:pressed {
    background-color: #2a3039;
}
QPushButton:disabled {
    background-color: #262b33;
    color: #6b7482;
    border-color: #333944;
}
QPushButton#PrimaryExportButton {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1d7ed8, stop:1 #16a8be);
    color: #ffffff;
    border: none;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 700;
    padding: 10px 18px;
    letter-spacing: 0.2px;
}
QPushButton#PrimaryExportButton:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #288be6, stop:1 #1cb9d1);
}
QPushButton#PrimaryExportButton:pressed {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #176bb8, stop:1 #128ea1);
}
QPushButton#PrimaryExportButton:disabled {
    background-color: #2e3844;
    color: #7c8999;
}
QPushButton#CancelButton {
    background-color: #3f282c;
    color: #ffb3b3;
    border: 1px solid #6e3d44;
    border-radius: 6px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
    min-height: 20px;
}
QPushButton#CancelButton:hover {
    background-color: #543339;
    border-color: #9c525d;
}
QPushButton#SectionToggle {
    background: transparent;
    border: none;
    color: #aeb9c9;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
    padding: 3px 2px;
}
QPushButton#SectionToggle:hover {
    color: #ffffff;
}
QProgressBar#ExportProgressBar {
    background-color: #16191e;
    border: 1px solid #343c48;
    border-radius: 7px;
    color: #f4f7fb;
    font-size: 11px;
    font-weight: 600;
    text-align: center;
    min-height: 20px;
    max-height: 20px;
}
QProgressBar#ExportProgressBar::chunk {
    border-radius: 6px;
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1d7ed8, stop:1 #22c1d6);
}
QPlainTextEdit#LogView {
    background-color: #16191e;
    color: #cfd8e3;
    border: 1px solid #343c48;
    border-radius: 8px;
    padding: 8px;
    font-family: "Consolas", "Cascadia Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
}
"""


def _get_max_main_window() -> Optional[QtWidgets.QWidget]:
    try:
        import qtmax  # type: ignore[import-not-found]

        return qtmax.GetQMaxMainWindow()
    except Exception:
        return None


def _get_active_max_scene_stem() -> Optional[str]:
    """Return the stem of the currently open `.max` scene, or `None` if unsaved/outside Max."""
    try:
        from pymxs import runtime as rt  # type: ignore[import-not-found]

        fname = str(rt.maxFileName or "").strip()
        if not fname:
            return None
        stem = Path(fname).stem.strip()
        return stem or None
    except Exception:
        return None


def collect_environment_diagnostics(target_path: str = "") -> str:
    """Return a Markdown diagnostics summary with zero personal/machine-specific secrets."""
    lines = ["# Diagnóstico del entorno Max2Rhino", ""]
    lines.append(f"- **Max2Rhino**: `{__version__}`")
    lines.append(f"- **Qt binding**: `{QT_BINDING}`")

    try:
        import rhino3dm as r3d

        lines.append(f"- **rhino3dm**: `{getattr(r3d, '__version__', 'disponible')}` (OK)")
    except Exception as exc:
        lines.append(f"- **rhino3dm**: ERROR ({exc})")

    try:
        import PIL

        lines.append(f"- **Pillow**: `{getattr(PIL, '__version__', 'disponible')}` (inversión glossiness y flip_green activos)")
    except ImportError:
        lines.append("- **Pillow**: no instalado (opcional; necesario solo para inversión automática glossiness y flip_green)")

    try:
        from pymxs import runtime as rt  # type: ignore[import-not-found]

        ver = rt.maxVersion()
        major = int(ver[0]) // 1000
        renderer = str(rt.classOf(rt.renderers.current))
        lines.append(f"- **3ds Max**: `{1998 + major}` (`pymxs` OK)")
        lines.append(f"- **Renderizador activo**: `{renderer}`")
    except Exception:
        lines.append("- **3ds Max / pymxs**: no disponible en esta sesión")

    if target_path.strip():
        parent = Path(target_path.strip()).parent
        if parent.exists():
            writable = os.access(parent, os.W_OK)
            lines.append(f"- **Carpeta destino escribible**: `{'Sí' if writable else 'No'}`")
        else:
            lines.append("- **Carpeta destino**: aún no existe (se creará al exportar)")

    return "\n".join(lines)


class Max2RhinoDialog(QtWidgets.QDialog):
    """Main export window inside 3ds Max 2027."""

    _SETTINGS_ORG = "MAX2RHINO"
    _SETTINGS_APP = "ExporterDialog"

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent or _get_max_main_window())
        self.setObjectName("Max2RhinoDialog")
        self.setWindowTitle("Max2Rhino — Export to Rhino")
        self.setMinimumWidth(470)
        self.setStyleSheet(_DIALOG_STYLESHEET)
        self._last_output_dir: Optional[str] = None
        self._last_report_md_path: Optional[str] = None
        self._cancel_requested = False
        self._build_ui()
        self._load_settings()
        self._suggest_destination_from_max()
        self.adjustSize()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 14)

        # Header banner
        header_row = QtWidgets.QHBoxLayout()
        header_row.setSpacing(8)
        title_col = QtWidgets.QVBoxLayout()
        title_col.setSpacing(2)

        brand_row = QtWidgets.QHBoxLayout()
        brand_row.setSpacing(8)
        title = QtWidgets.QLabel("Max2Rhino")
        title.setObjectName("BrandTitle")
        badge = QtWidgets.QLabel(f"v{__version__}")
        badge.setObjectName("VersionBadge")
        brand_row.addWidget(title)
        brand_row.addWidget(badge)
        brand_row.addStretch(1)

        subtitle = QtWidgets.QLabel("3ds Max 2027 → Rhino 8 (.3dm editable + Textures/) · no modifica el .max")
        subtitle.setObjectName("BrandSubtitle")
        subtitle.setWordWrap(True)

        title_col.addLayout(brand_row)
        title_col.addWidget(subtitle)
        header_row.addLayout(title_col, 1)
        layout.addLayout(header_row)

        # Main compact card (destination + scope)
        main_card = QtWidgets.QFrame()
        main_card.setObjectName("MainCard")
        card_layout = QtWidgets.QVBoxLayout(main_card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(10)

        dest_label = QtWidgets.QLabel("DESTINO")
        dest_label.setObjectName("FieldLabel")
        dest_row = QtWidgets.QHBoxLayout()
        dest_row.setSpacing(8)
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText(r"<carpeta-destino>\Proyecto.3dm")
        browse_btn = QtWidgets.QPushButton("Examinar...")
        browse_btn.clicked.connect(self._browse_destination)
        dest_row.addWidget(self.path_edit, 1)
        dest_row.addWidget(browse_btn)

        scope_row = QtWidgets.QHBoxLayout()
        scope_row.setSpacing(14)
        scope_label = QtWidgets.QLabel("EXPORTAR:")
        scope_label.setObjectName("FieldLabel")
        self.radio_full = QtWidgets.QRadioButton("Escena completa")
        self.radio_sel = QtWidgets.QRadioButton("Solo selección")
        self.radio_full.setChecked(True)
        scope_row.addWidget(scope_label)
        scope_row.addWidget(self.radio_full)
        scope_row.addWidget(self.radio_sel)
        scope_row.addStretch(1)

        card_layout.addWidget(dest_label)
        card_layout.addLayout(dest_row)
        card_layout.addLayout(scope_row)
        layout.addWidget(main_card)

        # Primary CTA button
        self.export_btn = QtWidgets.QPushButton("Export to Rhino")
        self.export_btn.setObjectName("PrimaryExportButton")
        self.export_btn.setMinimumHeight(42)
        cursor_enum = getattr(QtCore.Qt, "CursorShape", QtCore.Qt)
        self.export_btn.setCursor(QtGui.QCursor(cursor_enum.PointingHandCursor))
        self.export_btn.setDefault(True)
        self.export_btn.clicked.connect(self._on_export_clicked)
        layout.addWidget(self.export_btn)

        # Live progress section (smooth real-time updates + cooperative Cancel; zero QThread)
        progress_col = QtWidgets.QVBoxLayout()
        progress_col.setSpacing(5)

        progress_row = QtWidgets.QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setObjectName("ExportProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setTextVisible(True)

        self.cancel_btn = QtWidgets.QPushButton("Cancelar")
        self.cancel_btn.setObjectName("CancelButton")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)

        progress_row.addWidget(self.progress_bar, 1)
        progress_row.addWidget(self.cancel_btn)
        progress_col.addLayout(progress_row)

        self.status_label = QtWidgets.QLabel("Listo para exportar.")
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setWordWrap(True)
        progress_col.addWidget(self.status_label)
        layout.addLayout(progress_col)

        # Post-export quick actions (shown after export / preview / diagnostics)
        self.result_actions = QtWidgets.QWidget()
        result_row = QtWidgets.QHBoxLayout(self.result_actions)
        result_row.setContentsMargins(0, 0, 0, 0)
        result_row.setSpacing(8)

        self.details_toggle_btn = QtWidgets.QPushButton("▸ Ver detalles")
        self.details_toggle_btn.setObjectName("SectionToggle")
        self.details_toggle_btn.setCheckable(True)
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

        # Collapsible details / report viewer
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(160)
        self.log_view.setVisible(False)
        layout.addWidget(self.log_view, 1)

        # Collapsible Advanced Options (collapsed by default)
        self.advanced_toggle_btn = QtWidgets.QPushButton("▸ Opciones avanzadas")
        self.advanced_toggle_btn.setObjectName("SectionToggle")
        self.advanced_toggle_btn.setCheckable(True)
        self.advanced_toggle_btn.toggled.connect(self._on_toggle_advanced)
        layout.addWidget(self.advanced_toggle_btn)

        self.advanced_panel = self._build_advanced_panel()
        self.advanced_panel.setVisible(False)
        layout.addWidget(self.advanced_panel)

    def _build_advanced_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QFrame()
        panel.setObjectName("AdvancedCard")
        panel_layout = QtWidgets.QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(10)

        units_row = QtWidgets.QHBoxLayout()
        units_lbl = QtWidgets.QLabel("UNIDADES:")
        units_lbl.setObjectName("FieldLabel")
        self.units_combo = QtWidgets.QComboBox()
        self.units_combo.addItem("Mantener unidades de 3ds Max", None)
        for u in ("Millimeters", "Centimeters", "Meters", "Inches", "Feet"):
            self.units_combo.addItem(u, u)
        units_row.addWidget(units_lbl)
        units_row.addWidget(self.units_combo, 1)
        panel_layout.addLayout(units_row)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)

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

        self.chk_zip = QtWidgets.QCheckBox("Crear .zip portable")
        self.chk_zip.setToolTip(
            "Empaqueta únicamente los .3dm, .vrmat, informes y Textures/ en un único archivo .zip listo para compartir."
        )
        self.chk_zip.setChecked(False)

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
            self.chk_zip,
        ]
        for idx, checkbox in enumerate(items):
            grid.addWidget(checkbox, idx // 2, idx % 2)
        panel_layout.addLayout(grid)

        tools_row = QtWidgets.QHBoxLayout()
        tools_row.setSpacing(8)
        self.preflight_btn = QtWidgets.QPushButton("Vista previa")
        self.preflight_btn.setToolTip(
            "Analiza la escena sin escribir archivos y muestra conteos, faltantes (incl. IES/HDRI), procedurales y UDIM."
        )
        self.preflight_btn.clicked.connect(self._on_preflight_clicked)

        self.diag_btn = QtWidgets.QPushButton("Diagnóstico")
        self.diag_btn.setToolTip("Comprueba rhino3dm, Pillow, versión de 3ds Max/V-Ray y permisos de escritura.")
        self.diag_btn.clicked.connect(self._on_diagnostics_clicked)

        self.reload_btn = QtWidgets.QPushButton("Reload Max2Rhino")
        self.reload_btn.setToolTip("Recarga los módulos Python del plugin sin reiniciar 3ds Max 2027.")
        self.reload_btn.clicked.connect(self._on_reload_clicked)

        tools_row.addWidget(self.preflight_btn)
        tools_row.addWidget(self.diag_btn)
        tools_row.addStretch(1)
        tools_row.addWidget(self.reload_btn)
        panel_layout.addLayout(tools_row)

        return panel

    def _suggest_destination_from_max(self) -> None:
        """Prefill destination filename from active `.max` scene while preserving the last folder."""
        stem = _get_active_max_scene_stem()
        if not stem:
            return
        current = self.path_edit.text().strip()
        if not current:
            self.path_edit.setText(f"{stem}.3dm")
            return
        parent = Path(current).parent
        if str(parent) and str(parent) != ".":
            self.path_edit.setText(str(parent / f"{stem}.3dm"))
        else:
            self.path_edit.setText(f"{stem}.3dm")

    def _set_status(self, message: str, state: str = "idle") -> None:
        self.status_label.setText(message)
        self.status_label.setProperty("state", state)
        style = self.status_label.style()
        if style is not None:
            style.unpolish(self.status_label)
            style.polish(self.status_label)

    def _update_progress(self, percent: int, message: str) -> None:
        self.progress_bar.setValue(max(0, min(100, int(percent))))
        self._set_status(message, state="idle")
        QtWidgets.QApplication.processEvents()

    def _on_cancel_clicked(self) -> None:
        self._cancel_requested = True
        self.cancel_btn.setEnabled(False)
        self._set_status("Cancelando exportación...", state="warn")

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
            export_zip_bundle=self.chk_zip.isChecked(),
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
                "zip_bundle": self.chk_zip,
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
            settings.setValue("zip_bundle", self.chk_zip.isChecked())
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
        self.diag_btn.setEnabled(not busy)
        self.reload_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.cancel_btn.setEnabled(busy)
        self.export_btn.setText("Exportando..." if busy else "Export to Rhino")
        if not busy:
            self._cancel_requested = False

    def _on_diagnostics_clicked(self) -> None:
        summary = collect_environment_diagnostics(self.path_edit.text())
        self.open_folder_btn.setVisible(bool(self._last_output_dir))
        self.open_report_btn.setVisible(bool(self._last_report_md_path))
        self._set_status("Diagnóstico completado.", state="ok")
        self._show_details(summary, expand=True)

    def _on_reload_clicked(self) -> None:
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
        self._cancel_requested = False
        self._set_busy(True)
        self.open_folder_btn.setVisible(bool(self._last_output_dir))
        self.open_report_btn.setVisible(bool(self._last_report_md_path))
        self._update_progress(5, "Analizando escena (solo lectura)...")
        try:
            from max2rhino.extraction.max_extractor import MaxSceneExtractor

            scene = MaxSceneExtractor().extract(
                options,
                progress_callback=lambda pct, msg: self._update_progress(int(pct * 1.8), msg),
                cancel_check=lambda: self._cancel_requested,
            )
            missing: list[str] = []
            procedural: list[str] = []
            udims: list[str] = []
            missing_lights: list[str] = []

            for mat in scene.materials.values():
                for tex in mat.textures:
                    if tex.is_procedural:
                        procedural.append(f"{mat.name}.{tex.slot} ({tex.procedural_type or 'procedural'})")
                    elif tex.source_path:
                        if detect_udim_pattern(tex.source_path) is not None:
                            udims.append(f"{mat.name}.{tex.slot}: {Path(tex.source_path).name}")
                        elif not Path(tex.source_path).is_file():
                            missing.append(f"{mat.name}.{tex.slot}: {tex.source_path}")

            for light in scene.lights:
                if light.ies_path and not Path(light.ies_path).is_file():
                    missing_lights.append(f"{light.name} (IES): {light.ies_path}")
                if light.dome_texture_path and not Path(light.dome_texture_path).is_file():
                    missing_lights.append(f"{light.name} (Dome HDRI): {light.dome_texture_path}")

            total_missing = len(missing) + len(missing_lights)
            lines = [
                "# Vista previa (solo lectura — no se escribió ningún archivo)",
                "",
                f"- **Escena origen**: `{scene.source_file or '(sin guardar)'}` ({scene.source_units})",
                f"- **Capas**: {len(scene.layers)} | **Grupos**: {len(scene.groups)}",
                f"- **Objetos**: {len(scene.objects)} | **Instancias (Bloques)**: {len(scene.instance_defs)}",
                f"- **Materiales**: {len(scene.materials)} | **Luces**: {len(scene.lights)} | **Cámaras**: {len(scene.cameras)}",
                f"- **Texturas faltantes (materiales)**: {len(missing)}",
                f"- **Archivos de luz faltantes (IES/HDRI)**: {len(missing_lights)}",
                f"- **Mapas procedurales**: {len(procedural)}",
                f"- **Texturas UDIM detectadas**: {len(udims)}",
            ]
            if missing:
                lines.extend(["", "## Texturas faltantes"] + [f"- `{m}`" for m in missing])
            if missing_lights:
                lines.extend(["", "## Archivos de luz faltantes (IES/HDRI)"] + [f"- `{m}`" for m in missing_lights])
            if procedural:
                lines.extend(["", "## Mapas procedurales"] + [f"- {p}" for p in procedural])
            if udims:
                lines.extend(["", "## Texturas UDIM"] + [f"- `{u}`" for u in udims])

            self.progress_bar.setValue(100)
            self._set_status(
                f"Vista previa: {len(scene.objects)} objeto(s), {len(scene.materials)} material(es), "
                f"{total_missing} faltante(s), {len(procedural)} procedural(es), {len(udims)} UDIM.",
                state="warn" if (total_missing or procedural) else "ok",
            )
            self._show_details("\n".join(lines), expand=True)
        except ExportCancelledError:
            self.progress_bar.setValue(0)
            self._set_status("Vista previa cancelada.", state="warn")
        except Exception as exc:
            self.progress_bar.setValue(0)
            self._set_status("Error durante la vista previa.", state="error")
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
        self._cancel_requested = False
        self._set_busy(True)
        self._update_progress(2, "Iniciando exportación...")
        try:
            pipeline = ExportPipeline()
            report: ExportReport = pipeline.run(
                options,
                progress_callback=self._update_progress,
                cancel_check=lambda: self._cancel_requested,
            )
            summary = render_markdown_report(report)

            out_dir = str(Path(report.output_3dm_path).parent)
            self._last_output_dir = out_dir
            report_md = Path(report.output_3dm_path).with_suffix(".report.md")
            self._last_report_md_path = str(report_md) if report_md.is_file() else None
            self.open_folder_btn.setVisible(Path(out_dir).is_dir())
            self.open_report_btn.setVisible(bool(self._last_report_md_path))

            has_warnings = bool(report.missing_textures or report.procedural_maps)
            if report.success:
                pair_info = (
                    f" + {Path(report.output_vray_3dm_path).name}"
                    if report.output_vray_3dm_path
                    else ""
                )
                zip_info = f" + {Path(report.zip_bundle_path).name}" if report.zip_bundle_path else ""
                self.progress_bar.setValue(100)
                self._set_status(
                    f"Exportado: {Path(report.output_3dm_path).name}{pair_info}{zip_info} + Textures/"
                    + (
                        f" · {len(report.missing_textures)} faltante(s), {len(report.procedural_maps)} procedural(es)"
                        if has_warnings
                        else ""
                    ),
                    state="warn" if has_warnings else "ok",
                )
            else:
                self._set_status("Exportación con errores. Revise los detalles.", state="error")
            self._show_details(summary, expand=(has_warnings or not report.success))
        except ExportCancelledError:
            self.progress_bar.setValue(0)
            self._set_status("Exportación cancelada (el archivo .max no se modificó).", state="warn")
        except Exception as exc:
            self.progress_bar.setValue(0)
            self._set_status("Error durante la exportación.", state="error")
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
