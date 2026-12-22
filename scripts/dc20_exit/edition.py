"""Daily settlement and T-evening freeze for one edition. No publishing here."""
from copy import deepcopy
from pathlib import Path
import re

from . import core, halts, ledger, nightly, store
from .core import CN, at, digest, encode, require


def _slot(client, instant):
    class Calendar:
        def calendar(self, start, end):
            try:
                dates = client.calendar(start, end)
            except (ValueError, OSError):
                # In December the vendor may not publish next year's calendar yet.
                # A complete current-year prefix suffices only if it contains U.
                limit = instant.strftime('%Y1231')
                if end <= limit:
                    raise
                dates = client.calendar(start, limit)
                require(dates and at(dates[-1], 9) > instant, 'NO_NEXT_SESSION')
            require(dates and dates == sorted(set(dates)), 'CALENDAR_ORDER')
            return dates

    return nightly.slot(Calendar(), instant)


def _evidence(folder, plan, src, prepared, revision, issues):
    # A training outage or a corrupt challenger must not block the live model.
    report_path = folder / 'training.json'
    if report_path.is_file():
        try:
            from . import learn
            report = store.read(report_path)
            side = plan['side']
            require(report['side'] == side and report['shadow_only'] is True, 'TRAIN_SIDE')
            require(report['receipt_sha256'] == learn._digest(
                {k: v for k, v in report.items() if k != 'receipt_sha256'}), 'TRAIN_RECEIPT')
            sha = report['model_sha256']
            if sha is not None:
                require(re.fullmatch('[a-f0-9]{64}', sha), 'MODEL_ID')
                model = store.read(folder / 'models' / (sha + '.json'))
                learn.validate(model, side)
                require(model['sha256'] == sha and model['known'] == report['known'] and
                        model['sample_sha256'] == report['sample_sha256'], 'TRAIN_BINDING')
                data = store.evidence(plan, src, prepared, model=model, revision=revision)
                encode(data)
                return data
        except Exception as exc:
            issues.append('shadow ' + type(exc).__name__)
    return store.evidence(plan, src, prepared, revision=revision)


def _plan(book, folder, client, source, slot, clock, revision, issues, archive=None):
    side = book['side']
    d, t, u = slot
    prior = book['days'].get(d)
    if prior and all(r['state'] != 'MISSING' for r in prior['rows'].values()):
        return None
    path = folder / 'features' / (d + '.json')
    src = source(d)
    require((src['d'], src['t'], src['u']) == slot, 'CALENDAR_BINDING')
    require(src == core.roster(d, t, u, src['stocks']), 'ROSTER_FORMAT')
    production = store.production(folder, side)
    if prior:
        require(prior['roster_sha256'] == digest(encode(src)), 'FROZEN_ROSTER_CHANGED')
        require((prior['model'], prior['model_sha256']) == production[:2], 'FROZEN_MODEL_CHANGED')
        original = store.read(path)
        store.check_evidence(book, d, original)
    else:
        require(not path.exists(), 'UNTRACKED_FEATURES')

    pending = {c for c, row in prior['rows'].items() if row['state'] == 'MISSING'} if prior else set()
    archived = (side == 'formal' and archive is not None and bool(pending) and
                all((t, c) in halts.NOTICES and original['rows'][c].get('missing') == 'FEATURE_INPUT_INVALID'
                    for c in pending))
    if archived:
        hashes = halts.archive_proof(d, t, pending, archive)
        revision = dict(revision, halt_archive=hashes)
        # Only the missing subset is passed through freeze; never recompute the
        # ranking, feature vectors, predictions or shadow results of its peers.
        src = core.roster(d, t, u, [r for r in src['stocks'] if r['code'] in pending])
        prepared = ([], [], [], dict.fromkeys(pending, 'SUSPENDED'))
        suspended = pending
    else:
        prepared = client.prepare(d, t, u, src['stocks'])
        suspended = halts.confirmed(side, src, client, prepared[3])
        # An observed conflict must never become an archive-only retry.
        tables = getattr(client, '_tables', {})
        for c in prepared[3]:
            if side == 'formal' and (t, c) in halts.NOTICES and c not in suspended and tables:
                prepared[3][c] = 'HALT_LIVE_UNVERIFIED'
    stamp = clock().astimezone(CN)
    require(at(t, 22) <= stamp < at(u, 9), 'CLOSED_WINDOW')
    day = core.freeze(side, src, prepared, stamp, production=production, suspended=suspended)
    data = (store.evidence(day, src, prepared, revision=revision) if archived else
            _evidence(folder, day, src, prepared, revision, issues))
    if prior:
        # Never reprice earlier rows or replace their feature or shadow evidence.
        repaired = deepcopy(prior)
        for c, r in day['rows'].items():
            if prior['rows'][c]['state'] == 'MISSING' and r['state'] != 'MISSING':
                receipt = dict(recovered_at=day['frozen_at'],
                               inputs_sha256=digest(encode(hashes)) if archived else day['inputs_sha256'])
                if archived:
                    receipt['halt_archive'] = True
                repaired['rows'][c] = dict(r, **receipt)
                original['rows'][c] = dict(data['rows'][c], **receipt, revision=revision)
        repaired['plan_sha256'] = core.lock_hash(repaired)
        day, data = repaired, original

    missing = sum(r['state'] == 'MISSING' for r in day['rows'].values())
    if missing:
        issues.append(f'missing {d} {missing}')
    if day == prior:
        return None
    current = deepcopy(book)
    current['days'][d] = day
    current['features'][d] = digest(encode(data))
    if not prior:
        current['names'][d] = {r['code']: r['name'] for r in src['stocks']}
    store.check_evidence(current, d, data)
    current['ledger'][d] = ledger.update(day, book['ledger'].get(d), client, stamp)
    store.transition(book, store.seal(current), clock())
    return current, path, data


def run(side, folder, client, source, clock=nightly.now, revision=None, archive=None):
    """Return safe issue strings and the exact local files for one atomic commit."""
    folder = Path(folder)
    old = store.read_book(folder, side)
    book = deepcopy(old)
    issues, changed = [], []
    stamp = clock()
    require(stamp.utcoffset() is not None, 'TIMEZONE_REQUIRED')
    stamp = stamp.astimezone(CN)
    for d, day in book['days'].items():
        if stamp < at(day['u'], 15) or all(
                r['state'] in ledger.FINAL for r in book['ledger'][d].values()):
            continue
        rows = ledger.update(day, old['ledger'][d], client, stamp)
        book['ledger'][d] = rows
        reviews = sum(r['state'] == 'REVIEW' for r in rows.values())
        if reviews:
            issues.append(f'review {d} {reviews}')
    store.seal(book)
    pending = None
    try:
        slot = _slot(client, clock().astimezone(CN))
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        slot = None
        issues.append('calendar ' + type(exc).__name__)
    if slot:
        try:
            pending = _plan(book, folder, client, source, slot, clock, revision, issues, archive)
            if pending:
                book = pending[0]
        except (ValueError, OSError, KeyError, TypeError, IndexError, ArithmeticError, RuntimeError) as exc:
            issues.append('freeze ' + slot[0] + ' ' + type(exc).__name__)

    if book != old:
        store.transition(old, book, clock())
        if pending:
            _, path, data = pending
            store.write(path, data)
            store.check_evidence(book, slot[0], store.read(path))
            changed.append(path)
        path = folder / 'book.json'
        store.write(path, book)
        require(store.read_book(folder, side) == book, 'BOOK_READBACK')
        changed.append(path)
    return issues, changed
