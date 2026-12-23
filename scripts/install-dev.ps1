<#
.SYNOPSIS
    Instala Max2Rhino como paquete Autodesk ApplicationPlugins (Max2Rhino.bundle)
    en la carpeta de usuario de Windows para 3ds Max 2027.

.DESCRIPTION
    - Instala UNICAMENTE %APPDATA%\Autodesk\ApplicationPlugins\Max2Rhino.bundle.
    - Nunca sobrescribe otros plugins ni modifica escenas .max abiertas.
    - Valida PackageContents.xml y los archivos referenciados antes de instalar.
    - Conserva copia de seguridad de la version previa en %LOCALAPPDATA%\Max2Rhino\backups\
      y restaura automaticamente si la instalacion falla.
    - Por defecto copia el paquete Python dentro del bundle (aislado). Use -DevLink
      si desea cargar directamente desde el repositorio clonado
      para iteracion rapida con "Reload Max2Rhino".

.EXAMPLE
    pwsh -File .\scripts\install-dev.ps1

.EXAMPLE
    pwsh -File .\scripts\install-dev.ps1 -DevLink -InstallDependencies
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = $(Split-Path -Parent $PSScriptRoot),
    [string]$InstallRoot = $(Join-Path $env:APPDATA 'Autodesk\ApplicationPlugins'),
    [string]$BackupRoot = $(Join-Path $env:LOCALAPPDATA 'Max2Rhino\backups'),
    [string]$MaxPythonExe = 'C:\Program Files\Autodesk\3ds Max 2027\Python\python.exe',
    [switch]$DevLink,
    [switch]$InstallDependencies,
    [switch]$SkipBackup,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Write-Info([string]$Message) {
    Write-Host "[Max2Rhino] $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "[Max2Rhino] OK: $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[Max2Rhino] AVISO: $Message" -ForegroundColor Yellow
}

function Assert-PackageValid([string]$BundleDir) {
    $manifestPath = Join-Path $BundleDir 'PackageContents.xml'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw "Falta PackageContents.xml en '$BundleDir'."
    }

    [xml]$xml = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8
    $pkg = $xml.ApplicationPackage
    if ($null -eq $pkg) {
        throw "PackageContents.xml no contiene el elemento raiz <ApplicationPackage>."
    }
    if ($pkg.AutodeskProduct -ne '3ds Max') {
        throw "AutodeskProduct invalido en PackageContents.xml: '$($pkg.AutodeskProduct)' (esperado: '3ds Max')."
    }

    $req = $pkg.RuntimeRequirements
    if ($null -eq $req -or $req.SeriesMin -ne '2027' -or $req.SeriesMax -ne '2027') {
        throw "RuntimeRequirements debe declarar SeriesMin='2027' y SeriesMax='2027'."
    }

    foreach ($comp in $pkg.Components) {
        foreach ($entry in $comp.ComponentEntry) {
            $rel = ($entry.ModuleName -replace '^\./', '') -replace '/', [IO.Path]::DirectorySeparatorChar
            $target = Join-Path $BundleDir $rel
            if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
                throw "ComponentEntry apunta a un archivo inexistente: '$($entry.ModuleName)' -> '$target'."
            }
        }
    }
}

function Get-GitCommit([string]$Path) {
    try {
        $sha = (& git -C $Path rev-parse --short HEAD 2>$null)
        if ($LASTEXITCODE -eq 0 -and $sha) {
            return ($sha | Select-Object -First 1).Trim()
        }
    }
    catch {
        # Git opcional para instalacion desde copia local
    }
    return 'unknown'
}

function Copy-FilteredTree([string]$SourceDir, [string]$DestDir) {
    New-Item -ItemType Directory -Path $DestDir -Force | Out-Null
    Get-ChildItem -LiteralPath $SourceDir -Force | ForEach-Object {
        if ($_.Name -in @('__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache')) {
            return
        }
        if ($_.PSIsContainer) {
            Copy-FilteredTree -SourceDir $_.FullName -DestDir (Join-Path $DestDir $_.Name)
        }
        else {
            if ($_.Extension -in @('.pyc', '.pyo')) {
                return
            }
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $DestDir $_.Name) -Force
        }
    }
}

# --- 1. Verificar rutas de origen y destino estrictamente aisladas ---
$resolvedRepo = [IO.Path]::GetFullPath($RepoRoot)
$sourceBundle = Join-Path $resolvedRepo 'packaging\Max2Rhino.bundle'
$sourcePyPkg = Join-Path $resolvedRepo 'max2rhino'
$bundleName = 'Max2Rhino.bundle'
$resolvedInstallRoot = [IO.Path]::GetFullPath($InstallRoot)
$targetBundle = Join-Path $resolvedInstallRoot $bundleName

if (-not (Test-Path -LiteralPath $sourceBundle -PathType Container)) {
    throw "No se encontro el paquete fuente en '$sourceBundle'. Verifique -RepoRoot."
}
if (-not (Test-Path -LiteralPath (Join-Path $sourcePyPkg '__init__.py') -PathType Leaf)) {
    throw "No se encontro el paquete Python en '$sourcePyPkg'."
}

# Seguridad adicional: garantizar que solo tocamos Max2Rhino.bundle
if ([IO.Path]::GetFileName($targetBundle) -ne 'Max2Rhino.bundle') {
    throw "Abortado por seguridad: el destino debe terminar en 'Max2Rhino.bundle'."
}

Write-Info "Repositorio origen : $resolvedRepo"
Write-Info "Destino de usuario : $targetBundle"
Write-Info "Modo Python        : $(if ($DevLink) { 'DevLink (lee directamente desde RepoRoot)' } else { 'Copy (paquete aislado)' })"

# --- 2. Validar manifiesto y estructura antes de tocar nada ---
Assert-PackageValid -BundleDir $sourceBundle
Write-Ok "PackageContents.xml y rutas de componentes validadas para 3ds Max 2027."

$commitSha = Get-GitCommit -Path $resolvedRepo
$pythonExeForCheck = $null
if (Test-Path -LiteralPath $MaxPythonExe -PathType Leaf) {
    $pythonExeForCheck = $MaxPythonExe
}
elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonExeForCheck = 'python'
}

if ($pythonExeForCheck) {
    Write-Info "Comprobando sintaxis Python con '$pythonExeForCheck'..."
    & $pythonExeForCheck -m compileall -q $sourcePyPkg (Join-Path $sourceBundle 'Contents\python')
    if ($LASTEXITCODE -ne 0) {
        throw "Error de sintaxis Python en Max2Rhino. No se modifico la instalacion existente."
    }
    Write-Ok "Sintaxis Python verificada."
}
else {
    Write-Warn "No se encontro Python en PATH ni en '$MaxPythonExe'; se omitio compileall."
}

if ($DryRun) {
    Write-Info "[DryRun] Validacion completada. No se copiaron ni modificaron archivos."
    exit 0
}

# --- 3. Construir staging fuera del destino final ---
$timestamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$stagingRoot = Join-Path $env:LOCALAPPDATA "Max2Rhino\staging\$timestamp"
$stagingBundle = Join-Path $stagingRoot $bundleName
$backupPath = $null

try {
    New-Item -ItemType Directory -Path $stagingBundle -Force | Out-Null
    Copy-FilteredTree -SourceDir $sourceBundle -DestDir $stagingBundle

    if (-not $DevLink) {
        $destPyPkg = Join-Path $stagingBundle 'Contents\python\max2rhino'
        Copy-FilteredTree -SourceDir $sourcePyPkg -DestDir $destPyPkg
    }

    $devConfig = [ordered]@{
        repo_root        = $resolvedRepo
        source_mode      = $(if ($DevLink) { 'link' } else { 'copy' })
        installed_commit = $commitSha
        installed_at_utc = $timestamp
    }
    $devConfigPath = Join-Path $stagingBundle 'Contents\dev_config.json'
    $devConfig | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $devConfigPath -Encoding UTF8

    Assert-PackageValid -BundleDir $stagingBundle

    # --- 4. Backup del bundle previo (solo Max2Rhino.bundle) ---
    New-Item -ItemType Directory -Path $resolvedInstallRoot -Force | Out-Null
    if ((Test-Path -LiteralPath $targetBundle -PathType Container) -and (-not $SkipBackup)) {
        New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
        $backupPath = Join-Path $BackupRoot "${bundleName}_$timestamp"
        Copy-Item -LiteralPath $targetBundle -Destination $backupPath -Recurse -Force
        Write-Ok "Copia de seguridad creada en: $backupPath"
    }

    # --- 5. Sustituir UNICAMENTE Max2Rhino.bundle ---
    if (Test-Path -LiteralPath $targetBundle) {
        Remove-Item -LiteralPath $targetBundle -Recurse -Force
    }
    Move-Item -LiteralPath $stagingBundle -Destination $targetBundle
    Assert-PackageValid -BundleDir $targetBundle
    Write-Ok "Max2Rhino.bundle instalado correctamente (commit: $commitSha)."
}
catch {
    Write-Warn "Fallo durante la instalacion: $($_.Exception.Message)"
    if ($backupPath -and (Test-Path -LiteralPath $backupPath -PathType Container)) {
        Write-Warn "Restaurando automaticamente la version anterior desde '$backupPath'..."
        if (Test-Path -LiteralPath $targetBundle) {
            Remove-Item -LiteralPath $targetBundle -Recurse -Force
        }
        Copy-Item -LiteralPath $backupPath -Destination $targetBundle -Recurse -Force
        Write-Ok "Version anterior restaurada correctamente."
    }
    throw
}
finally {
    if (Test-Path -LiteralPath $stagingRoot) {
        Remove-Item -LiteralPath $stagingRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# --- 6. Dependencia rhino3dm en Python de 3ds Max 2027 (opcional / explicita) ---
if (Test-Path -LiteralPath $MaxPythonExe -PathType Leaf) {
    & $MaxPythonExe -c "import rhino3dm" 2>$null
    if ($LASTEXITCODE -ne 0) {
        if ($InstallDependencies) {
            Write-Info "Instalando rhino3dm en Python de 3ds Max 2027..."
            & $MaxPythonExe -m pip install -r (Join-Path $resolvedRepo 'requirements.txt')
            if ($LASTEXITCODE -ne 0) {
                throw "No se pudo instalar rhino3dm en '$MaxPythonExe'."
            }
            Write-Ok "Dependencias instaladas en 3ds Max 2027."
        }
        else {
            Write-Warn "rhino3dm no esta instalado en el Python de 3ds Max 2027."
            Write-Info "Ejecute con -InstallDependencies o manualmente:"
            Write-Host "  `"$MaxPythonExe`" -m pip install -r `"$(Join-Path $resolvedRepo 'requirements.txt')`"" -ForegroundColor Gray
        }
    }
    else {
        Write-Ok "rhino3dm ya esta disponible en el Python de 3ds Max 2027."
    }
}
else {
    Write-Info "3ds Max 2027 Python no encontrado en '$MaxPythonExe' (si Max esta en otra ruta, use -MaxPythonExe)."
}

Write-Host ""
Write-Ok "Instalacion finalizada sin tocar otros plugins ni escenas abiertas."
Write-Info "Reinicie 3ds Max 2027 la primera vez para que cargue el menu 'Max2Rhino' (Export to Rhino / Reload Max2Rhino)."
