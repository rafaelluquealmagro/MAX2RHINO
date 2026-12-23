# Estudio de Viabilidad y APIs Oficiales (Max2Rhino v0.1)

Este documento resume la investigación técnica de las APIs oficiales de **Autodesk**, **Chaos** y **McNeel** realizada antes de implementar el MVP.

## 1. Autodesk — 3ds Max 2027
- **Runtime Python**: Python **3.13** integrado con **`pymxs`** (API oficial; `MaxPlus` está eliminado desde versiones anteriores).
- **UI Qt**: **PySide6** (Qt 6, versión incluida en 3ds Max 2025–2027; 2022–2024 incluían PySide2). El módulo `max2rhino/ui/qt_compat.py` prioriza PySide6 con fallback a PySide2.
- **Precaución conocida en 3ds Max 2027**: Existe un reporte en los foros oficiales de Autodesk (noviembre 2026) sobre `DirtyNotificationEventMonitor` en `pymxs`, que puede degradar el rendimiento de llamadas Python frecuentes e inducir `RuntimeError` si un `QThread` secundario invoca MAXScript. Por ello, Max2Rhino ejecuta toda la extracción `pymxs` en el **hilo principal**.
- **Exportación no destructiva**: Se usa `snapshotAsMesh` (liberando la malla temporal con `delete`) y lectura de propiedades de nodos/materiales/capas/grupos sin alterar rutas activas, selección, modificadores ni estado de guardado del `.max`.

## 2. Chaos — V-Ray 7 (3ds Max ↔ Rhino)
- **Exportación en 3ds Max**: El comando MAXScript oficial `vrayExportVRScene` exporta geometría, luces, materiales, texturas y proxies a `.vrscene`. Soporta selección (`exportSelection` / opción de interfaz), formato HEX para mallas/transformaciones, `stripPaths` y archivos separados. En V-Ray 7 se añadió también `exportRegion`.
  - *Nota oficial*: `vrayExportVRScene` toma ajustes de render de V-Ray GPU cuando está activo; si no, usa valores por defecto.
- **Diferencia crítica en V-Ray for Rhino**:
  | Vía | Dónde está en Rhino | Editable | Qué conserva | Limitaciones |
  | --- | --- | --- | --- | --- |
  | **Proxy Scene** | `V-Ray > Objects > Import Proxy or VRScene` | **No** (solo referencia en render) | Render idéntico, luces solo on/off | Geometría y materiales NO editables; cámaras y ajustes de render ignorados. **No sirve como destino editable.** |
  | **V-Ray Scene Importer** | `File > Import > .vrscene` | **Sí** (modelo Rhino editable) | Geometría, asignaciones de materiales, placement de texturas, escala según unidades origen, instancias como bloques (V-Ray 6/7), conversión de bitmaps raw a disco, Proxy Meshes como proxies | No importa objetos especiales (p. ej. Fur); limitaciones con jerarquías/grupos/capas de 3ds Max, cámaras exactas y algunos mapas procedurales. |

## 3. McNeel — Rhino 8 / RhinoCommon / `rhino3dm`
- **Paquete oficial `rhino3dm 9.2.0`** (verificado en pruebas reales de escritura/lectura round-trip):
  - Permite generar archivos `.3dm` nativos **directamente desde Python** sin requerir una licencia de Rhino abierta durante la exportación desde 3ds Max.
  - Unidades exactas (`File3dm.Settings.ModelUnitSystem`, p. ej. `Millimeters`).
  - Capas anidadas (`Parent::Child`), grupos (`AllGroups`), `ObjectAttributes.Name`, `UserStrings` en documento, objetos y materiales.
  - Instancias reales mediante `InstanceDefinitions` + `InstanceReferenceGeometry` (`AddInstanceObject`).
  - Mallas con vértices, caras (triángulos/quads), normales y coordenadas UV (`TextureCoordinates`).
  - **Materiales por cara / Multimateriales**: El objeto `Mesh` nativo de Rhino no almacena asignaciones de material independientes por cara como lo hace `Brep`. Para conservar fidelidad sin perder asignaciones, Max2Rhino **divide las mallas con `Multi/Sub-Object` por `Material ID`** en sub-mallas agrupadas bajo el mismo grupo de Rhino y layer, registrando el ID y nodo origen en `UserStrings`.
  - **Rutas relativas de texturas**:
    - `SaveTextureBitmapsInFile = False` evita incrustar binarios duplicados en el `.3dm`.
    - Rhino y V-Ray for Rhino buscan automáticamente texturas relativas al directorio del `.3dm` y hasta 5 subniveles (por lo que `Textures/` funciona de forma portable).
    - **Hallazgo empírico en `rhino3dm 9.2.0`**: es imprescindible asignar tanto `Texture.FileName = "Textures/<archivo>"` como `FileReference.CreateFromFullAndRelativePaths("Textures/<archivo>", "Textures/<archivo>")` y llamar a `PhysicallyBased.SynchronizeLegacyMaterial()` para que los valores PBR, transformaciones UV y rutas relativas se serialicen correctamente sin filtrar rutas absolutas de origen.

## 4. Estrategia Técnica Seleccionada (Híbrida)
1. **Canal principal (MVP implementado)**: Extracción `pymxs` → IR neutral → `TextureManager` (copia a `Textures/`, SHA-256, colisiones, rutas relativas) → `Rhino3dmWriter` (`.3dm` v8 editable con PBR + metadatos JSON de V-Ray completos) → `Validator` + `ExportReport`.
2. **Canal complementario opcional (V-Ray nativo)**: `vrscene_bridge.py` prepara/ejecuta `vrayExportVRScene` como archivo acompañante `.vrscene` (claramente separado de `.3dm` y nunca confundido con Proxy Scene), junto con `rhino_loader.py` para ejecutar en Rhino 8 + V-Ray 7 la verificación o la importación editable vía `File > Import`.

## 5. Estado de Verificación
- **Verificado en entorno de desarrollo (Linux)**: `rhino3dm 9.2.0` lectura/escritura round-trip, unidades mm, capas anidadas, grupos, instancias, normales, UVs, división multi-material, materiales PBR (cristal, espejo, metal, roughness, bump, normal, opacidad, emisión), rutas relativas sin fuga de rutas absolutas, deduplicación SHA-256, resolución de colisiones, registro de texturas faltantes/procedurales y reubicación real de paquetes.
- **Pendiente de verificación en Windows (requiere host propietario)**: ejecución de `max_extractor.py`, `exporter_dialog.py` y `vrscene_bridge.py` dentro de **3ds Max 2027 + V-Ray 7**, apertura visual/renderizado del `.3dm` y del `.vrscene` editable en **Rhino 8 + V-Ray 7**.

## Referencias Oficiales
- Autodesk 3ds Max Python (`pymxs` / PySide6): https://blog.autodesk.io/porting-explode-geometry-to-python-life-after-maxplus/
- Autodesk Forums (`DirtyNotificationEventMonitor` en 3ds Max 2027): https://forums.autodesk.com/t5/3ds-max-programming-forum/3ds-max-2027-pymxs-dirtynotificationeventmonitor-makes-python/td-p/14354134
- Chaos Docs — V-Ray Scene Exporter (3ds Max): https://documentation.chaos.com/space/VMAX/113575461/V-Ray+Scene+Exporter
- Chaos Docs — V-Ray Scene Importer (Rhino, editable): https://documentation.chaos.com/space/VRHINO/116133534/V-Ray+Scene+Importer
- Chaos Docs — Proxy Scene (Rhino, no editable): https://documentation.chaos.com/space/VRHINO/116129837
- Chaos Docs — V-Ray 7 for Rhino: https://documentation.chaos.com/space/VRHINO/116129856/V-Ray+7
- Chaos Docs — V-Ray File Path Editor: https://documentation.chaos.com/space/VRHINO/116131886/V-Ray+File+Path+Editor
