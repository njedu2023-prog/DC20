"""Independent risk publication, with no network or changes to formal records."""
import json
from pathlib import Path
import re
import subprocess

import pytest

from scripts.rc25 import pages


def read(root, name):
    return (root / name).read_bytes()


def write(root, name, raw):
    (root / name).parent.mkdir(exist_ok=True, parents=True)
    (root / name).write_bytes(raw)


def test_observer_runs_after_rankings_and_keeps_history_link(tmp_path, monkeypatch):
    root = Path(pages.__file__).resolve().parents[2]
    for name in ("index.html", "decision.html"):
        write(tmp_path, name, read(root, "decision.html"))
    write(tmp_path, "revision.json", b'{"signal_date":"20261215"}')

    def run(cmd, *, cwd, check, timeout):
        assert cwd == root and check and timeout == 90 and "--live" not in cmd
        assert cmd[1:3] == ["risk/build.py", "--site"]
        assert json.loads(read(tmp_path, pages.PATH))["primary_signal_date"] == "20261215"
        assert read(tmp_path, "daily.html") == read(tmp_path, "decision.html")
        write(Path(cmd[3]), "index.html", b"independent")
        write(Path(cmd[3]), "state.json", b"{}")

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", run)
        release = pages.stage(root, tmp_path, read, write, lambda d: json.dumps(d).encode())
    assert read(tmp_path, "risk/index.html") == b"independent"
    assert read(tmp_path, "risk/state.json") == b"{}"
    html = read(tmp_path, "index.html")
    assert pages.policy.digest(html) == release["html_sha256"]
    assert html == read(tmp_path, "daily.html") == read(tmp_path, "decision.html")
    assert html.count(b'href="risk/?d=20261215"') == 1
    script = re.search(r'<script id="risk-observer-date">(.*?)</script>', html.decode(), re.S)[1]
    js = """const link = {}, document = {getElementById:()=>link}, location = {search:'?d=20261214'};
    """ + script + """
    require('assert').strictEqual(link.href, 'risk/?d=20261214');"""
    subprocess.run(["node", "-e", js], check=True)


@pytest.mark.parametrize("failure", ["timeout", "nonzero", "empty"])
def test_failure_isolated_from_formal_release(tmp_path, monkeypatch, failure):
    def run(cmd, **kwargs):
        write(Path(cmd[3]), "state.json", b"partial")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(cmd, 90)
        if failure == "nonzero":
            raise subprocess.CalledProcessError(1, cmd)
        write(Path(cmd[3]), "index.html", b"")

    monkeypatch.setattr(subprocess, "run", run)
    write(tmp_path, "revision.json", b"unchanged")
    pages._stage_risk(tmp_path, tmp_path, write)
    assert read(tmp_path, "revision.json") == b"unchanged"
    assert "本次风险观察未生成" in read(tmp_path, "risk/index.html").decode()
    assert not (tmp_path / "risk/state.json").exists()
    assert not list(tmp_path.glob(".risk-*"))


def test_only_deployment_can_request_live_build(tmp_path, monkeypatch):
    site = tmp_path / "_site"
    for key, value in dict(GITHUB_ACTIONS="true", GITHUB_JOB="deploy", GITHUB_WORKSPACE=str(tmp_path),
                           GITHUB_REPOSITORY="njedu2023-prog/DC20", GITHUB_REF="refs/heads/main").items():
        monkeypatch.setenv(key, value)
    assert not pages._risk_live(tmp_path, site)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert pages._risk_live(tmp_path, site)
    assert not pages._risk_live(tmp_path, tmp_path / "stage")
    monkeypatch.setenv("GITHUB_JOB", "test")
    assert not pages._risk_live(tmp_path, site)
