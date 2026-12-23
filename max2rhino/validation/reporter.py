"""Render ExportReport to structured JSON and readable Markdown reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Tuple

from max2rhino.core.schema import ExportReport, IssueSeverity


def render_markdown_report(report: ExportReport) -> str:
    """Format an ExportReport as concise, clear Spanish Markdown."""
    status = "EXITO" if report.success else "CON ERRORES"
    lines = [
        f"# Informe de Exportación Max2Rhino — {status}",
        "",
        f"- **Escena Rhino nativa (`.3dm`)**: `{report.output_3dm_path}`",
    ]
    if report.output_vray_3dm_path:
        lines.append(f"- **Escena Rhino V-Ray (`_VRAY.3dm`)**: `{report.output_vray_3dm_path}`")
    if report.vrmat_path:
        lines.append(f"- **Biblioteca V-Ray (`.vrmat`)**: `{report.vrmat_path}`")
    lines.extend(
        [
            f"- **Carpeta de texturas compartida**: `{report.textures_dir}`",
            f"- **Archivo origen**: `{report.source_file or '(sintético / sin guardar)'}`",
            f"- **Unidades**: `{report.source_units}` → `{report.target_units}`",
            f"- **Modo**: `{'Solo selección' if report.selection_only else 'Escena completa'}`",
        ]
    )
    if report.vrscene_companion_path:
        lines.append(
            f"- **Companion `.vrscene`**: `{report.vrscene_companion_path}` "
            "(usar `File > Import` en Rhino para geometría editable; NO confundir con Proxy Scene)."
        )

    lines.extend(["", "## Estadísticas", ""])
    for key, val in report.stats.items():
        lines.append(f"- **{key}**: `{val}`")

    lines.extend(
        [
            "",
            "## Gestión de Texturas",
            "",
            f"- **Texturas copiadas/enlazadas**: {len(report.copied_textures)}",
            f"- **Texturas deduplicadas (mismo SHA-256)**: {len(report.deduplicated_textures)}",
            f"- **Colisiones de nombre resueltas**: {len(report.collisions_resolved)}",
            f"- **Texturas faltantes**: {len(report.missing_textures)}",
            f"- **Mapas procedurales no convertibles**: {len(report.procedural_maps)}",
        ]
    )

    if report.missing_textures:
        lines.extend(["", "### Texturas Faltantes", ""])
        for p in report.missing_textures:
            lines.append(f"- `{p}`")

    if report.procedural_maps:
        lines.extend(["", "### Mapas Procedurales Registrados", ""])
        for item in report.procedural_maps:
            lines.append(
                f"- Material `{item['material_name']}` · slot `{item['slot']}` · tipo `{item['procedural_type']}`"
            )

    if report.collisions_resolved:
        lines.extend(["", "### Colisiones Resueltas", ""])
        for item in report.collisions_resolved:
            lines.append(f"- `{item['original_name']}` → `{item['resolved_relative_path']}` (`{item['source_path']}`)")

    if report.validation:
        lines.extend(
            [
                "",
                "## Validación Automática `.3dm` (nativa)",
                "",
                f"- **Válido**: `{report.validation.get('valid')}` | **Variante**: `{report.validation.get('scene_variant')}`",
                f"- **Unidades leídas**: `{report.validation.get('units')}`",
                f"- **Mallas**: `{report.validation.get('meshes_count')}` | "
                f"**Instancias**: `{report.validation.get('instances_count')}` | "
                f"**Luces**: `{report.validation.get('lights_count')}` | "
                f"**NamedViews**: `{report.validation.get('named_views_count')}`",
                f"- **Polígonos**: `{report.validation.get('quads_count')}` quads | "
                f"`{report.validation.get('triangles_count')}` triángulos",
                f"- **Texturas verificadas en paquete**: `{len(report.validation.get('textures_checked', []))}`",
            ]
        )
        for err in report.validation.get("errors", []):
            lines.append(f"- **ERROR**: {err}")

    if report.validation_vray:
        lines.extend(
            [
                "",
                "## Validación Automática `_VRAY.3dm`",
                "",
                f"- **Válido**: `{report.validation_vray.get('valid')}` | **Variante**: `{report.validation_vray.get('scene_variant')}`",
                f"- **Polígonos**: `{report.validation_vray.get('quads_count')}` quads | "
                f"`{report.validation_vray.get('triangles_count')}` triángulos",
                f"- **Texturas verificadas en paquete compartido**: `{len(report.validation_vray.get('textures_checked', []))}`",
            ]
        )
        for err in report.validation_vray.get("errors", []):
            lines.append(f"- **ERROR**: {err}")

    if report.issues:
        lines.extend(["", "## Incidencias y Conversiones Aproximadas", ""])
        for issue in report.issues:
            badge = {
                IssueSeverity.ERROR: "ERROR",
                IssueSeverity.WARNING: "AVISO",
                IssueSeverity.INFO: "INFO",
            }[issue.severity]
            ctx = []
            if issue.object_name:
                ctx.append(f"obj=`{issue.object_name}`")
            if issue.material_name:
                ctx.append(f"mat=`{issue.material_name}`")
            ctx_str = f" ({', '.join(ctx)})" if ctx else ""
            lines.append(f"- **[{badge}] `{issue.code}`**{ctx_str}: {issue.message}")

    lines.append("")
    return "\n".join(lines)


def write_report_files(report: ExportReport) -> Tuple[Path, Path]:
    """Write `<name>.report.json` and `<name>.report.md` alongside the exported `.3dm`."""
    base = Path(report.output_3dm_path)
    json_path = base.with_suffix(".report.json")
    md_path = base.with_suffix(".report.md")
    json_path.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path
