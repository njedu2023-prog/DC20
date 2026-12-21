"""Write only X3 data. The write job runs this file, never the model or other artifacts."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from urllib import request, error

REPO = 'njedu2023-prog/DC20'
REF = 'refs/heads/x3-data'
ROOT = Path('delivery')
INDEX = {'latest.json', 'training.json', 'audit.json'}
FILE = re.compile(r'(?:(?:freeze|results|no_seat)/(?:formal|full)/[0-9]{8}\.json|cache/[0-9]{8}\.json\.gz)')
BASE = {'freeze/' + side + '/20261221.json' for side in ('formal', 'full')}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def oid(s):
    require(re.fullmatch('[0-9a-f]{40}', s), 'Invalid Git object')
    return s


def blob(b):
    return hashlib.sha1(b'blob ' + str(len(b)).encode() + b'\0' + b).hexdigest()


def api(route, data=None, method=None, absent=False):
    if data is not None:
        require(route in ('git/blobs', 'git/trees', 'git/commits', 'git/refs', 'git/' + REF), 'Unsafe endpoint')
        require(data.get('ref', REF) == REF and not data.get('force'), 'Unsafe ref')
    req = request.Request('https://api.github.com/repos/' + REPO + '/' + route,
                          data=None if data is None else json.dumps(data).encode(), method=method,
                          headers={'Content-Type': 'application/json', 'User-Agent': 'DC20-X3'})
    req.add_unredirected_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    for i in range(4):
        try:
            with request.urlopen(req, timeout=45) as response:
                return json.load(response)
        except error.HTTPError as e:
            if absent and e.code == 404:
                return None
            if e.code < 500 or i == 3:
                raise
        except (TimeoutError, error.URLError):
            if i == 3:
                raise
        time.sleep((i+1)*3)


def head():
    obj = api('git/ref/heads/x3-data', absent=True)
    if obj is None:
        return ''
    require(obj['ref'] == REF, 'Unexpected reference')
    return oid(obj['object']['sha'])


def remote(parent):
    if not parent:
        return None, {}
    tree = oid(api('git/commits/' + oid(parent))['tree']['sha'])
    packet = api('git/trees/' + tree + '?recursive=1')
    require(not packet['truncated'], 'Incomplete X3 tree')
    files = {}
    for item in packet['tree']:
        if item['type'] == 'tree':
            continue
        require(item['type'] == 'blob' and item['mode'] == '100644', 'Unexpected mode')
        files[item['path']] = oid(item['sha'])
    require(BASE | INDEX <= files.keys(), 'Incomplete X3 history')
    return tree, files


def validate(root):
    files = {}
    for p in sorted(root.rglob('*')):
        path = p.relative_to(root).as_posix()
        if path.split('/')[0] == '.git':
            continue
        require(not p.is_symlink(), 'Unexpected link')
        if p.is_dir():
            continue
        require(path in INDEX or FILE.fullmatch(path), 'Unexpected data file ' + path)
        require(0 < p.stat().st_size < 50_000_000, 'Unexpected file size')
        files[path] = blob(p.read_bytes())
    require(BASE | INDEX <= files.keys(), 'Bootstrap or index missing')
    audit = json.loads((root / 'audit.json').read_bytes())
    for name in ('training.json', 'latest.json'):
        raw = (root / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == audit['files'][name], 'Mismatched data index')
    latest = json.loads((root / 'latest.json').read_bytes())
    require(audit['actual_execution_claimed'] is False and latest['model'] == 'X3'
            and latest['version'] == 1 and len(latest['rows']) == audit['rows'], 'Model or row mismatch')
    sealed = {}
    for key in files:
        if key.startswith(('freeze/', 'results/', 'no_seat/')):
            wrap = json.loads((root / key).read_bytes())
            record = wrap['data']
            raw = json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False, ensure_ascii=False).encode()
            require(hashlib.sha256(raw).hexdigest() == wrap['sha256'], 'Invalid record checksum')
            kind, side, d = key.split('/')
            require(side == record['side'] and d == record['d'] + '.json' and record['model'] == 'X3',
                    'Record identity mismatch')
            if kind == 'no_seat':
                require(record['seat'] is None and not record['flag'] and
                        'freeze/' + side + '/' + d not in files, 'Conflicting empty seat')
            sealed[key] = wrap
    for key, wrap in sealed.items():
        if key.startswith('results/'):
            source = sealed[key.replace('results/', 'freeze/')]
            require(wrap['data']['frozen_sha256'] == source['sha256']
                    and wrap['data']['code'] == source['data']['code'], 'Result binding mismatch')
    seen = set()
    for row in latest['rows']:
        key = 'freeze/{side}/{d}.json'.format(**row)
        require(key in files and key not in seen and row['seat'] == 1, 'Duplicate or foreign seat')
        record = sealed[key]['data']
        seat, = [x for x in record['candidates'] if x['rank'] == 1]
        require(all(seat[k] == row[k] for k in ('code', 'stage', 'flag', 'eligible')), 'Wrong ranked seat')
        capable = seat['verified'] is True and all(type(seat[k]) in (int, float) and 0 <= seat[k] <= 1
                                                  for k in ('stock', 'cycle', 'link', 'night'))
        flag = capable and all(seat[k] >= 2/3 for k in ('stock', 'cycle', 'link', 'night'))
        require(row['eligible'] is capable and row['flag'] is flag, 'Warning inconsistent with X3')
        require(all(record[k] == v for k, v in row.items()), 'Public row differs from the original')
        require(type(row['flag']) is bool and (not row['flag'] or row['eligible'] is True), 'Unsafe warning')
        seen.add(key)
    require(seen == {k for k in files if k.startswith('freeze/')}, 'Lost historical row')
    return files


def delta(old, new):
    require(old.keys() <= new.keys(), 'X3 deletion refused')
    changes = sorted(k for k in new if old.get(k) != new[k])
    require(all(k in INDEX or k not in old for k in changes), 'Immutable X3 record changed')
    return changes


def stage():
    root = Path('.x3/store')
    parent = os.environ['X3_PARENT']
    require(parent == head(), 'Snapshot advanced, retry')
    _, old = remote(parent)
    files = validate(root)
    changes = delta(old, files)
    print('X3 verified', len(files), 'files, changed', changes)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
        print('changed=' + str(bool(changes)).lower(), file=f)
    if not changes:
        return
    for name in files:
        dst = ROOT / 'store' / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, dst)
    (ROOT / 'parent').write_text(parent + '\n')


def publish():
    parent = (ROOT / 'parent').read_text().strip()
    require(head() == parent, 'Stale snapshot')
    base, old = remote(parent)
    files = validate(ROOT / 'store')
    entries = []
    for path in delta(old, files):
        b = (ROOT / 'store' / path).read_bytes()
        obj = api('git/blobs', {'content': base64.b64encode(b).decode(), 'encoding': 'base64'})
        require(obj['sha'] == files[path], 'Blob mismatch ' + path)
        entries.append(dict(path=path, mode='100644', type='blob', sha=obj['sha']))
    if not entries:
        return
    payload = dict(tree=entries)
    if base:
        payload['base_tree'] = base
    tree = oid(api('git/trees', payload)['sha'])
    commit = oid(api('git/commits', dict(message='X3 · 双版盈1观察与模拟结算 ' + os.environ['GITHUB_RUN_ID'],
                                          tree=tree, parents=[parent] if parent else []))['sha'])
    require(remote(commit) == (tree, files) and head() == parent, 'Tree or parent changed')
    if parent:
        api('git/' + REF, dict(sha=commit, force=False), method='PATCH')
    else:
        api('git/refs', dict(ref=REF, sha=commit))
    require(head() == commit and remote(commit)[1] == files, 'X3 readback failed')
    print('X3 data verified at', commit)


if __name__ == '__main__':
    require(os.environ['GITHUB_REPOSITORY'] == REPO and os.environ['GITHUB_REF'] == 'refs/heads/main', 'Wrong origin')
    if sys.argv[1] == 'lookup':
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print('parent=' + head(), file=out)
    elif sys.argv[1] == 'stage':
        stage()
    elif sys.argv[1] == 'publish':
        publish()
    else:
        raise ValueError('Unsupported command')
