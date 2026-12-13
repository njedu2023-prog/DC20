"""No API calls, deployment or scoring. Reuse the isolated signed-day fixtures."""
from datetime import datetime
import io

import pytest

from scripts import candidate_delivery_watchdog as watchdog
from scripts import candidate_runtime_preflight as gate
from scripts.rc25 import policy
from tests.test_candidate_delivery_watchdog import Fake, raw
from tests.test_rc25_release import CODES, frozen, read


NOW = datetime.fromisoformat("2026-12-14T22:00:00+08:00")
REPORT = watchdog.PUBLIC + "rc25.json"


def fixture(day, *, partial=False):
    f = Fake()
    d = day["signal_date"]
    timing = {k: day[k] for k in ("signal_date", "exec_date", "exit_date")}
    calendar = b"exchange,cal_date,is_open\nSSE,20261214,1\nSSE,20261215,1\nSSE,20261216,1\n"
    f.files["data/market/trade_cal_sse.csv"] = calendar
    p0 = raw({"rows": day["rows"]})
    f.files[f"outputs/decision/three_rank_top10_{d}.json"] = p0
    f.files[f"outputs/decision/primary_d_receipt_{d}.json"] = raw(dict(
        **timing, primary_status="READY", generation_mode="NATURAL",
        inputs={"calendar": {"sha256": watchdog.digest(calendar)}}, outputs={"json_sha256": watchdog.digest(p0)}))
    day["p0_file_sha256"] = watchdog.digest(p0)
    f.files[policy.LOCK] = read(policy.LOCK)
    f.files[policy.CONFIG] = raw(policy.ACTIVE)
    f.files[watchdog.PUBLIC + f"day_{d}.json"] = raw(day)
    entry = dict(signal_date=d, sha256=watchdog.digest(raw(day)))
    f.files[watchdog.PUBLIC + "index.json"] = raw({"days": [entry]})
    if not partial:
        groups = {g: dict(daily_sequence=[dict(signal_date=d, ts_code=c, formal_projection_sha256=watchdog.canonical(day))])
                  for g, c in zip(("candidate_top1", "candidate_top2"), CODES)}
        f.files[watchdog.PUBLIC + "summary.json"] = raw(dict(groups=groups))
    else:
        f.public_core_status = lambda *args: dict(status="CORE_DELIVERED_AUX_PENDING")
    info = day["rc25"]
    identity = {k: info[k] for k in ("model_id", "lock_sha256")}
    codes = info["final_codes"]
    rows = [dict(ts_code=c, rank=i+1, name=c, ridge_rank=CODES.index(c)+1) for i,c in enumerate(codes)]
    monitor = None if partial else dict(rows=[dict(signal_date=d, slots=[dict(ts_code=c) for c in codes[:2]])])
    report = raw(dict(**identity, days=[dict(**entry, rows=rows, decision=info["decision"], reason=info["reason"])],
                      monitor=monitor))
    html = b"rc25"
    revision = raw(dict(signal_date=d, rc25_release=dict(
        **identity, url=REPORT, sha256=watchdog.digest(report), html_sha256=watchdog.digest(html))))
    f.live_files = {REPORT: report, "revision.json": revision, "index.html": html}
    f.public_file = f.live_files.__getitem__
    return f


@pytest.mark.parametrize("partial", [True, False])
def test_final_seats_and_ridge_summary_are_separate(frozen, tmp_path, partial):
    client = fixture(frozen, partial=partial)
    result = watchdog.inspect(client, NOW)
    assert result["top2"] == [CODES[0], CODES[2]]
    assert result["status"] == ("CORE_DELIVERED_AUX_PENDING" if partial else "FORMAL_TOP2_LEDGER_AND_PAGE_PRESENT")
    out = tmp_path / "summary.md"
    watchdog.write_delivery_summary(result, out)
    html = out.read_text()
    assert "RC25" in html and CODES[2] in html and CODES[1] not in html and not client.posts


@pytest.mark.parametrize("partial", [True, False])
@pytest.mark.parametrize("stale", ["html", "digest", "seats", "lock", "monitor"])
def test_no_claim_or_replacement_on_unverified_delivery(frozen, partial, stale):
    client = fixture(frozen, partial=partial)
    report = watchdog.document(client.live_files[REPORT])
    revision = watchdog.document(client.live_files["revision.json"])
    if stale == "html":
        client.live_files["index.html"] = b"stale"
    if stale == "seats":
        report["days"][0]["rows"][1]["ts_code"] = CODES[1]
    if stale == "lock":
        revision["rc25_release"]["lock_sha256"] = "f"*64
    if stale == "monitor":
        if partial:
            report["monitor"] = {"rows": []}
        else:
            report["monitor"]["rows"][0]["slots"][1]["ts_code"] = CODES[1]
    client.live_files[REPORT] = raw(report)
    revision["rc25_release"]["sha256"] = "a"*64 if stale == "digest" else watchdog.digest(raw(report))
    client.live_files["revision.json"] = raw(revision)
    result = watchdog.inspect(client, NOW)
    assert result["status"] == "NEEDS_DEPLOYMENT" and result["workflow"] == watchdog.PUBLISHER
    assert result["existing_formal"] and "top2" not in result and not client.posts


def test_d_fallback_disclosed_in_summary(frozen, tmp_path):
    frozen["rc25"].update(policy.unchanged(frozen["rows"], "FALLBACK_D"), inputs={}, predictions={}, reason="BAD_D")
    result = watchdog.inspect(fixture(frozen), NOW)
    assert result["top2"] == CODES[:2]
    out = tmp_path / "summary.md"
    watchdog.write_delivery_summary(result, out)
    assert "沿用 Ridge" in out.read_text()


def test_rollback_preserves_frozen_day_but_never_manufactures_a_record(frozen):
    client = fixture(frozen)
    client.files[policy.CONFIG] = raw(dict(policy.ACTIVE, enabled=False))
    assert watchdog.inspect(client, NOW)["top2"] == [CODES[0], CODES[2]]
    del frozen["rc25"]
    client.files[watchdog.PUBLIC + "day_20261214.json"] = raw(frozen)
    client.files[watchdog.PUBLIC + "index.json"] = raw(dict(days=[
        dict(signal_date="20261214", sha256=watchdog.digest(raw(frozen)))]))
    client.files[policy.CONFIG] = raw(policy.ACTIVE)
    with pytest.raises(ValueError, match="MISSING_FROZEN_RC25_NO_OVERWRITE"):
        watchdog.inspect(client, NOW)
    assert not client.posts


@pytest.mark.parametrize("path,mb", [("/git/trees/"+"a"*40+"?recursive=1", 16),
    ("/git/trees/main?recursive=1", 8), ("/git/trees/"+"a"*40, 8), ("/actions/runs/7", 8)])
def test_only_pinned_recursive_tree_get_has_larger_read_limit(monkeypatch, path, mb):
    limit = mb * 1024**2
    payload = b"{}" + b" "*(limit-2)
    monkeypatch.setattr(watchdog.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(payload))
    client = watchdog.GitHub("fixture")
    assert client.request(path) == {}
    payload += b" "
    with pytest.raises(ValueError, match="RESPONSE_TOO_LARGE"):
        client.request(path)


def test_truncated_tree_still_rejected():
    head, sha = "a"*40, "b"*40
    client = watchdog.GitHub("fixture")
    client.request = {"/git/commits/"+head: dict(sha=head, tree=dict(sha=sha)),
                      "/git/trees/"+sha+"?recursive=1": dict(sha=sha, truncated=True, tree=[])}.__getitem__
    with pytest.raises(ValueError, match="APPROVAL_TREE_INCOMPLETE"):
        gate.remote_surface(client, head)
