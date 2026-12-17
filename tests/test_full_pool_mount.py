"""Exercise the one-way optional Pages mount without running either daily pipeline."""
from hashlib import sha256
from pathlib import Path

import pytest

from scripts import candidate_profit_pages as pages
from scripts.rc25 import pages as rc25


def publish(source, name, raw):
    (source / (name + ".html")).write_bytes(raw)
    (source / (name + ".sha256")).write_text(sha256(raw).hexdigest() + "\n")


@pytest.fixture
def case(tmp_path, monkeypatch):
    source, site = tmp_path / "full-pool", tmp_path / "_site"
    source.mkdir()
    site.mkdir()
    (tmp_path / "decision.html").write_text("template")
    (site / "index.html").write_text("formal")
    (site / "revision.json").write_text("{}")
    monkeypatch.setattr(pages, "_materialize_ridge_delivery", lambda *_: {"summary_ready": True})
    monkeypatch.setattr(rc25, "stage", lambda *_: "frozen")
    publish(source, "index", b"primary" * 50000)
    publish(source, "rescue", b"rescue")
    (source / "private.txt").write_text("must never be copied")
    return source, site


def check(case, expected=None):
    source, site = case
    result = pages.materialize_delivery(source.parent, site)
    assert result == {"summary_ready": True, "rc25_release": "frozen"}
    files = {str(f.relative_to(site)): f.read_bytes() for f in site.rglob("*") if f.is_file()}
    required = {"index.html": b"formal", "revision.json": b"{}"}
    if expected is not None:
        required["full-pool/index.html"] = expected
    assert files == required


def test_only_verified_standalone_entry_is_mounted(case):
    check(case, b"primary" * 50000)


@pytest.mark.parametrize("fault", ["missing", "corrupt", "empty", "large", "symlink", "no_hash",
                                   "malformed_hash", "large_hash", "symlink_hash", "directory"])
def test_entry_failure_uses_checked_backup(case, fault):
    source, _ = case
    html, digest = source / "index.html", source / "index.sha256"
    if fault == "missing":
        html.unlink()
    elif fault == "corrupt":
        html.write_bytes(b"bad")
    elif fault == "empty":
        publish(source, "index", b"")
    elif fault == "large":
        publish(source, "index", b"x" * (1024 * 1024 + 1))
    elif fault == "no_hash":
        digest.unlink()
    elif fault == "malformed_hash":
        digest.write_text(digest.read_text() + "\n")
    elif fault == "large_hash":
        digest.write_text("x" * 2048)
    elif fault == "directory":
        html.unlink()
        html.mkdir()
    else:
        path = html if fault == "symlink" else digest
        actual = path.rename(source / "redirect")
        path.symlink_to(actual)
    check(case, b"rescue")


@pytest.mark.parametrize("fault", ["both_invalid", "source_symlink", "target_symlink", "missing",
                                   "unexpected_error", "write_error"])
def test_optional_failure_does_not_change_formal_delivery(case, fault, monkeypatch):
    source, site = case
    if fault == "both_invalid":
        (source / "index.sha256").unlink()
        (source / "rescue.html").write_bytes(b"bad")
    elif fault == "source_symlink":
        source.symlink_to(source.rename(source.with_name("actual")), target_is_directory=True)
    elif fault == "target_symlink":
        (site / "full-pool").symlink_to(site, target_is_directory=True)
    elif fault == "missing":
        source.rename(source.with_name("removed"))
    elif fault == "unexpected_error":
        def fail(*args):
            raise RuntimeError("simulated optional mount failure")
        monkeypatch.setattr(pages, "_mount_full_pool", fail)
    else:
        def fail(*args):
            raise OSError("read-only filesystem")
        monkeypatch.setattr(Path, "replace", fail)
    check(case)


def test_formal_errors_are_never_suppressed(case, monkeypatch):
    def fail(*args):
        raise RuntimeError("formal validation")
    monkeypatch.setattr(rc25, "stage", fail)
    with pytest.raises(RuntimeError, match="formal validation"):
        check(case)
