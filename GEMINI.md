# GEMINI.md — Contexto para asistentes de IA en MAX2RHINO

Este repositorio implementa **Max2Rhino**, un plugin open source (licencia MIT) para exportar escenas de **3ds Max 2027 con V-Ray 7** hacia **Rhinoceros 8** (`.3dm` editable + subcarpeta `Textures/` portable).

## Lee primero
1. [AGENTS.md](AGENTS.md) — Reglas obligatorias, invariantes técnicos de 3ds Max 2027 y `rhino3dm 9.2.0`.
2. [PROJECT_MAP.md](PROJECT_MAP.md) — Mapa de módulos y flujo de datos.
3. [docs/FEASIBILITY_AND_APIS.md](docs/FEASIBILITY_AND_APIS.md) — Matriz de viabilidad y APIs oficiales de Autodesk, Chaos y McNeel.

## Reglas clave
- Alcance v0.1: únicamente `3ds Max → Rhino`. Sin SketchUp ni conversión inversa.
- No modificar nunca el archivo `.max` original ni las rutas activas de la sesión de 3ds Max.
- No confundir un V-Ray Proxy Scene (`.vrscene` no editable) con un archivo `.3dm` editable, ni presentar mallas como superficies NURBS.
- Todas las texturas (incluidas las referenciadas indirectamente en materiales compuestos) se copian a `<destino>/Textures/` con deduplicación SHA-256, resolución de colisiones sin sobrescribir, resolución original y rutas relativas.
- Registrar en el informe cualquier textura faltante, mapa procedural o conversión aproximada; nunca omitir silenciosamente.
- **Nunca incluir datos personales, nombres de usuario, rutas locales absolutas ni referencias a carpetas privadas** en código, pruebas, scripts, commits ni documentación; usar siempre placeholders (`<ruta-del-repo>`, `<carpeta-destino>`) o autodetección dinámica (`$PSScriptRoot`, `getSourceFileName()`).
- No subir escenas de clientes, texturas comerciales ni credenciales; usar únicamente assets sintéticos.
- Distinguir siempre con total honestidad entre pruebas verificadas (p. ej. round-trip `rhino3dm` en Linux) y pruebas pendientes en Windows (3ds Max 2027 + V-Ray 7 + Rhino 8).

## Comandos habituales
- Ejecutar pruebas: `pytest -v`
- Generar escena sintética de demostración: `python3 scripts/build_synthetic_demo.py --output dist/demo_scene`
