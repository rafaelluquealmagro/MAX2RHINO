"""Relocation portability test: moves .3dm + Textures/ to a new folder after deleting source assets."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import rhino3dm as r3d
from PIL import Image

from max2rhino.core.schema import ExportOptions
from max2rhino.pipeline import ExportPipeline
from max2rhino.validation.validator import (
    _is_absolute_any_os,
    normalize_portable_relpath,
    validate_3dm_bundle,
)
from tests.synthetic_scene import build_comprehensive_scene


def test_bundle_survives_relocation_after_deleting_sources(tmp_path: Path) -> None:
    asset_root = tmp_path / "original_3dsmax_assets"
    export_dir = tmp_path / "original_export"
    out_3dm = export_dir / "PortableScene.3dm"

    scene, _ = build_comprehensive_scene(asset_root)
    report = ExportPipeline().export_from_scene_data(
        scene,
        ExportOptions(output_3dm_path=str(out_3dm)),
    )
    assert report.success is True

    # Simulate copying ONLY the output package to another computer
    relocated_dir = tmp_path / "other_computer" / "MigratedProject"
    relocated_dir.mkdir(parents=True, exist_ok=True)
    relocated_3dm = relocated_dir / out_3dm.name
    shutil.copy2(out_3dm, relocated_3dm)
    shutil.copytree(export_dir / "Textures", relocated_dir / "Textures")

    # Delete BOTH original 3ds Max asset folder AND original export folder!
    shutil.rmtree(asset_root)
    shutil.rmtree(export_dir)
    assert not asset_root.exists()
    assert not export_dir.exists()

    # Validate relocated .3dm + Textures/ strictly on its own
    validation = validate_3dm_bundle(relocated_3dm, expected_units="Millimeters")
    assert validation["valid"] is True, validation["errors"]
    assert len(validation["textures_checked"]) >= 4
    for entry in validation["textures_checked"]:
        assert entry["exists_in_bundle"] is True
        assert entry["normalized_relative_path"].startswith("Textures/")
        assert normalize_portable_relpath(entry["relative_path"]).startswith("Textures/")
        assert "original_3dsmax_assets" not in entry["full_path"]
        assert "original_export" not in entry["full_path"]


def _write_3dm_with_texture_paths(
    out_3dm: Path,
    file_name: str,
    full_path: str,
    relative_path: str,
) -> Path:
    out_3dm.parent.mkdir(parents=True, exist_ok=True)
    doc = r3d.File3dm()
    doc.Settings.ModelUnitSystem = r3d.UnitSystem.Millimeters
    doc.Settings.SaveTextureBitmapsInFile = False

    mat = r3d.Material()
    mat.Name = "PortableTestMat"
    mat.ToPhysicallyBased()
    tex = r3d.Texture()
    tex.TextureType = r3d.TextureType.Bitmap
    tex.FileName = file_name
    tex.FileReference = r3d.FileReference.CreateFromFullAndRelativePaths(full_path, relative_path)
    mat.SetTexture(tex, r3d.TextureType.Bitmap)
    mat.PhysicallyBased.SynchronizeLegacyMaterial()
    doc.Materials.AddMaterial(mat)
    doc.Write(str(out_3dm), 8)
    return out_3dm


def test_bundle_relocation_accepts_windows_backslash_relative_paths(tmp_path: Path) -> None:
    export_dir = tmp_path / "win_export"
    tex_dir = export_dir / "Textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(140, 120, 100)).save(tex_dir / "win_albedo.png", format="PNG")

    win_rel = r"Textures\win_albedo.png"
    src_3dm = _write_3dm_with_texture_paths(
        export_dir / "WinPortable.3dm",
        file_name=win_rel,
        full_path=win_rel,
        relative_path=win_rel,
    )

    relocated_dir = tmp_path / "relocated_win" / "MovedProject"
    relocated_dir.mkdir(parents=True, exist_ok=True)
    relocated_3dm = relocated_dir / src_3dm.name
    shutil.copy2(src_3dm, relocated_3dm)
    shutil.copytree(tex_dir, relocated_dir / "Textures")
    shutil.rmtree(export_dir)

    validation = validate_3dm_bundle(relocated_3dm, expected_units="Millimeters")
    assert validation["valid"] is True, validation["errors"]
    assert len(validation["textures_checked"]) == 1
    entry = validation["textures_checked"][0]
    assert entry["exists_in_bundle"] is True
    assert entry["normalized_relative_path"] == "Textures/win_albedo.png"
    assert normalize_portable_relpath(entry["file_name"]) == "Textures/win_albedo.png"
    assert normalize_portable_relpath(entry["relative_path"]) == "Textures/win_albedo.png"


@pytest.mark.parametrize(
    "bad_path",
    [
        "/abs/path/albedo.png",
        "//server/share/albedo.png",
        r"\Textures\albedo.png",
        r"\\server\share\albedo.png",
        r"C:\assets\albedo.png",
        "D:/assets/albedo.png",
        r"C:Textures\albedo.png",
    ],
)
def test_validator_rejects_absolute_and_drive_letter_texture_paths(
    tmp_path: Path, bad_path: str
) -> None:
    assert _is_absolute_any_os(bad_path) is True
    assert _is_absolute_any_os("Textures/albedo.png") is False
    assert _is_absolute_any_os(r"Textures\albedo.png") is False

    export_dir = tmp_path / "bad_export"
    tex_dir = export_dir / "Textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(tex_dir / "albedo.png", format="PNG")

    # Leak via FileName / FullPath / RelativePath in a real .3dm archive
    src_3dm = _write_3dm_with_texture_paths(
        export_dir / "Leaked.3dm",
        file_name=bad_path,
        full_path=bad_path,
        relative_path=bad_path,
    )

    validation = validate_3dm_bundle(src_3dm, expected_units="Millimeters")
    assert validation["valid"] is False
    assert any("Absolute texture paths found in .3dm" in err for err in validation["errors"])
    assert len(validation["textures_checked"]) == 1
    assert validation["textures_checked"][0]["exists_in_bundle"] is False
    assert validation["textures_checked"][0]["size_bytes"] == 0


def _make_fake_doc_with_texture(file_name: str, full_path: str, relative_path: str) -> object:
    class _FakeFileRef:
        FullPath = full_path
        RelativePath = relative_path

    class _FakeTex:
        FileName = file_name
        FileReference = _FakeFileRef()

    class _FakeMat:
        Name = "FakeTestMat"

        def GetTexture(self, tt: r3d.TextureType) -> _FakeTex | None:
            return _FakeTex() if tt == r3d.TextureType.Bitmap else None

    class _FakeSettings:
        ModelUnitSystem = r3d.UnitSystem.Millimeters
        SaveTextureBitmapsInFile = False

    class _FakeStrings:
        Count = 0

    class _FakeDoc:
        Settings = _FakeSettings()
        Objects: list = []
        Materials = [_FakeMat()]
        Layers: list = []
        AllGroups: list = []
        InstanceDefinitions: list = []
        NamedViews: list = []
        Strings = _FakeStrings()

    return _FakeDoc()


def test_validator_resolves_backslash_relative_path_deterministically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export_dir = tmp_path / "det_win_export"
    tex_dir = export_dir / "Textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color=(140, 120, 100)).save(tex_dir / "win_albedo.png", format="PNG")
    dummy_3dm = export_dir / "Dummy.3dm"
    dummy_3dm.write_bytes(b"placeholder")

    win_rel = r"Textures\win_albedo.png"
    fake_doc = _make_fake_doc_with_texture(win_rel, win_rel, win_rel)
    monkeypatch.setattr(r3d.File3dm, "Read", staticmethod(lambda _path: fake_doc))

    validation = validate_3dm_bundle(dummy_3dm, expected_units="Millimeters")
    assert validation["valid"] is True, validation["errors"]
    assert len(validation["textures_checked"]) == 1
    entry = validation["textures_checked"][0]
    assert entry["file_name"] == win_rel
    assert entry["relative_path"] == win_rel
    assert entry["normalized_relative_path"] == "Textures/win_albedo.png"
    assert entry["exists_in_bundle"] is True
    assert entry["size_bytes"] > 0


def test_validator_skips_fs_probe_for_rejected_existing_or_unc_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export_dir = tmp_path / "skip_probe_export"
    export_dir.mkdir(parents=True, exist_ok=True)
    external_tex = tmp_path / "outside.png"
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(external_tex, format="PNG")
    dummy_3dm = export_dir / "Dummy.3dm"
    dummy_3dm.write_bytes(b"placeholder")

    orig_is_file = Path.is_file
    probed: list[str] = []

    def _spy_is_file(self: Path) -> bool:
        probed.append(str(self))
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", _spy_is_file)

    for bad_ref in (str(external_tex), r"\\server\share\albedo.png"):
        probed.clear()
        fake_doc = _make_fake_doc_with_texture(bad_ref, bad_ref, bad_ref)
        monkeypatch.setattr(r3d.File3dm, "Read", staticmethod(lambda _path, d=fake_doc: d))

        validation = validate_3dm_bundle(dummy_3dm, expected_units="Millimeters")
        assert validation["valid"] is False
        assert any("Absolute texture paths found in .3dm" in err for err in validation["errors"])
        assert validation["textures_checked"][0]["exists_in_bundle"] is False
        assert validation["textures_checked"][0]["size_bytes"] == 0
        # Only the .3dm file itself may be checked with is_file(); never the rejected texture path.
        assert probed == [str(dummy_3dm)]


def test_validator_rejects_leaked_relative_path_even_if_filename_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export_dir = tmp_path / "rel_leak_export"
    tex_dir = export_dir / "Textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(tex_dir / "albedo.png", format="PNG")
    dummy_3dm = export_dir / "Dummy.3dm"
    dummy_3dm.write_bytes(b"placeholder")

    fake_doc = _make_fake_doc_with_texture(
        "Textures/albedo.png",
        "Textures/albedo.png",
        r"C:\secret\albedo.png",
    )
    monkeypatch.setattr(r3d.File3dm, "Read", staticmethod(lambda _path: fake_doc))
    validation = validate_3dm_bundle(dummy_3dm, expected_units="Millimeters")
    assert validation["valid"] is False
    assert any("Absolute texture paths found in .3dm" in err for err in validation["errors"])
    assert any("rel=" in err and "secret" in err and "albedo.png" in err for err in validation["errors"])
    assert validation["textures_checked"][0]["relative_path"] == r"C:\secret\albedo.png"
    assert validation["textures_checked"][0]["exists_in_bundle"] is False
    assert validation["textures_checked"][0]["size_bytes"] == 0
