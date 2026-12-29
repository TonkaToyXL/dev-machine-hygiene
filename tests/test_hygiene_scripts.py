import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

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


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any directory")
def test_venv_is_kept_when_a_project_root_cannot_be_searched(tmp_path):
    (tmp_path / ".local" / "venvs" / "myapp").mkdir(parents=True)
    (tmp_path / "Documents" / "myapp").mkdir(parents=True)
    (tmp_path / "Documents").chmod(0)
    try:
        scan = run_script("hygiene-scan.sh", tmp_path)
        run_script("hygiene-cleanup.sh", tmp_path, "--execute")
    finally:
        (tmp_path / "Documents").chmod(0o755)

    assert "ORPHAN VENV" not in scan
    assert "SKIP VENV" in scan
    assert (tmp_path / ".local" / "venvs" / "myapp").is_dir()


def test_archive_is_skipped_however_the_filesystem_spells_it(tmp_path):
    (tmp_path / "Projects" / "archive").mkdir(parents=True)
    if not (tmp_path / "Projects" / "Archive").exists():
        pytest.skip("case-sensitive filesystem")
    (tmp_path / "Projects" / "p").mkdir()
    (tmp_path / "Projects" / "p" / "dangling").symlink_to(tmp_path / "missing")

    run_script("hygiene-cleanup.sh", tmp_path, "--execute")
    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    (archive,) = (tmp_path / "Projects" / "archive").iterdir()
    assert [path.name for path in (archive / "misc").iterdir()] == ["dangling"]
    assert "dangling" not in run_script("hygiene-scan.sh", tmp_path)


def test_launchagent_is_matched_by_label_not_file_name(monkeypatch, tmp_path):
    agents = tmp_path / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    (agents / "file-name.plist").write_bytes(plistlib.dumps({"Label": "com.example.other label"}))
    (agents / "broken.plist").write_text("not a plist")
    monkeypatch.setattr(hygiene_scan, "HOME", tmp_path)
    monkeypatch.setattr(
        hygiene_scan,
        "run",
        lambda args: "PID\tStatus\tLabel\n-\t3\tcom.example.other label\n-\t1\tbroken",
    )

    labels = [hit.label for hit in hygiene_scan.find_launchagent_issues()]

    assert labels == ["broken", "com.example.other label"]


def test_folder_holding_only_ds_store_counts_as_empty(monkeypatch, tmp_path):
    for name in ("finder-only", "used"):
        (tmp_path / "Documents" / name).mkdir(parents=True)
        (tmp_path / "Documents" / name / ".DS_Store").write_text("x")
    (tmp_path / "Documents" / "used" / "notes.txt").write_text("x")
    monkeypatch.setattr(hygiene_scan, "HOME", tmp_path)
    monkeypatch.setattr(hygiene_scan, "PROJECTS", tmp_path / "Projects")

    assert hygiene_scan.find_orphans() == [tmp_path / "Documents" / "finder-only"]

    empty_dirs = run_script("hygiene-scan.sh", tmp_path).split("-- Orphan venvs")[0]
    assert "finder-only" in empty_dirs
    assert "used" not in empty_dirs


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any directory")
def test_venv_is_kept_when_a_symlinked_root_is_unreachable(tmp_path):
    (tmp_path / ".local" / "venvs" / "myapp").mkdir(parents=True)
    (tmp_path / "locked" / "Documents" / "myapp").mkdir(parents=True)
    (tmp_path / "Documents").symlink_to(tmp_path / "locked" / "Documents")
    (tmp_path / "locked").chmod(0)
    try:
        scan = run_script("hygiene-scan.sh", tmp_path)
        run_script("hygiene-cleanup.sh", tmp_path, "--execute")
    finally:
        (tmp_path / "locked").chmod(0o755)

    assert "SKIP VENV" in scan
    assert (tmp_path / ".local" / "venvs" / "myapp").is_dir()


def test_venv_project_is_found_through_a_symlinked_root(tmp_path):
    (tmp_path / ".local" / "venvs" / "myapp").mkdir(parents=True)
    (tmp_path / "elsewhere" / "myapp").mkdir(parents=True)
    (tmp_path / "Documents").symlink_to(tmp_path / "elsewhere")

    assert "ORPHAN VENV" not in run_script("hygiene-scan.sh", tmp_path)
    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    assert (tmp_path / ".local" / "venvs" / "myapp").is_dir()


def test_full_scan_prunes_only_the_cleanup_archive(monkeypatch, tmp_path):
    projects = tmp_path / "Projects"
    archived = projects / "archive"
    unrelated = tmp_path / "Documents" / "archive"
    for folder in (archived, unrelated):
        folder.mkdir(parents=True)
        (folder / "dangling").symlink_to(tmp_path / "missing")
    if not (projects / "Archive").exists():
        pytest.skip("case-sensitive filesystem")
    monkeypatch.setattr(hygiene_scan, "PROJECTS", projects)
    monkeypatch.setattr(hygiene_scan, "PROJECT_SCAN_ROOTS", [projects, tmp_path / "Documents"])

    assert hygiene_scan.find_broken_links() == [unrelated / "dangling"]


@pytest.mark.parametrize("symlinked", [False, True])
def test_archived_venv_does_not_count_as_a_project(tmp_path, symlinked):
    if symlinked:
        (tmp_path / "elsewhere").mkdir()
        (tmp_path / "Projects").symlink_to(tmp_path / "elsewhere")
    archive = tmp_path / "Projects" / "Archive"
    (archive / "2000-01-machine-hygiene" / "orphan-venvs" / "gone").mkdir(parents=True)
    (archive / "kept").mkdir()
    for name in ("gone", "kept"):
        (tmp_path / ".local" / "venvs" / name).mkdir(parents=True)

    scan = run_script("hygiene-scan.sh", tmp_path)
    run_script("hygiene-cleanup.sh", tmp_path, "--execute")

    assert "venvs/gone" in scan
    assert "venvs/kept" not in scan
    assert not (tmp_path / ".local" / "venvs" / "gone").exists()
    assert (tmp_path / ".local" / "venvs" / "kept").is_dir()
