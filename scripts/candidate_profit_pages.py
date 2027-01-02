"""Materialize and bind the active candidate's small versioned Pages view."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from top10decision.decision import candidate_profit_publication as projection
from top10decision.decision import candidate_formal_shadow_summary as ledger

CONFIG = "models/decision_candidate_profit_activation_v1.json"
PREFIX = "outputs/decision/candidate_profit_v1/"


def verify_public(site_root, fetch_bytes):
    """Require exact deployed bytes, including the newest frozen daily ranking."""
    site = Path(site_root).resolve(strict=True)
    revision_raw = safe_read(site, "revision.json")
    if fetch_bytes("revision.json") != revision_raw:
        raise ValueError("candidate Pages revision has not converged")
    revision = json.loads(revision_raw)
    from scripts.rc25.pages import verify
    verify(site, revision, safe_read, fetch_bytes)
    delivery = revision.get("candidate_profit_delivery")
    if delivery is not None:
        if (delivery.get("schema_version") != "dc20_candidate_delivery_isolation_v1"
            or delivery.get("status") not in ("PARTIAL", "UNAVAILABLE")
            or delivery.get("signal_date") != revision.get("signal_date")
            or delivery.get("summary_status") != "UNAVAILABLE"
            or delivery.get("new_freeze_created") is not False
            or delivery.get("historical_results_rewritten") is not False
            or any(key in revision for key in ("candidate_profit_summary_url", "candidate_profit_summary_sha256",
                                                "profit_paper_account_url", "profit_paper_account_sha256"))):
            raise ValueError("invalid candidate delivery isolation envelope")
        relatives = ["index.html", "decision.html"]
        if delivery["status"] == "PARTIAL":
            for role in ("activation", "index"):
                relative = revision[f"candidate_profit_{role}_url"]
                if hashlib.sha256(safe_read(site, relative)).hexdigest() != revision[f"candidate_profit_{role}_sha256"]:
                    raise ValueError("isolated candidate Pages binding changed")
                relatives.append(relative)
            index = json.loads(safe_read(site, PREFIX + "index.json"))
            relatives += [entry["path"] for entry in index["days"]]
        for relative in relatives:
            if fetch_bytes(relative) != safe_read(site, relative):
                raise ValueError("candidate Pages bytes have not converged: " + relative)
        return {"status": delivery["status"], "current_ranking_status": delivery["current_ranking_status"],
                "summary_status": "UNAVAILABLE", "verified_files": len(relatives) + 1}
    relatives = ["index.html", "decision.html"]
    for role in ("activation", "index", "summary"):
        relative = revision[f"candidate_profit_{role}_url"]
        expected = safe_read(site, relative)
        if hashlib.sha256(expected).hexdigest() != revision[f"candidate_profit_{role}_sha256"]:
            raise ValueError("local candidate Pages binding changed")
        relatives.append(relative)
    index = json.loads(safe_read(site, PREFIX + "index.json"))
    if index["days"]:
        relatives.append(index["days"][-1]["path"])
    for relative in relatives:
        if fetch_bytes(relative) != safe_read(site, relative):
            raise ValueError("candidate Pages bytes have not converged: " + relative)
    return {"enabled": revision["candidate_profit_activation"]["enabled"],
            "status": index["status"], "verified_files": len(relatives) + 1}


def safe_read(root, relative):
    path = root / relative
    if path.is_symlink() or any(p.is_symlink() for p in path.parents) or not path.is_file():
        raise ValueError("regular candidate Pages file required: " + relative)
    if not 0 < path.stat().st_size <= 32 * 1024**2:
        raise ValueError("candidate Pages file exceeds bound")
    return path.read_bytes()


def materialize(repo_root, site_root):
    root, site = Path(repo_root).resolve(strict=True), Path(site_root).resolve(strict=True)
    config_raw = safe_read(root, CONFIG)
    config = json.loads(config_raw)
    projection.validate_activation(config)
    index_raw = safe_read(root, PREFIX + "index.json")
    summary_raw = safe_read(root, PREFIX + "summary.json")
    index = projection.validate_public_index(index_raw, expected_sha256=hashlib.sha256(index_raw).hexdigest(), activation=config)
    summary = json.loads(summary_raw)
    ledger.validate_summary(summary, activation_config=config)
    if summary["published_signal_dates"] != [entry["signal_date"] for entry in index["days"]]:
        raise ValueError("candidate Pages index and ledger cover different frozen days")
    sequences = {name: {row["signal_date"]: row for row in summary["groups"][name]["daily_sequence"]}
                 for name in ledger.GROUPS}
    copies = {CONFIG: config_raw, PREFIX + "index.json": index_raw, PREFIX + "summary.json": summary_raw}
    for entry in index["days"]:
        relative = entry["path"]
        raw = safe_read(root, relative)
        day = projection.validate_public_day(raw, expected_sha256=entry["sha256"], activation=config)
        if (day["signal_date"] != entry["signal_date"]
                or day["snapshot_file_sha256"] != entry["snapshot_file_sha256"]
                or day["p0_file_sha256"] != entry["p0_file_sha256"]):
            raise ValueError("candidate Pages day identity changed")
        p0_raw = safe_read(root, "outputs/decision/three_rank_top10_" + day["signal_date"] + ".json")
        if hashlib.sha256(p0_raw).hexdigest() != day["p0_file_sha256"]:
            raise ValueError("candidate Pages frozen promotion source changed")
        for sequence in sequences.values():
            row = sequence[day["signal_date"]]
            if (row["formal_projection_sha256"] != ledger.canonical(day)
                    or row["snapshot_file_sha256"] != day["snapshot_file_sha256"]):
                raise ValueError("candidate Pages ranking and ledger identity differ")
        copies[relative] = raw
    for relative, raw in copies.items():
        target = site / relative
        if target.is_symlink() or any(p.is_symlink() for p in target.parents):
            raise ValueError("candidate Pages target is a symlink")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    revision_path = site / "revision.json"
    revision = json.loads(safe_read(site, "revision.json"))
    revision.update(
        candidate_profit_activation={k: config[k] for k in
            ("enabled", "activation_id", "effective_from_signal_date", "model_canonical_sha256")},
        candidate_profit_activation_url=CONFIG,
        candidate_profit_activation_sha256=hashlib.sha256(config_raw).hexdigest(),
        candidate_profit_index_url=PREFIX + "index.json",
        candidate_profit_index_sha256=hashlib.sha256(index_raw).hexdigest(),
        candidate_profit_summary_url=PREFIX + "summary.json",
        candidate_profit_summary_sha256=hashlib.sha256(summary_raw).hexdigest(),
    )
    revision_path.write_text(json.dumps(revision, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return {"status": index["status"], "days": len(index["days"]),
            "activation_id": config["activation_id"], "enabled": config["enabled"]}


def _write(site, relative, raw):
    target = site / relative
    if target.is_symlink() or any(p.is_symlink() for p in target.parents):
        raise ValueError('candidate Pages target is a symlink')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)


def _mount_full_pool(root, site):
    """Mount checked static full-pool pages without running research or network I/O."""
    import os
    from tempfile import TemporaryDirectory

    source = root / "full-pool"
    target = site / "full-pool"
    if source.is_symlink() or not source.is_dir() or target.is_symlink():
        return

    def read(name, limit):
        path = source / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("invalid full-pool entry")
        with path.open("rb") as stream:
            return stream.read(limit + 1)

    def checked(name):
        raw = read(name + ".html", 1024 * 1024)
        expected = read(name + ".sha256", 66)
        digest = hashlib.sha256(raw).hexdigest().encode("ascii")
        if len(raw) > 1024 * 1024 or expected not in (digest, digest + b"\n", digest + b"\r\n"):
            raise ValueError("full-pool entry checksum mismatch")
        return raw

    def stage(name, raw):
        target.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=site.parent) as tmp:
            ready = Path(tmp) / name
            ready.write_bytes(raw)
            ready.replace(target / name)

    for name in ("index", "rescue"):
        try:
            raw = checked(name)
        except (OSError, ValueError):
            continue
        from scripts.dc20_exit.core import overlay
        from scripts.daily_brand import daily_brand
        from scripts.industry_heat import add_industry_heat
        from scripts.x3_column import add_x3_column, full_view

        page = daily_brand(overlay(root, raw, "full"), "full")
        page = add_x3_column(page, "full")
        if (b'<!-- full-pool-x3-heading -->' in page
                or (b'id="dc20-x3"' in page and page.count(b'data-field="x3"') != 1)):
            raise ValueError("expected one full-pool X3 column")

        # Keep the checked HTML standalone in the repository. On Pages, serve
        # one immutable recovery file for all four views instead of repeatedly
        # downloading an old inline copy before the user's live feed can start.
        marker = b"const release = null; // FULL_POOL_PAGES"
        seed_tag = b'<script type="application/json" id="seed">'
        board = {}
        meta = None
        release = None
        if page.count(marker) == 1 and raw.count(seed_tag) == 1:
            import base64
            import gzip

            packet = raw.split(seed_tag, 1)[1].split(b"</script>", 1)[0]
            try:
                header = json.loads(packet)
                body = gzip.decompress(base64.b64decode(header["payload"], validate=True))
                data = json.loads(body)
                if (header["version"] != 1 or header["sha256"] != hashlib.sha256(body).hexdigest()
                        or data["side"] != "full" or data["asof"] != header["asof"]):
                    raise ValueError("invalid full-pool backup")
                digest = hashlib.sha256(packet).hexdigest()
                for row in data["rows"]:
                    board.setdefault(row["d"], set()).add(row["code"])
                meta = dict(asof=data["asof"], d=data["days"][-1]["d"],
                            days=len(data["days"]), rows=len(data["rows"]))
            except (OSError, EOFError, ValueError, IndexError, KeyError, TypeError):
                board.clear()
                print("::warning::Using standalone full-pool entry", file=sys.stderr)

        # Industry and stock comparisons use the same trading calendar but
        # independent dates and periods. Only stage stocks on the verified board.
        daily_page = add_industry_heat(root, page, "full", stage_cycle=stage, board=board)
        # Let the heading and controls paint before parsing the historical
        # heatmap. Keep the data and its view together, ahead of first use.
        heat_tag = b'<script type="application/json" id="dc-heat-data">'
        if daily_page.count(heat_tag) == daily_page.count(seed_tag) == 1:
            start = daily_page.index(heat_tag)
            end = daily_page.find(b"</head>", start)
            heat = daily_page[start:end]
            if (start < end < daily_page.index(seed_tag) and heat.count(b"</script>") == 2
                    and b'<script id="dc-heat-view">' in heat):
                daily_page = daily_page[:start] + daily_page[end:]
                daily_page = daily_page.replace(seed_tag, heat + seed_tag, 1)
        # The lab reads the same checked phase packet as the board. Live
        # research and history are fetched only in the separate lab window.
        paper = b'<a href="#paper"'
        if daily_page.count(paper) == 1:
            try:
                viewer = safe_read(root, "rotation/watch.html")
                if daily_page.count(heat_tag) == 1:
                    chart = daily_page.split(heat_tag, 1)[1].split(b"</script>", 1)[0]
                    cycle_id = json.loads(chart).get("cycles")
                    if (isinstance(cycle_id, str) and len(cycle_id) == 64
                            and all(c in "0123456789abcdef" for c in cycle_id)):
                        viewer = viewer.replace(b'content="" name="cycle-packet"',
                                                f'content="{cycle_id}" name="cycle-packet"'.encode(), 1)
                stage("rotation.html", viewer)
                link = ('<a href="rotation.html" target="_blank" rel="noopener noreferrer" '
                        'title="在新窗口查看热点预测、行业与个股周期、组合盈利和次日验证">行业轮动研究台 ↗</a>')
                daily_page = daily_page.replace(paper, link.encode() + b"\n      " + paper, 1)
            except (OSError, ValueError, AttributeError):
                print("::warning::Full-pool rotation viewer unavailable", file=sys.stderr)
        if meta is not None:
            try:
                version = hashlib.sha256(daily_page).hexdigest()
                # A different digest alone cannot distinguish a newer page from
                # an older mirror still being served by another cache edge.
                # Reusable Pages jobs have different caller-specific run counters.
                build = os.environ.get("GITHUB_RUN_ID", "")
                if build.isdecimal():
                    meta["build"] = int(build)
                stage("snapshot-" + digest + ".json", packet)
                stage("mirror.json", json.dumps(dict(meta, files={"latest.json": digest}, version=version)).encode())
                release = json.dumps(dict(meta, hash=digest, version=version)).encode()
            except OSError:
                print("::warning::Using standalone full-pool entry", file=sys.stderr)

        def slim(html):
            if release is None or html.count(marker) != 1 or html.count(seed_tag + packet) != 1:
                return html
            html = html.replace(seed_tag + packet, seed_tag, 1)
            html = html.replace(marker, b"const release = " + release + b";", 1)
            return html.replace(b"connect-src https:", b"connect-src 'self' https:", 1)

        daily_page = slim(daily_page)
        # Keep the daily header and industry links identical at both entry points.
        for entry in ("index.html", "daily.html"):
            stage(entry, daily_page)
        print(f"Mounted full-pool/{name}.html (SHA-256 {hashlib.sha256(daily_page).hexdigest()})", file=sys.stderr)

        # Both auxiliary views share the checked loader and content-addressed packet.
        if b"// FULL-POOL LOADER START" not in raw:
            return

        def extract(start, stop):
            if raw.count(start) != 1 or raw.count(stop) != 1:
                raise ValueError("ambiguous full-pool template")
            return raw.split(start, 1)[1].split(stop, 1)[0]

        for view in ("risk", "lab"):
            try:
                template = checked(view)
                seed = raw.split(b'<script type="application/json" id="seed">', 1)[1].split(b'</script>', 1)[0]
                reader = extract(b'// FULL-POOL LOADER START', b'// FULL-POOL LOADER END')
                loader = (b'<div id="streamStatus" role="alert" hidden></div>'
                          b'<script type="application/json" id="seed">' + seed + b'</script>')
                if template.count(b"<!--FULL_POOL_LOADER-->") != 1 or template.count(b"</title>") != 1:
                    raise ValueError("missing full-pool loader")
                template = template.replace(b"</title>", b"</title><script>" + reader + b"</script>")
                template = template.replace(b"<!--FULL_POOL_LOADER-->", loader)
                if view == "risk":
                    template = template.replace(b"<!--FULL_POOL_X3-->", full_view().encode("utf-8"))
                    # Research status comes from its own data branch. No network dependencies at build time.
                    assets = Path(__file__).resolve().parents[1] / "risk_cycle"
                    progress = (b'<style>' + (assets / 'progress.css').read_bytes() + b'</style>'
                                b'<script>' + (assets / 'progress.js').read_bytes() + b'</script>')
                    template = template.replace(b"<!--FULL_POOL_TRAINING-->", progress)
                if view == "risk" and b"<!--FULL_POOL_MARKET-->" in template:
                    # Data only, with no requests to other rankings or accounts.
                    # Keep the original R5 board usable if this supplement is unavailable.
                    supplement = b"{}"
                    try:
                        market = read("risk-market.json", 1024 * 1024)
                        expected = read("risk-market.sha256", 66).strip()
                        if hashlib.sha256(market).hexdigest().encode() != expected:
                            raise ValueError("full-pool market checksum mismatch")
                        if json.loads(market).get("schema") != 1:
                            raise ValueError("invalid market supplement")
                        supplement = market.replace(b"<", br"\u003c")
                    except (OSError, ValueError, AttributeError):
                        print("::warning::Full-pool historical risk fields unavailable", file=sys.stderr)
                    template = template.replace(b"<!--FULL_POOL_MARKET-->", supplement)
                if view == "lab":
                    research = extract(b"<!-- FULL-POOL RESEARCH START -->", b"<!-- FULL-POOL RESEARCH END -->")
                    if template.count(b"<!--FULL_POOL_RESEARCH-->") != 1:
                        raise ValueError("missing full-pool renderer")
                    template = template.replace(b"<!--FULL_POOL_RESEARCH-->", research)
                stage(view + ".html", slim(template))
            except (OSError, ValueError, IndexError):
                print(f"::warning::Full-pool {view} unavailable", file=sys.stderr)
        try:
            study = checked("risk-study")
            pdf = read("risk-study.pdf", 8 * 1024 * 1024)
            expected = read("risk-study.pdf.sha256", 66).strip()
            if not pdf.startswith(b"%PDF-") or hashlib.sha256(pdf).hexdigest().encode("ascii") != expected:
                raise ValueError("full-pool study checksum mismatch")
            stage("risk-study.pdf", pdf)
            stage("risk-study.html", study)
        except (OSError, ValueError):
            print("::warning::Full-pool risk study unavailable", file=sys.stderr)
        return
    print("::warning::Full-pool entry unavailable, publishing formal DC20 independently.")


def _refresh_full_pool_backup(root, site):
    """Only the Pages build can update its staged, read-only full-pool backup."""
    import os
    import subprocess

    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_JOB") != "deploy"
            or root != Path(__file__).resolve().parents[1] or site != root / "_site"
            or not (site / "full-pool/mirror.json").is_file()):
        return
    # Never forward job credentials or let a stalled public source block delivery.
    try:
        subprocess.run([sys.executable, "-B", "full-pool/pages_mirror.py", "_site/full-pool"],
                       cwd=root, env={}, check=True, timeout=12)
    except (OSError, subprocess.SubprocessError):
        print("::warning::Keeping the checked full-pool backup", file=sys.stderr)


def materialize_delivery(repo_root, site_root):
    """Compose the verified Ridge archive and the independent live RC25 component."""
    result = _materialize_ridge_delivery(repo_root, site_root)
    from scripts.rc25.pages import stage
    root, site = Path(repo_root).resolve(strict=True), Path(site_root).resolve(strict=True)
    # A detached Ridge-only archive can be verified without a site template.
    # The production checkout must always supply the template and model lock.
    if root != Path(__file__).resolve().parents[1] and not (root / "decision.html").exists():
        return result
    navigation = Path(__file__).with_name("dc20_daily_navigation.js").read_text(encoding="utf-8")
    result["rc25_release"] = stage(root, site, safe_read, _write, projection.encoded,
                                   daily_navigation=navigation)
    # The optional static mount must never gate the formal receipt or its publication.
    try:
        _mount_full_pool(root, site)
        _refresh_full_pool_backup(root, site)
    except Exception:
        print("::warning::Full-pool mount failed, publishing formal DC20 independently.")
    return result


def _materialize_ridge_delivery(repo_root, site_root):
    """Isolate historical display failures without issuing new ranking authority.

    The healthy path keeps the original exact bytes. On failure, only existing
    indexed, frozen days that independently rebind to their original snapshot
    and P0 can be displayed. No day is recalculated, retimed or added to Git.
    A corrupt activation/index quarantines all profit display, never the P0.
    """
    root, site = Path(repo_root).resolve(strict=True), Path(site_root).resolve(strict=True)
    try:
        result = materialize(root, site)
        revision = json.loads(safe_read(site, 'revision.json'))
        if revision.pop('candidate_profit_delivery', None) is not None:
            auxiliary = revision.get('auxiliary_delivery', {})
            if auxiliary.get('profit_paper_account', {}).get('reason') == 'FORMAL_HISTORY_UNAVAILABLE':
                auxiliary.pop('profit_paper_account')
            _write(site, 'revision.json', projection.encoded(revision))
        return {**result, 'summary_ready': True, 'delivery_status': 'READY'}
    except (ValueError, KeyError, TypeError, OSError) as error:
        original_error = type(error).__name__ + ': ' + str(error)

    revision = json.loads(safe_read(site, 'revision.json'))
    signal = revision.get('signal_date')
    projection._date(signal)  # The independently built P0 revision is mandatory.
    # Clear every old candidate/account binding before any fallback. Files from
    # a previous site staging must not remain reachable as a current ledger.
    for key in list(revision):
        if key.startswith(('candidate_profit_', 'profit_paper_account_')):
            del revision[key]
    target_root = site / PREFIX
    if target_root.is_symlink():
        raise ValueError('candidate Pages target is a symlink')
    if target_root.exists():
        for target in target_root.iterdir():
            if target.is_symlink() or not target.is_file():
                raise ValueError('unexpected candidate Pages staging member')
            target.unlink()
    (site / 'outputs/decision/profit_paper_account/account.json').unlink(missing_ok=True)
    delivery = {'schema_version': 'dc20_candidate_delivery_isolation_v1',
                'signal_date': signal, 'status': 'UNAVAILABLE',
                'current_ranking_status': 'UNAVAILABLE', 'summary_status': 'UNAVAILABLE',
                'reason': 'FORMAL_HISTORY_VALIDATION_FAILED', 'excluded_days': [],
                'new_freeze_created': False, 'historical_results_rewritten': False}
    revision['candidate_profit_delivery'] = delivery
    revision.setdefault('auxiliary_delivery', {})['profit_paper_account'] = {
        'status': 'UNAVAILABLE', 'reason': 'FORMAL_HISTORY_UNAVAILABLE'}
    available = []
    config = None
    try:
        config_raw = safe_read(root, CONFIG)
        config = json.loads(config_raw)
        projection.validate_activation(config)
        index_raw = safe_read(root, PREFIX + 'index.json')
        index = projection.validate_public_index(index_raw,
            expected_sha256=hashlib.sha256(index_raw).hexdigest(), activation=config)
        delivery['source_index_sha256'] = hashlib.sha256(index_raw).hexdigest()
        for entry in index['days']:
            try:
                raw = safe_read(root, entry['path'])
                snapshot = safe_read(root, projection.SNAPSHOT_PREFIX + 'day_' + entry['signal_date'] + '.json')
                p0 = safe_read(root, 'outputs/decision/three_rank_top10_' + entry['signal_date'] + '.json')
                day = projection.validate_persisted_day(raw, expected_sha256=entry['sha256'],
                    snapshot_raw=snapshot, current_p0_raw=p0, activation=config)
                if (day['signal_date'] != entry['signal_date'] or
                    day['snapshot_file_sha256'] != entry['snapshot_file_sha256'] or
                    day['p0_file_sha256'] != entry['p0_file_sha256']):
                    raise ValueError('candidate Pages day identity changed')
                _write(site, entry['path'], raw)
                available.append(entry)
            except (ValueError, KeyError, TypeError, OSError):
                delivery['excluded_days'].append({'signal_date': entry['signal_date'],
                                                  'reason': 'FROZEN_DAY_NOT_VERIFIABLE'})
        # This is a disclosed display subset of an existing index, not a new
        # formal publication. Retain original source/version timestamps and SHA
        # entries; never serialize or reconstruct the original daily bytes.
        view = dict(index, days=available, latest_signal_date=available[-1]['signal_date'] if available else None)
        view['status'] = ('DISABLED' if not config['enabled'] else
                          'ACTIVE_FORWARD_VALIDATION' if available else 'ACTIVE_WAITING_FIRST_NATURAL_D')
        view_raw = projection.encoded(view)
        projection.validate_public_index(view_raw, expected_sha256=hashlib.sha256(view_raw).hexdigest(), activation=config)
        _write(site, CONFIG, config_raw)
        _write(site, PREFIX + 'index.json', view_raw)
        revision.update(candidate_profit_activation=projection.activation_identity(config),
            candidate_profit_activation_url=CONFIG,
            candidate_profit_activation_sha256=hashlib.sha256(config_raw).hexdigest(),
            candidate_profit_index_url=PREFIX + 'index.json',
            candidate_profit_index_sha256=hashlib.sha256(view_raw).hexdigest())
        delivery['status'] = 'PARTIAL'
        delivery['current_ranking_status'] = ('READY' if any(e['signal_date'] == signal for e in available)
            else 'UNAVAILABLE' if any(e['signal_date'] == signal for e in index['days']) else 'PENDING')
    except (ValueError, KeyError, TypeError, OSError):
        # Invalid config/index cannot license an invented day or legacy fallback.
        delivery['reason'] = 'ACTIVATION_OR_INDEX_NOT_VERIFIABLE'
    _write(site, 'revision.json', projection.encoded(revision))
    return {'status': delivery['status'], 'days': len(available),
            'enabled': revision.get('candidate_profit_activation', {}).get('enabled'),
            'summary_ready': False, 'delivery_status': delivery['status'],
            'current_ranking_status': delivery['current_ranking_status'],
            'diagnostic': original_error}
