<#
.SYNOPSIS
    Actualiza de forma segura la instalacion local de desarrollo de Max2Rhino
    exclusivamente desde cambios revisados de GitHub.

.DESCRIPTION
    Flujo de seguridad:
    1. Comprueba que no existen cambios locales sin guardar (git status --porcelain).
    2. Obtiene novedades de GitHub con `git fetch` (solo lectura).
    3. NO actualiza automaticamente desde cualquier rama publica: requiere un -TargetRef
       revisado (tag, commit SHA o rama revisada) y confirmacion explicita tras mostrar
       los commits y archivos afectados (o -ConfirmReviewed en automatizacion revisada).
    4. Usa fast-forward exclusivamente (`git merge --ff-only`).
    5. Valida PackageContents.xml, sintaxis Python y ejecuta pytest (salvo -SkipTests).
    6. Crea backup automatico del bundle previo y actualiza UNICAMENTE Max2Rhino.bundle.
    7. Indica expresamente si se puede usar "Reload Max2Rhino" o si hay que reiniciar
       3ds Max 2027.
    8. Incluye modo -Rollback para restaurar la copia anterior en cualquier momento.

.EXAMPLE
    # Actualizar tras revisar un commit/tag especifico
    pwsh -File .\scripts\update-dev.ps1 -TargetRef v0.1.1

.EXAMPLE
    # Restaurar la ultima copia de seguridad
    pwsh -File .\scripts\update-dev.ps1 -Rollback
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = $(Split-Path -Parent $PSScriptRoot),
    [string]$Remote = 'origin',
    [string]$TargetRef = '',
    [string]$InstallRoot = $(Join-Path $env:APPDATA 'Autodesk\ApplicationPlugins'),
    [string]$BackupRoot = $(Join-Path $env:LOCALAPPDATA 'Max2Rhino\backups'),
    [string]$MaxPythonExe = 'C:\Program Files\Autodesk\3ds Max 2027\Python\python.exe',
    [string]$BackupPath = '',
    [switch]$DevLink,
    [switch]$ConfirmReviewed,
    [switch]$SkipTests,
    [switch]$Rollback
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Write-Info([string]$Message) {
    Write-Host "[Max2Rhino Update] $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "[Max2Rhino Update] OK: $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[Max2Rhino Update] AVISO: $Message" -ForegroundColor Yellow
}

$resolvedRepo = [IO.Path]::GetFullPath($RepoRoot)
$targetBundle = Join-Path ([IO.Path]::GetFullPath($InstallRoot)) 'Max2Rhino.bundle'
$installScript = Join-Path $resolvedRepo 'scripts\install-dev.ps1'

if ([IO.Path]::GetFileName($targetBundle) -ne 'Max2Rhino.bundle') {
    throw "Abortado por seguridad: el destino debe terminar en 'Max2Rhino.bundle'."
}

# --- Modo rollback manual ---
if ($Rollback) {
    $chosenBackup = $BackupPath
    if (-not $chosenBackup) {
        if (-not (Test-Path -LiteralPath $BackupRoot -PathType Container)) {
            throw "No existe el directorio de backups '$BackupRoot'."
        }
        $latest = Get-ChildItem -LiteralPath $BackupRoot -Directory -Filter 'Max2Rhino.bundle_*' |
            Sort-Object Name -Descending |
            Select-Object -First 1
        if ($null -eq $latest) {
            throw "No se encontraron backups previos en '$BackupRoot'."
        }
        $chosenBackup = $latest.FullName
    }
    if (-not (Test-Path -LiteralPath (Join-Path $chosenBackup 'PackageContents.xml') -PathType Leaf)) {
        throw "El backup seleccionado no es valido (falta PackageContents.xml): '$chosenBackup'."
    }
    Write-Info "Restaurando Max2Rhino.bundle desde '$chosenBackup'..."
    if (Test-Path -LiteralPath $targetBundle) {
        Remove-Item -LiteralPath $targetBundle -Recurse -Force
    }
    Copy-Item -LiteralPath $chosenBackup -Destination $targetBundle -Recurse -Force
    Write-Ok "Restauracion completada. Reinicie 3ds Max 2027 si cambiaron PackageContents.xml, .mcr, .ms o librerias nativas."
    exit 0
}

if (-not (Test-Path -LiteralPath (Join-Path $resolvedRepo '.git') -PathType Container)) {
    throw "No se encontro repositorio Git en '$resolvedRepo'."
}
if (-not (Test-Path -LiteralPath $installScript -PathType Leaf)) {
    throw "No se encontro '$installScript'."
}

# --- 1. Verificar que no existen cambios locales sin guardar ---
$dirty = & git -C $resolvedRepo status --porcelain
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo consultar el estado de Git en '$resolvedRepo'."
}
if ($dirty) {
    Write-Warn "Se detectaron cambios locales sin guardar en '$resolvedRepo':"
    $dirty | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
    throw "Actualizacion abortada: guarde, haga commit o stash de sus cambios locales antes de actualizar."
}
Write-Ok "Arbol de trabajo Git limpio (sin cambios locales sin guardar)."

# --- 2. Fetch desde GitHub (solo lectura) ---
Write-Info "Obteniendo referencias revisadas desde '$Remote'..."
& git -C $resolvedRepo fetch --tags $Remote
if ($LASTEXITCODE -ne 0) {
    throw "Fallo 'git fetch $Remote'."
}

# --- 3. Exigir referencia revisada (NO actualizar automaticamente desde cualquier rama) ---
if (-not $TargetRef) {
    throw (
        "Debe especificar -TargetRef con un commit SHA, tag o rama previamente revisada " +
        "(p. ej. -TargetRef v0.1.1). No se aplican actualizaciones automaticas sin revision."
    )
}

$resolvedRef = (& git -C $resolvedRepo rev-parse --verify "${TargetRef}^{commit}" 2>$null)
if ($LASTEXITCODE -ne 0 -or -not $resolvedRef) {
    throw "No se encontro el commit/tag/rama '$TargetRef'. Si es remota, pruebe '${Remote}/${TargetRef}'."
}
$resolvedRef = ($resolvedRef | Select-Object -First 1).Trim()
$currentHead = ((& git -C $resolvedRepo rev-parse HEAD) | Select-Object -First 1).Trim()

if ($resolvedRef -eq $currentHead) {
    Write-Info "El repositorio ya esta en el commit revisado $resolvedRef."
}
else {
    Write-Host ""
    Write-Info "Commits entrantes (${currentHead}..${resolvedRef}):"
    & git -C $resolvedRepo log --oneline "${currentHead}..${resolvedRef}"
    Write-Host ""
    Write-Info "Resumen de archivos afectados:"
    & git -C $resolvedRepo diff --stat "${currentHead}..${resolvedRef}"
    Write-Host ""

    if (-not $ConfirmReviewed) {
        if (-not [Environment]::UserInteractive) {
            throw "Modo no interactivo sin -ConfirmReviewed. Confirme la revision del codigo antes de actualizar."
        }
        $answer = Read-Host "Ha revisado estos cambios y desea aplicar la actualizacion? [y/N]"
        if ($answer -notin @('y', 'Y', 's', 'S', 'si', 'SI', 'yes', 'YES')) {
            Write-Warn "Actualizacion cancelada por el usuario. No se realizo ningun cambio."
            exit 0
        }
    }

    # --- 4. Avanzar SOLO mediante fast-forward ---
    Write-Info "Aplicando fast-forward a $resolvedRef..."
    & git -C $resolvedRepo merge --ff-only $resolvedRef
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo realizar fast-forward hacia '$resolvedRef'. Revise el historial de ramas manualmente."
    }
    Write-Ok "Repositorio actualizado a commit $resolvedRef."
}

# --- 5. Detectar si los cambios requieren reiniciar 3ds Max 2027 ---
$changedFiles = @()
if ($resolvedRef -ne $currentHead) {
    $changedFiles = @(& git -C $resolvedRepo diff --name-only "${currentHead}..${resolvedRef}")
}
$requiresRestart = $false
$restartReasons = @()
foreach ($f in $changedFiles) {
    if ($f -match 'PackageContents\.xml$' -or
        $f -match '\.mcr$' -or
        $f -match 'Post-Start-Up_Scripts/.*\.ms$' -or
        $f -match '(^|/)(requirements\.txt|pyproject\.toml)$') {
        $requiresRestart = $true
        $restartReasons += $f
    }
}

# --- 6. Validar antes de tocar el bundle instalado ---
Write-Info "Validando paquete (dry-run)..."
$dryArgs = @{
    RepoRoot     = $resolvedRepo
    InstallRoot  = $InstallRoot
    BackupRoot   = $BackupRoot
    MaxPythonExe = $MaxPythonExe
    DryRun       = $true
}
if ($DevLink) { $dryArgs['DevLink'] = $true }
& $installScript @dryArgs
if ($LASTEXITCODE -ne 0) {
    throw "Validacion fallida. No se modifico Max2Rhino.bundle instalado."
}

if (-not $SkipTests) {
    $pythonExe = if (Test-Path -LiteralPath $MaxPythonExe -PathType Leaf) { $MaxPythonExe } elseif (Get-Command python -ErrorAction SilentlyContinue) { 'python' } else { $null }
    if ($pythonExe) {
        Write-Info "Ejecutando pruebas automatizadas (pytest)..."
        & $pythonExe -m pytest -q (Join-Path $resolvedRepo 'tests')
        if ($LASTEXITCODE -ne 0) {
            throw "Las pruebas pytest fallaron. No se actualizo Max2Rhino.bundle (se mantiene la version anterior)."
        }
        Write-Ok "Pruebas automatizadas superadas."
    }
    else {
        Write-Warn "Python no disponible para ejecutar pytest; use -SkipTests si es intencional."
    }
}

# --- 7. Backup automatico + actualizacion aislada de Max2Rhino.bundle ---
$installArgs = @{
    RepoRoot     = $resolvedRepo
    InstallRoot  = $InstallRoot
    BackupRoot   = $BackupRoot
    MaxPythonExe = $MaxPythonExe
}
if ($DevLink) { $installArgs['DevLink'] = $true }
& $installScript @installArgs

Write-Host ""
if ($requiresRestart) {
    Write-Warn "REINICIO DE 3DS MAX 2027 NECESARIO."
    Write-Warn "Se modificaron archivos de carga/manifiesto/dependencias:"
    $restartReasons | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
}
else {
    Write-Ok "Actualizacion completada. Si solo cambiaron modulos Python, puede usar 'Reload Max2Rhino' dentro de 3ds Max 2027 sin reiniciar."
}
Write-Info "Si necesita revertir, ejecute: pwsh -File `"$PSCommandPath`" -Rollback"
