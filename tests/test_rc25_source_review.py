"""Protect archived compatibility sources while validating the active calendar."""
from hashlib import sha256
from pathlib import Path

import pytest

from tests import top1_paper_source_delta as audit


@pytest.mark.parametrize("name, original", [
    ("tests/test_compact_statistics_window.py", "3e406dcbbbbca3220daf8bc88ae81ced879bd87b6045455f043e48d995ff73db"),
    ("tests/test_compact_statistics_window_frontend.py", "7f7581f2510f533dce9c9275c2e6903afc028a08880e6b8d8cfc2a01d44dc632"),
])
def test_compact_date_review_retains_original_source(name, original):
    source = (Path(__file__).resolve().parents[1] / name).read_bytes()
    assert sha256(audit.before_compact_dates(name, source)).hexdigest() == original
    with pytest.raises(AssertionError):
        audit.before_compact_dates(name, source + b" ")


def test_pages_queue_recovers_all_predecessors_and_only_repins_pages():
    import json

    root = Path(__file__).resolve().parents[1]
    deploy = ".github/workflows/deploy_dc20_pages.yml"
    manifest = "models/decision_model_freeze.json"
    inventory = "forward/model_inventory.json"
    prior = {}
    review = audit.PAGES_QUEUE
    for path, record in audit._parse(audit._read(review), review).items():
        assert path.startswith(("tests/", "scripts/", "work/profit_1000_upgrade/", "src/top10decision/decision/")) or path in {manifest, inventory, deploy}
        current = (root / path).read_bytes()
        prior[path] = audit.before_pages_queue(path, current)
        assert sha256(prior[path]).hexdigest() == record["base_sha256"]
        with pytest.raises(AssertionError):
            audit.before_pages_queue(path, current + b"\n")

    updated = (root / deploy).read_bytes()
    assert updated == prior[deploy].replace(b"'deployment_in_progress', 'syncing_files'",
                                           b"'deployment_queued', 'deployment_in_progress', 'syncing_files'")
    pins = json.loads(prior[manifest])
    pins["pinned_files"][deploy] = sha256(updated).hexdigest()
    raw = audit.before_schedule(manifest, (root / manifest).read_bytes())
    assert json.loads(raw) == pins
    expected = json.loads(prior[inventory])
    entry, = (a for a in expected["assets"] if a["path"] == manifest)
    entry.update(sha256=sha256(raw).hexdigest(), bytes=len(raw))
    assert json.loads(audit.before_schedule(inventory, (root / inventory).read_bytes())) == expected



def test_schedule_review_preserves_all_historical_sources_and_model_parameters():
    import json

    root = Path(__file__).resolve().parents[1]
    manifest = "models/decision_model_freeze.json"
    inventory = "forward/model_inventory.json"
    pins = {".github/workflows/run_primary_d_daily.yml", ".github/workflows/run_decision_daily.yml",
            ".github/workflows/verify_decision_observations.yml",
            "tests/test_primary_three_rank_p0.py", "tests/test_writer_workflow_hardening.py"}
    prior = {}
    for path, record in audit._parse(audit._read(audit.SCHEDULE), audit.SCHEDULE).items():
        assert path in pins | {manifest, inventory} or (
            path.startswith(("tests/", "work/profit_1000_upgrade/candidate_", "src/top10decision/decision/candidate_"))
            and path.endswith(".py") and ".." not in Path(path).parts)
        current = (root / path).read_bytes()
        prior[path] = audit.before_schedule(path, current)
        assert sha256(prior[path]).hexdigest() == record["base_sha256"]
        with pytest.raises(AssertionError):
            audit.before_schedule(path, current + b"\n")
    expected = json.loads(prior[manifest])
    for path in pins:
        assert expected["pinned_files"][path] == sha256(prior[path]).hexdigest()
        expected["pinned_files"][path] = sha256((root / path).read_bytes()).hexdigest()
    raw = audit.before_calendar(manifest, (root / manifest).read_bytes())
    assert json.loads(raw) == expected
    inventory_expected = json.loads(prior[inventory])
    entry, = (a for a in inventory_expected["assets"] if a["path"] == manifest)
    entry.update(sha256=sha256(raw).hexdigest(), bytes=len(raw))
    assert json.loads(audit.before_calendar(inventory, (root / inventory).read_bytes())) == inventory_expected
