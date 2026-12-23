# Guía de Instalación y Actualización Local (Windows · 3ds Max 2027)

Flujo oficial para desarrolladores en Windows usando el sistema aislado **Autodesk ApplicationPlugins** (`%APPDATA%\Autodesk\ApplicationPlugins\Max2Rhino.bundle`). Los scripts detectan automáticamente la carpeta donde se clonó el repositorio (`<ruta-del-repo>`).

> **Garantías de seguridad**
> - Instala y actualiza **únicamente** la carpeta `Max2Rhino.bundle`; nunca sobrescribe ni borra otros plugins.
> - Nunca modifica escenas `.max` abiertas ni rutas de proyecto activas.
> - Conserva copia de seguridad automática de la versión anterior en `%LOCALAPPDATA%\Max2Rhino\backups\`.
> - Nunca actualiza automáticamente desde ramas públicas sin revisión: `update-dev.ps1` exige árbol Git limpio, referencia explícita revisada (`-TargetRef`) y confirmación.

---

## 1. Estructura del paquete (`ApplicationPlugins`)

```text
%APPDATA%\Autodesk\ApplicationPlugins\Max2Rhino.bundle\
├── PackageContents.xml                                  # Manifiesto oficial (3ds Max 2027, Win64)
└── Contents\
    ├── dev_config.json                                  # Generado por install-dev.ps1 (modo copy/link, commit)
    ├── macroscripts\
    │   └── Max2Rhino.mcr                                # Acciones Max2RhinoExport y Max2RhinoReload
    ├── Post-Start-Up_Scripts\
    │   └── Max2Rhino_SetupMenu.ms                       # Menú "Max2Rhino" vía #cuiRegisterMenus
    └── python\
        ├── launch_entry.py                              # Lanzador del diálogo
        ├── reload_entry.py                              # Recarga segura de módulos Python
        └── max2rhino\                                   # Copia aislada (omitida si se usa -DevLink)
```

---

## 2. Instalación inicial (`install-dev.ps1`)

Clone el repositorio en una carpeta local (`<ruta-del-repo>`) y abra PowerShell dentro de ella:

```powershell
# Opción A (recomendada): paquete aislado (copia segura dentro del bundle)
powershell -ExecutionPolicy Bypass -File .\scripts\install-dev.ps1

# Opción B (iteración rápida): -DevLink carga directamente desde la carpeta del repositorio
powershell -ExecutionPolicy Bypass -File .\scripts\install-dev.ps1 -DevLink
```

### Parámetros útiles
- `-RepoRoot`: ruta al repositorio (por defecto se detecta automáticamente desde la ubicación del script).
- `-InstallRoot`: carpeta ApplicationPlugins destino (por defecto `%APPDATA%\Autodesk\ApplicationPlugins`).
- `-DevLink`: permite editar archivos `.py` en `<ruta-del-repo>` y aplicar cambios con **Reload Max2Rhino** sin volver a copiar.
- `-InstallDependencies`: instala `rhino3dm` en el Python integrado de 3ds Max 2027 (`C:\Program Files\Autodesk\3ds Max 2027\Python\python.exe`). Si no se indica, el script solo comprueba y muestra el comando manual.
- `-MaxPythonExe`: ruta alternativa al `python.exe` de 3ds Max 2027 si está instalado en otra unidad.
- `-DryRun`: valida `PackageContents.xml`, rutas de componentes y sintaxis Python sin copiar archivos.

> **Primera instalación**: reinicie **3ds Max 2027** una vez para que descubra `Max2Rhino.bundle` y registre el menú superior **Max2Rhino** (`Export to Rhino` y `Reload Max2Rhino`).

---

## 3. Actualización segura desde cambios revisados (`update-dev.ps1`)

`update-dev.ps1` **no** hace `git pull` automático desde cualquier rama pública. El flujo obligatorio es:

1. Revise el commit, PR o tag en GitHub antes de actualizar.
2. Asegúrese de no tener cambios locales sin guardar en su copia del repositorio.
3. Ejecute el actualizador indicando el **commit SHA, tag o rama revisada**:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\update-dev.ps1 -TargetRef v0.1.1
```

Qué hace el script paso a paso:
1. Comprueba `git status --porcelain`; si hay cambios locales sin guardar, **aborta**.
2. Ejecuta `git fetch --tags origin` (solo lectura).
3. Muestra los commits entrantes (`git log --oneline`) y el resumen de archivos (`git diff --stat`) y **pide confirmación interactiva** `[y/N]` antes de avanzar (en automatización ya revisada existe `-ConfirmReviewed`).
4. Aplica exclusivamente `git merge --ff-only`.
5. Valida `PackageContents.xml`, sintaxis Python (`compileall`) y ejecuta `pytest` (omisible solo con `-SkipTests`).
6. Crea backup de la versión anterior en `%LOCALAPPDATA%\Max2Rhino\backups\Max2Rhino.bundle_<UTC>` y actualiza **únicamente** `Max2Rhino.bundle`. Si algo falla, **restaura automáticamente** el backup.
7. Analiza los archivos modificados e indica expresamente si puede usar **Reload Max2Rhino** o si **debe reiniciar 3ds Max 2027**.

### Restaurar una versión anterior (`-Rollback`)
```powershell
# Restaura automáticamente la copia más reciente
powershell -ExecutionPolicy Bypass -File .\scripts\update-dev.ps1 -Rollback

# O restaurar una copia concreta
powershell -ExecutionPolicy Bypass -File .\scripts\update-dev.ps1 -Rollback -BackupPath "$env:LOCALAPPDATA\Max2Rhino\backups\Max2Rhino.bundle_YYYYMMDDTHHMMSSZ"
```

### Desinstalación segura (`uninstall-dev.ps1`)
Elimina **únicamente** `Max2Rhino.bundle` de `%APPDATA%\Autodesk\ApplicationPlugins` y crea un respaldo previo en `%LOCALAPPDATA%\Max2Rhino\backups\` salvo que se pase `-SkipBackup`:

```powershell
# Vista previa sin borrar nada
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall-dev.ps1 -DryRun

# Desinstalar conservando respaldo
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall-dev.ps1
```

---

## 4. Recarga en caliente (`Reload Max2Rhino`)

Durante el desarrollo puede recargar los módulos Python de Max2Rhino de dos formas:
- Desde el menú superior de 3ds Max: **`Max2Rhino → Reload Max2Rhino`**.
- Desde el botón **`Reload Max2Rhino`** dentro de la propia ventana de exportación.

El recargador ([`max2rhino/dev_reload.py`](../max2rhino/dev_reload.py)) cierra de forma segura el diálogo abierto, recarga todos los módulos `max2rhino.*` en orden de dependencias (hojas primero, orquestador y UI al final) y vuelve a abrir la ventana si estaba abierta.

### ¿Cuándo NO basta con recargar y es obligatorio reiniciar 3ds Max 2027?
Tanto `Reload Max2Rhino` como `update-dev.ps1` lo detectan y avisan expresamente cuando cambia alguno de estos elementos:
- `PackageContents.xml` (manifiesto de ApplicationPlugins).
- `Contents/macroscripts/*.mcr` (definición de acciones/macroScripts).
- `Contents/Post-Start-Up_Scripts/*.ms` (registro del menú `CuiMenuManager`).
- `Contents/dev_config.json` (cambio entre modo `copy` y `DevLink` o cambio de ruta del repo).
- `requirements.txt` / `pyproject.toml` o versiones de librerías nativas/binarias en memoria (`rhino3dm`, `PySide6`, `PySide2`).

---

## 5. Lista de verificación local en 3ds Max 2027
1. Ejecutar `install-dev.ps1 -DryRun` y confirmar que `PackageContents.xml` y sintaxis validan sin errores.
2. Ejecutar `install-dev.ps1` (y `-InstallDependencies` si falta `rhino3dm`).
3. Abrir 3ds Max 2027 y confirmar que aparece el menú **Max2Rhino** junto a **Help** con:
   - `Export to Rhino`
   - `Reload Max2Rhino`
4. Comprobar en **Scripting Listener** que no hay errores de carga del bundle ni de otros plugins.
5. Abrir una escena de prueba, ejecutar `Export to Rhino` (probar también **Vista previa**) y verificar que el archivo `.max` original no se marca como modificado (`*`).
6. Editar un texto en un módulo `.py` (en modo `-DevLink` o tras `update-dev.ps1`), pulsar **`Reload Max2Rhino`** y comprobar que el cambio se refleja sin reiniciar Max.
7. Comprobar que `%LOCALAPPDATA%\Max2Rhino\backups\` contiene la copia anterior tras una actualización y que `-Rollback` restaura sin tocar otros plugins.

---

## 6. Estado de verificación
- **Verificado en Linux (`pytest -v`) y CI**: estructura y esquema XML de `PackageContents.xml` (compatible con 3ds Max 2027), existencia de todos los `ComponentEntry`, contenido de `Max2Rhino.mcr` y `Max2Rhino_SetupMenu.ms`, invariantes de seguridad en `install-dev.ps1` / `update-dev.ps1` / `uninstall-dev.ps1` (incluido parseo y `-DryRun` en Windows CI) y funcionamiento real de `reload_max2rhino()` + detección explícita de reinicio requerido.
- **Pendiente en Windows**: ejecución real de `install-dev.ps1`, `update-dev.ps1` y `uninstall-dev.ps1` con instalación completa y verificación en vivo de carga del bundle, menú `#cuiRegisterMenus` y recarga dentro de **3ds Max 2027**.
