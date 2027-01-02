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
    monkeypatch.setattr(rc25, "stage", lambda *args, daily_navigation: "frozen")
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
        required["full-pool/index.html"] = required["full-pool/daily.html"] = expected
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
    def fail(*args, daily_navigation):
        raise RuntimeError("formal validation")
    monkeypatch.setattr(rc25, "stage", fail)
    with pytest.raises(RuntimeError, match="formal validation"):
        check(case)


@pytest.mark.parametrize("entry,side,label", [
    ("decision.html", "formal", "正式版"),
    ("full-pool/index.html", "full", "全池版"),
    ("full-pool/rescue.html", "full", "全池版"),
])
def test_daily_brand_across_templates(entry, side, label):
    from scripts.daily_brand import daily_brand

    raw = (Path(__file__).resolve().parents[1] / entry).read_bytes()
    result = daily_brand(raw, side)
    html = result.decode()
    title = f"DC20 {label} · 每日名单"
    assert f'aria-label="{title}"' in html
    assert f'DC20 <span class="dc20-edition">{label}</span>' in html
    assert '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,' in html
    assert daily_brand(result, side) == result
    if side == "formal":
        assert f'document.title = "{title}";' in html
        assert "<title>DC2.0 Decision 竞价研究</title>" in html
    else:
        assert f"<title>{title}</title>" in html and f": '{title}';" in html
        assert "img-src data:;" in html and "$('branch')" not in html
        assert html.split('id="seed">', 1)[1].split("</script>", 1)[0] == (
            raw.decode().split('id="seed">', 1)[1].split("</script>", 1)[0])


@pytest.mark.parametrize("entry", ["index", "rescue"])
def test_rotation_viewer_is_linked_only_when_mounted(case, entry):
    source, site = case
    root = source.parent
    publish(source, entry, (Path(__file__).resolve().parents[1] / "full-pool" / (entry + ".html")).read_bytes())
    if entry == "rescue":
        (source / "index.html").unlink()
    target = site / "full-pool"
    pages._mount_full_pool(root, site)
    assert b'rotation.html' not in (target / "index.html").read_bytes()

    watch = root / "rotation" / "watch.html"
    watch.parent.mkdir()
    watch.write_bytes((Path(__file__).resolve().parents[1] / "rotation/watch.html").read_bytes())
    pages._mount_full_pool(root, site)
    viewer = (target / "rotation.html").read_text()
    assert "<h1>行业轮动研究台</h1>" in viewer and "rotation-data/latest.json" in viewer
    for name in ("index.html", "daily.html"):
        html = (target / name).read_text()
        nav = html.split('<nav class="workspace-nav"', 1)[1].split("</nav>", 1)[0]
        assert nav.count('href="rotation.html" target="_blank" rel="noopener noreferrer"') == 1
        assert nav.index("全榜风险观察") < nav.index("行业轮动研究台 ↗") < nav.index('href="#paper"')
        assert "rotation-data/latest.json" not in html


def test_full_pool_web_mount_preserves_standalone_and_shares_one_checked_backup(tmp_path, monkeypatch):
    import json
    import shutil

    root = Path(__file__).resolve().parents[1]
    source = tmp_path / "full-pool"
    site = tmp_path / "_site"
    source.mkdir()
    site.mkdir()
    for name in ("index", "rescue", "risk", "lab"):
        for ext in (".sha256", ".html"):
            shutil.copyfile(root / "full-pool" / (name + ext), source / (name + ext))

    monkeypatch.setenv("GITHUB_RUN_NUMBER", "7")
    monkeypatch.setenv("GITHUB_RUN_ID", "1042")
    original = (source / "index.html").read_bytes()
    reader = (root / "full-pool/live.js").read_bytes()
    assert reader in original and reader in (source / "rescue.html").read_bytes()
    tag = b'<script type="application/json" id="seed">'
    seed = original.split(tag)[1].split(b"</script>")[0]
    digest = sha256(seed).hexdigest()
    pages._mount_full_pool(tmp_path, site)
    target = site / "full-pool"
    meta = json.loads((target / "mirror.json").read_bytes())
    assert meta["build"] == 1042
    assert meta["files"] == {"latest.json": digest}
    assert meta["asof"] == json.loads(seed)["asof"]
    assert (source / "index.html").read_bytes() == original
    assert (target / f"snapshot-{digest}.json").read_bytes() == seed
    assert len(list(target.glob("snapshot-*.json"))) == 1
    for name in ("index", "daily", "risk", "lab"):
        html = (target / (name + ".html")).read_bytes()
        release = json.loads(html.split(b"const release = ", 1)[1].split(b";", 1)[0])
        assert (release["version"], release["build"]) == (meta["version"], meta["build"])
        assert tag + b"</script>" in html and seed not in html
        assert digest.encode() in html and b"const release = null;" not in html
        if b"connect-src " in html:
            assert b"connect-src 'self' " in html
    assert (target / "index.html").read_bytes() == (target / "daily.html").read_bytes()
    assert not (site / "index.html").exists()

