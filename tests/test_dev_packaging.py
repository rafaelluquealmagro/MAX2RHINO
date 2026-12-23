"""Automated tests for 3ds Max 2027 ApplicationPlugins bundle, PowerShell invariants, and hot-reload."""

from __future__ import annotations

import builtins
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from max2rhino.dev_reload import (
    _BASELINE_STORE_KEY,
    detect_restart_requirements,
    format_reload_summary,
    reload_max2rhino,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
BUNDLE_DIR = REPO_ROOT / "packaging" / "Max2Rhino.bundle"


def test_package_contents_xml_valid_for_3ds_max_2027() -> None:
    manifest = BUNDLE_DIR / "PackageContents.xml"
    assert manifest.is_file()

    tree = ET.parse(manifest)
    root = tree.getroot()
    assert root.tag == "ApplicationPackage"
    assert root.attrib["AutodeskProduct"] == "3ds Max"
    assert root.attrib["Name"] == "Max2Rhino"

    req = root.find("RuntimeRequirements")
    assert req is not None
    assert req.attrib["OS"] == "Win64"
    assert req.attrib["Platform"] == "3ds Max"
    assert req.attrib["SeriesMin"] == "2027"
    assert req.attrib["SeriesMax"] == "2027"

    components = root.findall("Components")
    assert len(components) >= 2
    for comp in components:
        c_req = comp.find("RuntimeRequirements")
        assert c_req is not None
        assert c_req.attrib["SeriesMin"] == "2027"
        assert c_req.attrib["SeriesMax"] == "2027"
        for entry in comp.findall("ComponentEntry"):
            module_rel = entry.attrib["ModuleName"].lstrip("./")
            target = BUNDLE_DIR / module_rel
            assert target.is_file(), f"Missing component file: {target}"


def test_macroscripts_and_menu_define_export_and_reload() -> None:
    mcr = (BUNDLE_DIR / "Contents" / "macroscripts" / "Max2Rhino.mcr").read_text(encoding="utf-8")
    assert "macroScript Max2RhinoExport" in mcr
    assert "macroScript Max2RhinoReload" in mcr
    assert "launch_entry.py" in mcr
    assert "reload_entry.py" in mcr

    menu_ms = (BUNDLE_DIR / "Contents" / "Post-Start-Up_Scripts" / "Max2Rhino_SetupMenu.ms").read_text(
        encoding="utf-8"
    )
    assert "#cuiRegisterMenus" in menu_ms
    assert 'Max2RhinoExport`Max2Rhino' in menu_ms
    assert 'Max2RhinoReload`Max2Rhino' in menu_ms
    assert "647394" in menu_ms


def test_powershell_scripts_enforce_safety_invariants() -> None:
    import re

    install_ps = (REPO_ROOT / "scripts" / "install-dev.ps1").read_text(encoding="utf-8")
    assert "Split-Path -Parent $PSScriptRoot" in install_ps
    hardcoded_install = [
        m.group(0)
        for m in re.finditer(r"[A-Za-z]:\\[^'\"]*", install_ps)
        if "Program Files\\Autodesk" not in m.group(0)
    ]
    assert hardcoded_install == [], f"Unexpected hardcoded local paths in install-dev.ps1: {hardcoded_install}"
    assert "Max2Rhino.bundle" in install_ps
    assert "ApplicationPlugins" in install_ps
    assert "PackageContents.xml" in install_ps
    assert "backups" in install_ps
    assert "Assert-PackageValid" in install_ps
    assert "DevLink" in install_ps

    update_ps = (REPO_ROOT / "scripts" / "update-dev.ps1").read_text(encoding="utf-8")
    assert "Split-Path -Parent $PSScriptRoot" in update_ps
    hardcoded_update = [
        m.group(0)
        for m in re.finditer(r"[A-Za-z]:\\[^'\"]*", update_ps)
        if "Program Files\\Autodesk" not in m.group(0)
    ]
    assert hardcoded_update == [], f"Unexpected hardcoded local paths in update-dev.ps1: {hardcoded_update}"
    assert "status --porcelain" in update_ps
    assert "git fetch" in update_ps
    assert "-TargetRef" in update_ps
    assert "merge --ff-only" in update_ps
    assert "-Rollback" in update_ps
    assert "-ConfirmReviewed" in update_ps
    assert "REINICIO DE 3DS MAX 2027 NECESARIO" in update_ps

    uninstall_ps = (REPO_ROOT / "scripts" / "uninstall-dev.ps1").read_text(encoding="utf-8")
    hardcoded_uninstall = [
        m.group(0)
        for m in re.finditer(r"[A-Za-z]:\\[^'\"]*", uninstall_ps)
        if "Program Files\\Autodesk" not in m.group(0)
    ]
    assert hardcoded_uninstall == [], f"Unexpected hardcoded local paths in uninstall-dev.ps1: {hardcoded_uninstall}"
    assert "Max2Rhino.bundle" in uninstall_ps
    assert "Split-Path -Leaf" in uninstall_ps
    assert "DryRun" in uninstall_ps
    assert "SkipBackup" in uninstall_ps


def test_dev_reload_reloads_python_and_detects_restart_required(tmp_path: Path) -> None:
    # Copy bundle into an isolated temp dir so we can safely mutate restart-sensitive files
    tmp_bundle = tmp_path / "Max2Rhino.bundle"
    shutil.copytree(BUNDLE_DIR, tmp_bundle)

    # Reset session baseline cleanly for deterministic testing
    had_prev = hasattr(builtins, _BASELINE_STORE_KEY)
    prev_val = getattr(builtins, _BASELINE_STORE_KEY, None)
    if had_prev:
        delattr(builtins, _BASELINE_STORE_KEY)

    try:
        # Baseline established: no restart required on normal Python hot-reload
        result = reload_max2rhino(bundle_dir=tmp_bundle, reopen_dialog=False)
        assert result.success is True, result.failed_modules
        assert result.restart_required is False
        assert "max2rhino.core.schema" in result.reloaded_modules
        assert "max2rhino.pipeline" in result.reloaded_modules

        # Mutate PackageContents.xml and .mcr -> restart MUST be flagged explicitly
        manifest = tmp_bundle / "PackageContents.xml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + "\n<!-- modified -->\n", encoding="utf-8")
        mcr = tmp_bundle / "Contents" / "macroscripts" / "Max2Rhino.mcr"
        mcr.write_text(mcr.read_text(encoding="utf-8") + "\n-- modified\n", encoding="utf-8")

        reasons = detect_restart_requirements(tmp_bundle)
        assert len(reasons) == 2
        assert any("PackageContents.xml" in r for r in reasons)
        assert any("Max2Rhino.mcr" in r for r in reasons)

        result2 = reload_max2rhino(bundle_dir=tmp_bundle, reopen_dialog=False)
        assert result2.success is True
        assert result2.restart_required is True
        summary = format_reload_summary(result2)
        assert "REINICIO DE 3DS MAX 2027 NECESARIO" in summary
    finally:
        if had_prev:
            setattr(builtins, _BASELINE_STORE_KEY, prev_val)
        elif hasattr(builtins, _BASELINE_STORE_KEY):
            delattr(builtins, _BASELINE_STORE_KEY)
