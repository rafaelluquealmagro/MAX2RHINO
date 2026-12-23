# MAX2RHINO

Herramienta open source (licencia MIT) para exportar escenas de **Autodesk 3ds Max 2027 con V-Ray 7** a archivos **`.3dm` editables de Rhinoceros 8**, acompañada de una subcarpeta portable **`Textures/`** con rutas relativas y un informe automático de incidencias y conversiones aproximadas.

> **Alcance de la versión v0.1**: únicamente **`3ds Max → Rhino`**. No incluye SketchUp ni la conversión inversa (`Rhino → 3ds Max`).

---

## Arquitectura híbrida y doble salida (`.3dm` nativo + `_VRAY.3dm`)

Antes de implementar el exportador se estudiaron las APIs oficiales de Autodesk, Chaos y McNeel (detalle completo en [`docs/FEASIBILITY_AND_APIS.md`](docs/FEASIBILITY_AND_APIS.md)):

1. **Doble escena `.3dm` compartiendo una única carpeta `Textures/` en la raíz** (activada por defecto):
   Al elegir `<carpeta>/<Proyecto>.3dm`, Max2Rhino genera:
   - **`<Proyecto>.3dm`**: materiales **nativos de Rhino** (`PhysicallyBased` PBR calibrados para visor/render nativo).
   - **`<Proyecto>_VRAY.3dm`**: mismas **capas, nombres, polígonos, unidades, instancias, luces y cámaras**, con metadatos completos de V-Ray (`Max2Rhino.VRaySourceJSON`, `Max2Rhino.MaterialMode = "vray_variant"`, `Max2Rhino.VRayMatLibraryRef`) y referencia a `<Proyecto>.vrmat`.
   - **`<Proyecto>.vrmat`**: biblioteca XML portable de Chaos (`MtlSingleBRDF` + `BRDFVRayMtl` + `TexBitmap`/`BitmapBuffer`) con rutas relativas `Textures/<archivo>` (sin rutas absolutas de origen).
   - **Nota honesta sobre V-Ray nativo en `.3dm`**: `rhino3dm` fuera de Rhino no emite blobs binarios cerrados `RenderMaterial` de Chaos; por ello se incluye [`scripts/rhino_apply_vray_materials.py`](scripts/rhino_apply_vray_materials.py) para cargar `<Proyecto>.vrmat` dentro de **Rhino 8 + V-Ray 7** sobre `<Proyecto>_VRAY.3dm` (verificación pendiente en Windows).
   - **Polígonos tal cual en 3ds Max**:
     - En `Editable_Poly` sin modificadores, `max_extractor.py` lee directamente vía `rt.polyop` (sin copiar nodos ni tocar undo).
     - En mallas con modificadores / primitivas, usa `snapshotAsMesh` + reconstrucción de quads por aristas ocultas (`not rt.getEdgeVis`).
     - Los **quads y triángulos** se escriben nativamente en Rhino `Mesh.Faces` (sin triangular quads).
     - `rhino3dm 9.2.0` no expone escritura directa de n-gons (5+ lados), por lo que los n-gons se descomponen priorizando quads nativos + como máximo 1 triángulo y se registran en `UserStrings` (`Max2Rhino.OriginalNgonCount`) y en el informe (`NGON_DECOMPOSED_TO_QUADS_TRIS`).
   - **Materiales `Multi/Sub-Object`**: se dividen por `Material ID` en sub-mallas agrupadas bajo el mismo grupo de Rhino y capa.
   - **Mallas reales**: nunca se presenta una malla como superficie NURBS.

2. **Canal complementario opcional (`.vrscene` nativo de V-Ray 7)**
   `max2rhino/extraction/vrscene_bridge.py` prepara/ejecuta `vrayExportVRScene` con solo flags verificados (`stripPaths`, `separateFiles`, `exportLights`, `exportNodes`, `prefix`).
   - **No confundir**:
     - `V-Ray > Objects > Import Proxy or VRScene` → **Proxy Scene** (solo referencia en render, **NO editable**).
     - `File > Import > .vrscene` → **V-Ray Scene Importer** (modelo Rhino **editable**).

---

## Gestión obligatoria de texturas

Ambas escenas (`.3dm` nativa y `_VRAY.3dm`) y el `.vrmat` comparten **una sola carpeta `Textures/`** en la misma raíz:

```text
<carpeta-destino>\Proyecto.3dm
<carpeta-destino>\Proyecto_VRAY.3dm
<carpeta-destino>\Proyecto.vrmat
<carpeta-destino>\Proyecto.report.json
<carpeta-destino>\Proyecto.report.md
<carpeta-destino>\Textures\albedo.png
<carpeta-destino>\Textures\albedo_2.png
```

- Copia todos los bitmaps referenciados directa o indirectamente (incluidos mapas anidados dentro de `ColorCorrection`, `Composite`, `VRayNormalMap`, `VRayBlendMtl`, `Multi/Sub-Object`, `Dome` y perfiles `IES`).
- **Deduplicación por SHA-256**: dos rutas con el mismo contenido comparten un único archivo en `Textures/`.
- **Resolución de colisiones sin sobrescribir**: si dos texturas distintas comparten nombre (p. ej. `albedo.png`), la segunda se renombra a `albedo_2.png` y se registra en el informe.
- **Resolución original intacta**: copia binaria byte a byte (`shutil.copy2`).
- **Inversión automática opcional `glossiness → roughness` solo para nativo**: cuando Pillow está disponible y el material V-Ray no usa `use_roughness`, se genera `<stem>_roughness.png` en `Textures/` exclusivamente para `<Proyecto>.3dm`. La textura original de glossiness permanece intacta para `_VRAY.3dm` y `.vrmat`. Si Pillow no está instalado, registra aviso sin fallar.
- **Detección UDIM y formatos especiales**: detecta tokens `<UDIM>`/`%04d` o secuencias `1001..1999`, copia los tiles a `Textures/` y registra avisos explícitos para UDIM, `.exr`, `.hdr` y `.tx` en el visor nativo de Rhino.
- **Rutas relativas portables**: `SaveTextureBitmapsInFile = False`, `Texture.FileName = "Textures/<archivo>"` y `FileReference.CreateFromFullAndRelativePaths("Textures/<archivo>", "Textures/<archivo>")`. No filtra rutas absolutas originales de 3ds Max.
- **Sin omisiones silenciosas**: los archivos faltantes y mapas procedurales (`VRayDirt`, `Noise`, etc.) se listan siempre en el informe `.report.json` y `.report.md`.

---

## Estructura del repositorio

Ver mapa detallado en [`PROJECT_MAP.md`](PROJECT_MAP.md) y directrices de desarrollo en [`AGENTS.md`](AGENTS.md) / [`GEMINI.md`](GEMINI.md).

```text
max2rhino/
├── core/          # IR neutral (schema.py), unidades (units.py), mapeo V-Ray -> PBR (material_mapper.py)
├── textures/      # TextureManager (copia, SHA-256, colisiones, UDIM, EXR/HDR/TX) + glossiness.py
├── extraction/    # max_extractor.py (pymxs no destructivo) + polygon_utils.py (quads, UV seams, SG normals) + vrscene_bridge.py
├── conversion/    # rhino_writer.py (rhino3dm v8) + vrmat_writer.py + rhino_loader.py
├── validation/    # validator.py (integridad y prueba de reubicación) + reporter.py (JSON/MD)
├── ui/            # qt_compat.py (PySide6 + fallback PySide2) + exporter_dialog.py (QProgressBar, Vista previa, QSettings)
├── __main__.py    # CLI: version, validate, validate-dual
├── pipeline.py    # Orquestador completo ExportPipeline
└── max_entry.py   # Punto de entrada dentro de 3ds Max 2027
scripts/
├── install-dev.ps1              # Instalación aislada ApplicationPlugins
├── update-dev.ps1               # Actualización revisada con backup y rollback
├── uninstall-dev.ps1            # Desinstalación segura solo de Max2Rhino.bundle
├── Max2Rhino_Install.ms         # Macroscript opcional para 3ds Max 2027
├── rhino_verify_scene.py        # Verificación dentro de Rhino 8
├── rhino_apply_vray_materials.py # Carga de .vrmat y enlace por Max2Rhino.VRayMatAssetUrl
└── build_synthetic_demo.py      # Generador de la escena sintética de 1.000 mm + prueba de reubicación
tests/                           # Suite pytest con assets sintéticos generados en memoria con Pillow
```

---

## Instalación

### Requisitos
- **3ds Max 2027** (Python 3.13 + `pymxs` + `PySide6`) con **V-Ray 7** (opcional para el `.vrscene` acompañante).
- **Rhinoceros 8** (y opcionalmente **V-Ray 7 for Rhino**).
- Dependencia Python en el intérprete de 3ds Max (y para pruebas fuera de Max):

```bash
pip install -r requirements.txt
```

Para ejecutar el paquete de pruebas automatizadas:

```bash
pip install ".[dev]"
pytest -v
```

### CLI de validación portable
```bash
python -m max2rhino version
python -m max2rhino validate <carpeta-destino>/Proyecto.3dm --units Millimeters
python -m max2rhino validate-dual <carpeta-destino>/Proyecto.3dm <carpeta-destino>/Proyecto_VRAY.3dm --vrmat <carpeta-destino>/Proyecto.vrmat --units Millimeters --relocate
```

### Uso dentro de 3ds Max 2027 (desarrollo con ApplicationPlugins)
Para desarrolladores en Windows, se incluye el paquete oficial **Autodesk ApplicationPlugins** (`packaging/Max2Rhino.bundle`) con scripts de instalación, actualización segura, desinstalación y recarga en caliente. Consulte la guía completa en [`docs/DEV_INSTALL_WINDOWS.md`](docs/DEV_INSTALL_WINDOWS.md).

```powershell
# Desde la carpeta donde haya clonado el repositorio (<ruta-del-repo>):
# Instalar únicamente Max2Rhino.bundle en %APPDATA%\Autodesk\ApplicationPlugins
powershell -ExecutionPolicy Bypass -File .\scripts\install-dev.ps1

# Actualizar desde un tag/commit revisado (exige árbol limpio, valida, hace backup y rollback)
powershell -ExecutionPolicy Bypass -File .\scripts\update-dev.ps1 -TargetRef <tag_o_commit>

# Restaurar la versión anterior si fuera necesario
powershell -ExecutionPolicy Bypass -File .\scripts\update-dev.ps1 -Rollback

# Desinstalar únicamente Max2Rhino.bundle (guarda backup salvo -SkipBackup)
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall-dev.ps1
```

Una vez reiniciado 3ds Max 2027 tras la primera instalación, aparecerá el menú **`Max2Rhino`** con:
- **`Export to Rhino`**: abre el diálogo (destino `.3dm`, escena completa/selección, **Vista previa** de solo lectura, barra de progreso en el hilo principal, persistencia `QSettings`, botones **Export to Rhino**, **Reload Max2Rhino**, **Abrir carpeta** y **Abrir informe**). El archivo `.max` nunca se modifica.
- **`Reload Max2Rhino`**: recarga los módulos Python sin reiniciar 3ds Max cuando es viable y avisa expresamente si un cambio requiere reiniciar (`PackageContents.xml`, `.mcr`, `.ms`, `dev_config.json`, `requirements.txt` o librerías nativas como `rhino3dm`/`PySide6`). También está disponible como botón dentro del diálogo.

También puede lanzarse manualmente con [`scripts/Max2Rhino_Install.ms`](scripts/Max2Rhino_Install.ms) o `python.ExecuteFile "<ruta>\max2rhino\max_entry.py"`.

### Verificación dentro de Rhino 8
1. Traslade únicamente `<Proyecto>.3dm` (y `<Proyecto>_VRAY.3dm` + `<Proyecto>.vrmat`) y la carpeta `Textures/` a otra ubicación o equipo.
2. Abra `<Proyecto>.3dm` en Rhino 8.
3. Ejecute `_RunPythonScript` con [`scripts/rhino_verify_scene.py`](scripts/rhino_verify_scene.py) para comprobar unidades, conteos de objetos/bloques/capas y que todas las texturas relativas existen junto al archivo.

---

## Generar la escena sintética de demostración (1.000 mm)

```bash
python3 scripts/build_synthetic_demo.py --output dist/synthetic_demo
```

Genera exclusivamente assets sintéticos (sin escenas de clientes ni texturas comerciales):
- Cubo de cristal V-Ray de `1000 × 1000 × 1000 mm`.
- Dos objetos repetidos (`Panel_Repeated_A`, `Panel_Repeated_B`) instanciando una única definición de bloque.
- Textura bitmap sintética `Textures/albedo.png` enlazada con ruta relativa.
- Cámara `VRayPhysicalCamera` exportada como `NamedView`.
- Ejecuta automáticamente una prueba de reubicación en un directorio temporal aislado.

---

## Estado real de verificación (verificado vs. pendiente)

### Verificado en este entorno (Linux, Python 3.12.16, `rhino3dm 9.2.0`, `pytest 9.2.0`)
- Suite `pytest -v`: **22/22 pruebas superadas (1,29 s)**:
  - `test_improvements.py`: división de costuras UV conservando quads (`expand_uv_seams`), cálculo de normales con aristas duras y suavizadas desde smoothing groups (`compute_normals_from_smoothing_groups`), alineación canónica entre `<Asset url>` de `.vrmat` y `Max2Rhino.VRayMatAssetUrl` en `_VRAY.3dm` (nombres con espacios, acentos y duplicados), inversión automática `glossiness → roughness` exclusiva para `<Nombre>.3dm` (original intacto para `_VRAY.3dm`/`.vrmat`), detección y copia de tiles UDIM + avisos `.exr`/`.tx`, y prueba CLI `python -m max2rhino validate-dual --relocate`.
  - `test_dual_export.py`: evita doble sufijo `_VRAY_VRAY.3dm`, reconstrucción de quads desde aristas ocultas (respetando `Material ID` y aristas visibles), generación dual `<Nombre>.3dm` + `<Nombre>_VRAY.3dm` + `<Nombre>.vrmat` con idénticas capas/nombres/quads (`6 quads, 0 triángulos` en el cubo de 1.000 mm), descomposición de pentágono n-gon en `1 quad + 1 triángulo`, rutas relativas sin fugas en `.vrmat` y reubicación dual tras borrar carpetas originales.
  - `test_dev_packaging.py`: esquema XML de `PackageContents.xml` para 3ds Max 2027, verificación de rutas de componentes, macroScripts `Max2RhinoExport`/`Max2RhinoReload`, menú `#cuiRegisterMenus`, invariantes de seguridad (y ausencia de rutas personales) en `install-dev.ps1`/`update-dev.ps1`/`uninstall-dev.ps1` y recarga real `reload_max2rhino()` + detección explícita de reinicio requerido.
  - `test_material_mapper.py`: cristal, espejo, metal, roughness, normal map, aviso de inversión de glossiness cuando no hay mapa invertido disponible.
  - `test_textures.py`: copia byte a byte manteniendo resolución original (`256×256` y `128×128`), deduplicación SHA-256, resolución de colisión `albedo.png` → `albedo_2.png` sin sobrescribir, registro de textura faltante y mapa procedural `VRayDirt`.
  - `test_rhino_export.py`: round-trip real `.3dm` v8 de la escena sintética de `1.000 mm`, conversión `mm → m`, capas anidadas (`Architecture::Glazing`, `Architecture::Panels`), grupos, normales, UVs, 2 instancias compartiendo 1 bloque, división `Multi/Sub-Object` por Material ID en 2 sub-mallas agrupadas, placeholder de proxy `.vrmesh`, 3 luces y 1 `NamedView`.
  - `test_relocation.py`: reubicación del paquete `.3dm` + `Textures/` tras **eliminar por completo** las carpetas originales de texturas y exportación; validación positiva con cero rutas absolutas filtradas.
  - `test_vrscene_bridge.py`: generación de comando MAXScript `vrayExportVRScene` con flags documentados.
- `python3 scripts/build_synthetic_demo.py --output dist/synthetic_demo`: éxito (`Proyecto_1000mm.3dm`, `Proyecto_1000mm_VRAY.3dm`, `Proyecto_1000mm.vrmat`, `Textures/albedo.png`, `Proyecto_1000mm.report.json`, `Proyecto_1000mm.report.md`, `Dual relocation: valid=True, native_quads=12, vray_quads=12`).
- `python3 -m max2rhino validate-dual ... --relocate`: éxito (`"valid": true`, `"pair_errors": []`).
- Compilación sintáctica (`python3 -m compileall -q max2rhino scripts tests packaging/Max2Rhino.bundle/Contents/python`): sin errores.
- Corrección de bug detectado por los tests: `f.Layers.AddDefaultLayer("Default", (0, 0, 0, 255))` en `rhino3dm 9.2.0` para escenas sin capas explícitas.

### Pendiente de verificación en Windows (requiere host propietario con licencias)
- Ejecución real de `scripts/install-dev.ps1`, `scripts/update-dev.ps1` y `scripts/uninstall-dev.ps1` en Windows PowerShell (`pwsh` no está instalado en esta VM Linux; CI en GitHub Actions valida parseo y `-DryRun`), incluida comprobación de backup y `-Rollback`.
- Carga automática del bundle `Max2Rhino.bundle`, aparición del menú `Max2Rhino` (`#cuiRegisterMenus`), ejecución de `Reload Max2Rhino`, diálogo con `Vista previa` / `QProgressBar` / `QSettings` y lectura directa `polyop` (con `smoothing groups` y costuras UV) / `getEdgeVis` dentro de **Autodesk 3ds Max 2027 + V-Ray 7** (comprobando el estado intacto del `.max` y rendimiento bajo `DirtyNotificationEventMonitor`).
- Carga real de `<Proyecto>.vrmat` sobre `<Proyecto>_VRAY.3dm` y enlace automático de materiales mediante [`scripts/rhino_apply_vray_materials.py`](scripts/rhino_apply_vray_materials.py) dentro de **Rhinoceros 8 + V-Ray 7 for Rhino**.
- Exportación real del archivo `.vrscene` acompañante con `vrayExportVRScene` en V-Ray 7 y su importación editable mediante `File > Import` en Rhino 8.
- **Apertura visual, inspección de materiales y renderizado en Rhinoceros 8 + V-Ray 7 for Rhino** de ambas escenas (`Proyecto_1000mm.3dm` y `Proyecto_1000mm_VRAY.3dm`) trasladadas con su carpeta `Textures/`.

---

## Limitaciones conocidas (v0.1)
- Los mapas procedurales de 3ds Max / V-Ray (`Noise`, `VRayDirt`, `Falloff`, etc.) no se hornean (bake) automáticamente; se registran en el informe.
- Los materiales compuestos (`VRayBlendMtl`, `VRay2SidedMtl`) se aproximan a un único material PBR base en el `.3dm` (los parámetros originales quedan guardados en `UserStrings` y se puede usar el `.vrscene` acompañante).
- Si Pillow no está instalado en el Python de 3ds Max 2027, los mapas `reflection_glossiness` en modo glossiness no se invierten automáticamente y se emite un aviso para revisión manual.
- Las secuencias UDIM y texturas `.exr`/`.hdr`/`.tx` se copian íntegras, pero el visor nativo de Rhino no muestra `.tx` y puede requerir ajustes de UDIM/exposición (V-Ray 7 los gestiona de forma nativa).
- Luces V-Ray avanzadas (`Dome`, `IES`, `Sphere`, `Mesh`, `Disc`) se aproximan como luces puntuales en la tabla nativa de Rhino; sus metadatos y archivos HDR/IES relativos se copian y registran en `UserStrings`.
- Los proxies V-Ray (`.vrmesh`, `.vrscene`) se exportan como placeholders de bounding box con la ruta original en `UserStrings`, nunca como mallas completas editables.
- No se incluyen SketchUp ni la conversión inversa (`Rhino → 3ds Max`).

---

## Licencia
MIT — consulte [`LICENSE`](LICENSE).
