<#
.SYNOPSIS
    Removes ONLY the Max2Rhino.bundle installation from Autodesk ApplicationPlugins.

.DESCRIPTION
    Safely uninstalls Max2Rhino for 3ds Max 2027 without touching any other Autodesk
    plugins, user preferences, or open 3ds Max scenes. By default creates a timestamped
    backup copy in %LOCALAPPDATA%\Max2Rhino\backups\ before deleting the bundle.

.PARAMETER InstallRoot
    Override the Autodesk ApplicationPlugins directory (defaults to
    $env:APPDATA\Autodesk\ApplicationPlugins).

.PARAMETER BackupRoot
    Override the backup directory (defaults to $env:LOCALAPPDATA\Max2Rhino\backups).

.PARAMETER SkipBackup
    Do not create a backup archive before removing Max2Rhino.bundle.

.PARAMETER DryRun
    Print what would be removed without modifying the filesystem.
#>

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$InstallRoot = "",
    [string]$BackupRoot = "",
    [switch]$SkipBackup,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($InstallRoot)) {
    if ([string]::IsNullOrWhiteSpace($env:APPDATA)) {
        throw "APPDATA environment variable is not defined. Pass -InstallRoot explicitly."
    }
    $InstallRoot = Join-Path $env:APPDATA "Autodesk\ApplicationPlugins"
}

if ([string]::IsNullOrWhiteSpace($BackupRoot)) {
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $BackupRoot = Join-Path $env:LOCALAPPDATA "Max2Rhino\backups"
    }
}

$BundleName = "Max2Rhino.bundle"
$TargetBundle = Join-Path $InstallRoot $BundleName

# Safety guard: refuse to delete anything whose leaf name is not exactly Max2Rhino.bundle
if ((Split-Path -Leaf $TargetBundle) -ne $BundleName) {
    throw "Refusing to remove unexpected target path: $TargetBundle"
}

Write-Host "Max2Rhino — Desinstalación local (3ds Max 2027)" -ForegroundColor Cyan
Write-Host "Destino: $TargetBundle"

if (-not (Test-Path -LiteralPath $TargetBundle -PathType Container)) {
    Write-Host "No se encontró instalación de $BundleName en $InstallRoot. Nada que eliminar." -ForegroundColor Yellow
    exit 0
}

if ($DryRun) {
    if (-not $SkipBackup -and -not [string]::IsNullOrWhiteSpace($BackupRoot)) {
        Write-Host "[DryRun] Se crearía respaldo en: $BackupRoot" -ForegroundColor DarkGray
    }
    Write-Host "[DryRun] Se eliminaría únicamente: $TargetBundle" -ForegroundColor DarkGray
    Write-Host "[DryRun] Ningún otro plugin de Autodesk sería modificado." -ForegroundColor DarkGray
    exit 0
}

if (-not $SkipBackup -and -not [string]::IsNullOrWhiteSpace($BackupRoot)) {
    $timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $backupDest = Join-Path $BackupRoot "Max2Rhino.bundle.uninstall_$timestamp"
    New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
    Copy-Item -LiteralPath $TargetBundle -Destination $backupDest -Recurse -Force
    Write-Host "Respaldo creado en: $backupDest" -ForegroundColor Green
}

if ($PSCmdlet.ShouldProcess($TargetBundle, "Eliminar paquete Max2Rhino.bundle")) {
    Remove-Item -LiteralPath $TargetBundle -Recurse -Force
    Write-Host "OK: $BundleName eliminado de $InstallRoot." -ForegroundColor Green
    Write-Host "Nota: Si 3ds Max 2027 está abierto, reinícielo para limpiar el menú de la sesión actual." -ForegroundColor Yellow
}
