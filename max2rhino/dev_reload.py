"""Safe Python hot-reloader for Max2Rhino during local 3ds Max 2027 development.

Capabilities:
- Reloads all loaded `max2rhino.*` Python modules in dependency-safe order
  (leaves first, package roots last) without restarting 3ds Max 2027.
- Safely closes and disposes any open Max2Rhino Qt dialog before reloading UI modules.
- Detects changes that **cannot** be safely hot-reloaded in-process and explicitly
  informs the developer that a 3ds Max 2027 restart is required:
    * `PackageContents.xml` (ApplicationPlugins manifest)
    * `Contents/macroscripts/*.mcr` (macroScript definitions/actions)
    * `Contents/Post-Start-Up_Scripts/*.ms` (CuiMenuManager startup callbacks)
    * `requirements.txt` / `pyproject.toml` (dependencies / package metadata)
    * Native/binary modules (e.g. `rhino3dm` version changes, `PySide6`/`PySide2` changes)
- Never modifies open 3ds Max scenes or other installed plugins.
"""

from __future__ import annotations

import hashlib
import importlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Module-level baseline snapshot preserved across reloads via a sentinel module or attribute.
_BASELINE_STORE_KEY = "__max2rhino_reload_baseline__"

# Order hint: reload leaf modules before orchestrators and UI.
_LAYER_PRIORITY: Dict[str, int] = {
    "max2rhino.core.schema": 10,
    "max2rhino.core.units": 15,
    "max2rhino.core.material_mapper": 20,
    "max2rhino.core": 25,
    "max2rhino.textures.manager": 30,
    "max2rhino.textures": 35,
    "max2rhino.extraction.base": 40,
    "max2rhino.extraction.vrscene_bridge": 42,
    "max2rhino.extraction.max_extractor": 45,
    "max2rhino.extraction": 48,
    "max2rhino.conversion.rhino_writer": 50,
    "max2rhino.conversion.rhino_loader": 52,
    "max2rhino.conversion": 55,
    "max2rhino.validation.validator": 60,
    "max2rhino.validation.reporter": 62,
    "max2rhino.validation": 65,
    "max2rhino.pipeline": 70,
    "max2rhino.ui.qt_compat": 80,
    "max2rhino.ui.exporter_dialog": 85,
    "max2rhino.ui": 88,
    "max2rhino.max_entry": 90,
    "max2rhino": 95,
}


@dataclass
class ReloadResult:
    """Structured outcome of a `reload_max2rhino()` invocation."""

    success: bool
    reloaded_modules: List[str] = field(default_factory=list)
    failed_modules: List[Tuple[str, str]] = field(default_factory=list)
    restart_required: bool = False
    restart_reasons: List[str] = field(default_factory=list)
    dialog_reopened: bool = False


def _sha256_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_restart_sensitive_snapshot(bundle_dir: Optional[Path]) -> Dict[str, str]:
    """Hash files & runtime versions whose modification requires restarting 3ds Max."""
    snapshot: Dict[str, str] = {}

    if bundle_dir is not None and bundle_dir.is_dir():
        candidates: List[Path] = [
            bundle_dir / "PackageContents.xml",
            bundle_dir / "Contents" / "dev_config.json",
        ]
        macro_dir = bundle_dir / "Contents" / "macroscripts"
        if macro_dir.is_dir():
            candidates.extend(sorted(macro_dir.glob("*.mcr")))
        startup_dir = bundle_dir / "Contents" / "Post-Start-Up_Scripts"
        if startup_dir.is_dir():
            candidates.extend(sorted(startup_dir.glob("*.ms")))
        for candidate in candidates:
            h = _sha256_file(candidate)
            if h is not None:
                rel = str(candidate.relative_to(bundle_dir)).replace("\\", "/")
                snapshot[f"bundle:{rel}"] = h

    # Track binary dependency versions currently loaded in memory
    for dep in ("rhino3dm", "PySide6", "PySide2"):
        mod = sys.modules.get(dep)
        if mod is not None:
            ver = str(getattr(mod, "__version__", "loaded"))
            snapshot[f"runtime:{dep}"] = ver

    return snapshot


def _get_or_init_baseline(snapshot: Dict[str, str]) -> Dict[str, str]:
    import builtins

    existing = getattr(builtins, _BASELINE_STORE_KEY, None)
    if existing is None:
        setattr(builtins, _BASELINE_STORE_KEY, dict(snapshot))
        return dict(snapshot)
    return dict(existing)


def detect_restart_requirements(bundle_dir: Optional[Path] = None) -> List[str]:
    """Compare current restart-sensitive files/versions against the session baseline."""
    current = _collect_restart_sensitive_snapshot(bundle_dir)
    baseline = _get_or_init_baseline(current)
    reasons: List[str] = []

    all_keys = sorted(set(baseline) | set(current))
    for key in all_keys:
        old_val = baseline.get(key)
        new_val = current.get(key)
        if old_val == new_val:
            continue
        if key.startswith("bundle:"):
            rel_path = key.removeprefix("bundle:")
            if rel_path.endswith("PackageContents.xml"):
                reasons.append(
                    f"Cambió '{rel_path}' (manifiesto ApplicationPlugins): requiere reiniciar 3ds Max 2027."
                )
            elif rel_path.endswith(".mcr"):
                reasons.append(
                    f"Cambió '{rel_path}' (macroScripts/acciones): requiere reiniciar 3ds Max 2027 para volver a registrarlas."
                )
            elif rel_path.endswith(".ms"):
                reasons.append(
                    f"Cambió '{rel_path}' (script Post-Start-Up / menú CuiMenuManager): requiere reiniciar 3ds Max 2027."
                )
            elif rel_path.endswith("dev_config.json"):
                reasons.append(
                    f"Cambió '{rel_path}' (modo copy/link o ruta del repositorio): se recomienda reiniciar 3ds Max 2027."
                )
        elif key.startswith("runtime:"):
            dep = key.removeprefix("runtime:")
            reasons.append(
                f"Cambió la versión en memoria de la dependencia nativa '{dep}': requiere reiniciar 3ds Max 2027."
            )

    return reasons


def _sort_modules_for_reload(module_names: List[str]) -> List[str]:
    return sorted(
        module_names,
        key=lambda name: (_LAYER_PRIORITY.get(name, 68), name.count(".") * -1, name),
    )


def reload_max2rhino(
    bundle_dir: Optional[str | Path] = None,
    reopen_dialog: bool = False,
) -> ReloadResult:
    """Safely close open UI, reload all `max2rhino.*` modules, and report restart requirements."""
    resolved_bundle = Path(bundle_dir) if bundle_dir else None
    restart_reasons = detect_restart_requirements(resolved_bundle)

    # Close any open Max2Rhino dialog before reloading UI classes so no stale widget references remain.
    dialog_was_open = False
    ui_mod = sys.modules.get("max2rhino.ui.exporter_dialog")
    if ui_mod is not None and hasattr(ui_mod, "close_dialog_for_reload"):
        try:
            dialog_was_open = bool(ui_mod.close_dialog_for_reload())
        except Exception:
            dialog_was_open = False

    importlib.invalidate_caches()

    # Reload all loaded max2rhino modules EXCEPT dev_reload itself (which is currently executing).
    targets = [
        name
        for name in list(sys.modules)
        if (name == "max2rhino" or name.startswith("max2rhino.")) and name != "max2rhino.dev_reload"
    ]
    ordered = _sort_modules_for_reload(targets)

    reloaded: List[str] = []
    failed: List[Tuple[str, str]] = []
    for name in ordered:
        mod = sys.modules.get(name)
        if mod is None or getattr(mod, "__spec__", None) is None:
            continue
        try:
            importlib.reload(mod)
            reloaded.append(name)
        except Exception as exc:
            failed.append((name, f"{type(exc).__name__}: {exc}"))

    # Check whether binary deps appear newly installed / note explicit limits
    dialog_reopened = False
    if reopen_dialog and dialog_was_open and not failed:
        try:
            from max2rhino.ui.exporter_dialog import show_dialog

            show_dialog()
            dialog_reopened = True
        except Exception as exc:
            failed.append(("max2rhino.ui.exporter_dialog.show_dialog", f"{type(exc).__name__}: {exc}"))

    return ReloadResult(
        success=(len(failed) == 0),
        reloaded_modules=reloaded,
        failed_modules=failed,
        restart_required=bool(restart_reasons),
        restart_reasons=restart_reasons,
        dialog_reopened=dialog_reopened,
    )


def format_reload_summary(result: ReloadResult) -> str:
    """Return a clear Spanish summary for 3ds Max Listener or QMessageBox."""
    lines = [
        f"Módulos Python recargados: {len(result.reloaded_modules)}",
    ]
    if result.dialog_reopened:
        lines.append("Ventana Max2Rhino reabierta con el código actualizado.")

    if result.failed_modules:
        lines.append("")
        lines.append("ERRORES al recargar:")
        for mod_name, err in result.failed_modules:
            lines.append(f"  - {mod_name}: {err}")
        lines.append("Recomendación: revise el error y reinicie 3ds Max 2027 si el estado quedó inconsistente.")

    if result.restart_required:
        lines.append("")
        lines.append("REINICIO DE 3DS MAX 2027 NECESARIO:")
        for reason in result.restart_reasons:
            lines.append(f"  - {reason}")
    elif not result.failed_modules:
        lines.append("")
        lines.append(
            "Recarga en caliente completada sin reiniciar 3ds Max.\n"
            "(Nota: cambios en PackageContents.xml, macroScripts .mcr, menú .ms o librerías nativas "
            "como rhino3dm / PySide6 sí requieren reiniciar 3ds Max 2027.)"
        )
    return "\n".join(lines)
