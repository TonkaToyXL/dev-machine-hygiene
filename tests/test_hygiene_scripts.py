import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import hygiene_scan  # noqa: E402


def run_script(name, home, *args):
    return subprocess.run(
        ["bash", str(REPO / name), *args],
        env={**os.environ, "HOME": str(home)},
        cwd=home,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def archive_dir(home):
    (archive,) = (home / "Projects" / "Archive").iterdir()
    return archive


def snapshot(home):
    return sorted(str(path.relative_to(home)) for path in home.rglob("*"))


def test_cleanup_dry_run_changes_nothing(tmp_path):
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Downloads" / "app.dmg").write_text("x")
    (tmp_path / "Projects" / "p" / ".pytest_cache").mkdir(parents=True)
    before = snapshot(tmp_path)

    assert "[DRY-RUN] mv" in run_script("hygiene-cleanup.sh", tmp_path)
    assert snapshot(tmp_path) == before


def test_cleanup_does_not_evaluate_file_names(tmp_path):
    (tmp_path / "Downloads").mkdir()
    name = "a'; touch pwned; '.dmg"
    (tmp_path / "Downloads" / name).write_text("x")

    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    assert not (tmp_path / "pwned").exists()
    assert (archive_dir(tmp_path) / "dmgs" / name).read_text() == "x"


def test_cleanup_archives_without_overwriting_or_deleting(tmp_path):
    project = tmp_path / "Projects" / "p"
    (tmp_path / "Downloads").mkdir()
    for run in ("first", "second"):
        (tmp_path / "Downloads" / "app.dmg").write_text(run)
        (project / ".pytest_cache").mkdir(parents=True)
        (project / ".pytest_cache" / "f").write_text(run)
        (project / "dangling").symlink_to(tmp_path / "missing")
        run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    archive = archive_dir(tmp_path)
    assert (archive / "dmgs" / "app.dmg").read_text() == "first"
    assert (archive / "dmgs" / "app.dmg.1").read_text() == "second"
    assert (archive / "misc" / "pytest_cache" / "f").read_text() == "first"
    assert (archive / "misc" / "pytest_cache.1" / "f").read_text() == "second"
    assert (archive / "misc" / "dangling").is_symlink()
    assert (archive / "misc" / "dangling.1").is_symlink()


def test_cleanup_manifest_records_where_each_entry_came_from(tmp_path):
    origins = [tmp_path / "Projects" / name / ".pytest_cache" for name in ("a", "b c")]
    for origin in origins:
        origin.mkdir(parents=True)

    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    manifest = archive_dir(tmp_path) / "manifest.tsv"
    restore = 'while IFS=$\'\\t\' read -r dest src; do eval "mv -- $dest $src"; done <"$1"'
    subprocess.run(["bash", "-c", restore, "restore", str(manifest)], check=True)
    assert all(origin.is_dir() for origin in origins)


def test_quick_scan_ignores_archived_broken_links(tmp_path):
    (tmp_path / "Projects" / "p").mkdir(parents=True)
    (tmp_path / "Projects" / "p" / "dangling").symlink_to(tmp_path / "missing")
    assert "dangling" in run_script("hygiene-scan.sh", tmp_path)

    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    assert "dangling" not in run_script("hygiene-scan.sh", tmp_path)


def test_venv_with_project_is_not_an_orphan_when_a_root_is_missing(tmp_path):
    (tmp_path / "Projects" / "myapp").mkdir(parents=True)
    (tmp_path / ".local" / "venvs" / "myapp").mkdir(parents=True)

    assert "ORPHAN VENV" not in run_script("hygiene-scan.sh", tmp_path)
    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    assert (tmp_path / ".local" / "venvs" / "myapp").is_dir()


def test_find_caches_keeps_caches_whose_size_is_unknown(monkeypatch, tmp_path):
    (tmp_path / "node_modules").mkdir()
    monkeypatch.setattr(hygiene_scan, "CACHE_SCAN_ROOTS", [tmp_path])
    monkeypatch.setattr(hygiene_scan, "size_of", lambda path: "unknown")

    hits, _ = hygiene_scan.find_caches()

    assert [hit.path for hit in hits] == [tmp_path / "node_modules"]
