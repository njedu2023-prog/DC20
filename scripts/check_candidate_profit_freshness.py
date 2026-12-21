"""Read-only scheduling check. Exit 3 means a newer native journal exists.

No quotes, flags, predictions or files are written here. Only the registered
publisher can validate all evidence and replace its public summary.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys


SUMMARY = 'outputs/decision/candidate_profit_v1/summary.json'
JOURNAL = 'work/profit_1000_upgrade/candidate_natural_journal'
GROUPS = ('candidate_top1', 'candidate_top2')


def canonical(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def date(value):
    if not isinstance(value, str) or not re.fullmatch(r'20[0-9]{6}', value):
        raise ValueError('INVALID_LEDGER_DATE')
    datetime.strptime(value, '%Y%m%d')
    return value


def journal_version(path, binding):
    doc = json.loads(path.read_bytes())
    asof = date(path.parent.name)
    expected = {key: binding[key] for key in (
        'evidence_commit', 'evidence_manifest_sha256', 'observer_run_id', 'snapshot_file_sha256')}
    if (doc['schema_version'] != 'dc20_candidate_natural_day_journal_v1'
            or doc['test_only'] is not False or doc['signal_date'] != binding['signal_date']
            or doc['as_of_date'] != asof or asof < binding['signal_date']
            or doc['publication_binding'] != expected
            or doc['snapshot_file_sha256'] != binding['snapshot_file_sha256']):
        raise ValueError('JOURNAL_PUBLICATION_MISMATCH')
    digest = doc['endpoints']['final_outcomes']['sha256']
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('INVALID_OUTCOME_DIGEST')
    return asof, digest


def inspect(root):
    data = json.loads((root / SUMMARY).read_bytes())
    seal = data.pop('summary_sha256')
    bindings = data['input_bindings']
    days = [date(b['signal_date']) for b in bindings]
    if (data['schema_version'] != 'dc20_candidate_formal_shadow_summary_v1'
            or data['test_only'] is not False or seal != canonical(data)
            or data['verified_native_inputs_sha256'] != canonical(bindings)
            or days != sorted(set(days)) or days != data['published_signal_dates']):
        raise ValueError('INVALID_PUBLISHED_SUMMARY')
    groups = []
    for name in GROUPS:
        sequence = data['groups'][name]['daily_sequence']
        by_day = {row['signal_date']: row for row in sequence}
        if len(by_day) != len(sequence):
            raise ValueError('DUPLICATE_PUBLIC_SEAT')
        groups.append(by_day)
    stale = []
    for item in bindings:
        day = item['signal_date']
        pending = []
        for slot, by_day in enumerate(groups, 1):
            row = by_day[day]
            if row['slot'] != slot or row['snapshot_file_sha256'] != item['snapshot_file_sha256']:
                raise ValueError('SLOT_SNAPSHOT_MISMATCH')
            status = row['status']
            if status.startswith('PENDING_') or status == 'MISSING_OUTCOME_LEDGER':
                if row['ledger_as_of_date'] != item['ledger_as_of_date']:
                    raise ValueError('SLOT_LEDGER_DATE_MISMATCH')
                pending.append(slot)
        # The publisher intentionally keeps completed two-seat books cached.
        if not pending:
            continue
        previous = item['ledger_as_of_date']
        folder = root / JOURNAL / day
        if previous is not None:
            bound = folder / date(previous) / 'manifest.json'
            if journal_version(bound, item) != (previous, item['ledger_file_sha256']):
                raise ValueError('BOUND_JOURNAL_CHANGED')
        elif item['ledger_file_sha256'] is not None:
            raise ValueError('MISSING_LEDGER_DATE')
        latest = max(folder.glob('*/manifest.json'), default=None)
        if latest is None or latest.parent.name == previous:
            continue
        asof, _ = journal_version(latest, item)
        stale.append({'signal_date': day, 'slots': pending,
                      'summary_ledger_date': previous, 'journal_date': asof})
    return {'status': 'JOURNAL_AHEAD' if stale else 'NO_NEWER_JOURNAL',
            'as_of_date': date(data['as_of_date']), 'stale': stale}


def main(root):
    try:
        result = inspect(root)
    except (KeyError, ValueError, TypeError, OSError, AttributeError) as exc:
        print(json.dumps({'status': 'CHECK_FAILED', 'error': type(exc).__name__}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 3 if result['stale'] else 0


if __name__ == '__main__':
    sys.exit(main(Path.cwd()))
