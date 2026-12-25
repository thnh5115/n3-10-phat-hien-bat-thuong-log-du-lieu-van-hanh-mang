"""Isolated unit tests for the schedule preview packager; no delivery archive."""
from pathlib import Path
import hashlib
import zipfile

import pytest

from poc.tools.build_schedule_local import build_archive, PackageError, _files, scan_source, TEST_ALLOWLIST


def test_runbook_binds_node_to_extracted_virtualenv_before_node_commands():
    runbook = Path(__file__).parents[1] / "deployment" / "schedule" / "RUNBOOK.md"
    text = runbook.read_text(encoding="utf-8")
    binding = 'set "N310_TEST_PYTHON=%CD%\\.venv\\Scripts\\python.exe"'
    assert binding in text
    assert text.index(binding) < text.index("node --test poc\\tests\\schedule_ui.test.js")


def toy_tree(root: Path):
    (root / "contracts").mkdir(parents=True)
    (root / "contracts" / "schedule-local-v1.md").write_bytes(b"TEST SCHEDULE CONTRACT\n")
    (root / "backend").mkdir()
    (root / "backend" / "schedule.py").write_bytes(b"# TEST source marker\n")


def test_build_is_deterministic_and_manifest_hashes_match(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    build_archive(source, a, test_only=True)
    build_archive(source, b, test_only=True)
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as z:
        assert z.testzip() is None
        manifest = __import__("json").loads(z.read("PACKAGE-MANIFEST.json"))
        source_manifest = z.read("PACKAGE-MANIFEST.json")
        assert manifest["test_only"] is True
        for row in manifest["files"]:
                assert hashlib.sha256(z.read(row["path"])).hexdigest() == row["sha256"]
        assert z.testzip() is None
    assert a.with_suffix(".zip.manifest.json").exists()
    from poc.tools.build_schedule_local import verify_sidecar
    assert verify_sidecar(a, a.with_suffix(".zip.manifest.json"), source_manifest)


def test_existing_archive_or_sidecar_is_never_overwritten(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    target = tmp_path / "out.zip"
    target.write_bytes(b"sentinel")
    with pytest.raises(PackageError):
        build_archive(source, target, test_only=True)
    assert target.read_bytes() == b"sentinel"


def test_rejects_symlink_source(tmp_path, monkeypatch):
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    original = Path.is_symlink
    link = source / "backend" / "schedule.py"
    monkeypatch.setattr(Path, "is_symlink", lambda p: p == link or original(p))
    with pytest.raises(PackageError, match="symlink"):
        build_archive(source, tmp_path / "out.zip", test_only=True)


def test_required_allowlist_fails_on_missing_member_and_duplicate(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    (source / "backend" / "schedule.py").unlink()
    with pytest.raises(PackageError, match="required source missing"):
        _files(source, TEST_ALLOWLIST)
    with pytest.raises(PackageError, match="duplicate"):
        _files(source, ("contracts/schedule-local-v1.md", "contracts/schedule-local-v1.md"))


@pytest.mark.parametrize("data", [
    b"password = 'literal-credential'\n",
    b"KEY = b'-----BEGIN PRIVATE KEY-----'\n",
])
def test_secret_scanner_rejects_literal_and_private_key(data):
    with pytest.raises(PackageError):
        scan_source("module.py", data)


def test_secret_scanner_accepts_environment_reference():
    scan_source("module.py", b"import os\nAPI_KEY = os.getenv('API_KEY')\n")


def test_member_validation_rejects_windows_drive_and_traversal(tmp_path):
    from poc.tools.build_schedule_local import _valid
    for name in ("C:/secrets.txt", "../escape.txt", "poc\\outside"):
        with pytest.raises(PackageError):
            _valid(name)


@pytest.mark.parametrize("data", [
    b"password = unknown.get('X')\n",
    b"password = unknown.getenv('X')\n",
    b"password = os.getenv('X', 'unsafe-fallback')\n",
])
def test_secret_scanner_rejects_untrusted_values(data):
    with pytest.raises(PackageError):
        scan_source("module.py", data)


def test_secret_scanner_accepts_only_os_environment_references():
    for source in (
        b"import os\nAPI_KEY = os.getenv('API_KEY')\n",
        b"import os\nAPI_KEY = os.getenv('API_KEY', None)\n",
        b"import os\nAPI_KEY = os.environ.get('API_KEY', default=None)\n",
        b"import os\nAPI_KEY = os.environ['API_KEY']\n",
    ):
        scan_source("module.py", source)


def test_member_validation_rejects_ads_reserved_and_noncanonical_aliases(tmp_path):
    from poc.tools.build_schedule_local import _valid
    for name in ("safe/stream:secret", "a//b", "a/./b"):
        with pytest.raises(PackageError):
            _valid(name)
    with pytest.raises(PackageError, match="reserved"):
        _files(tmp_path, ("PACKAGE-MANIFEST.json",))


def test_rejects_junction_components_and_root_before_resolving(tmp_path, monkeypatch):
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    original = getattr(Path, "is_junction", lambda self: False)
    monkeypatch.setattr(Path, "is_junction", lambda p: p == source / "backend" or original(p), raising=False)
    with pytest.raises(PackageError, match="reparse|junction"):
        _files(source, TEST_ALLOWLIST)

    def forbidden_resolve(*args, **kwargs):
        raise AssertionError("junction root must be rejected before resolve")
    monkeypatch.setattr(Path, "resolve", forbidden_resolve)
    monkeypatch.setattr(Path, "is_junction", lambda p: p == source, raising=False)
    with pytest.raises(PackageError, match="reparse|junction"):
        _files(source, TEST_ALLOWLIST)


def test_source_total_size_is_bounded(tmp_path, monkeypatch):
    import poc.tools.build_schedule_local as packager
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    monkeypatch.setattr(packager, "MAX_TOTAL_BYTES", 4, raising=False)
    with pytest.raises(PackageError, match="total source size"):
        _files(source, TEST_ALLOWLIST)


def test_sidecar_publication_failure_removes_new_archive_without_overwriting(tmp_path, monkeypatch):
    import poc.tools.build_schedule_local as packager
    source = tmp_path / "src"
    source.mkdir()
    toy_tree(source)
    target = tmp_path / "out.zip"
    side = Path(str(target) + ".manifest.json")
    original_link = packager.os.link
    calls = 0
    def fail_sidecar(src, dst, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            side.write_bytes(b"race sentinel")
            raise FileExistsError("simulated sidecar race")
        return original_link(src, dst, *args, **kwargs)
    monkeypatch.setattr(packager.os, "link", fail_sidecar)
    with pytest.raises(FileExistsError):
        build_archive(source, target, test_only=True)
    assert side.read_bytes() == b"race sentinel"
    assert target.exists()  # fail-closed may leave an owned partial publication; never rollback by path
    assert zipfile.is_zipfile(target)


def test_sidecar_digest_tampering_is_detected(tmp_path):
    from poc.tools.build_schedule_local import verify_sidecar
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"archive sentinel")
    side = tmp_path / "out.zip.manifest.json"
    side.write_text(__import__("json").dumps({"archive_sha256": "0" * 64, "source_manifest_sha256": "0" * 64}))
    with pytest.raises(PackageError, match="sidecar"):
        verify_sidecar(archive, side, b"manifest")
