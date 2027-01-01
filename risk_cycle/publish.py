"""Check the full-pool JSON bundle and append only to the risk-full-data branch."""
import base64
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib import error, request


REPO = 'njedu2023-prog/DC20'
REF = 'refs/heads/risk-full-data'
ROOT = Path('delivery')
INDEX = {'audit.json', 'latest.json', 'state.json'}
ARCHIVE = re.compile(r'(?:frozen/[0-9]{8}|models/[0-9a-f]{64})\.json')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def blob(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), 'Duplicate JSON key')
    return obj


def invalid(value):
    raise ValueError('Invalid JSON number ' + value)


def day(value):
    require(isinstance(value, str) and re.fullmatch('[0-9]{8}', value), 'Invalid date')
    datetime.datetime.strptime(value, '%Y%m%d')
    return value


def validate(root):
    require(root.is_dir() and not root.is_symlink(), 'Expected a delivery directory')
    files, hashes, dates = {}, {}, set()
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        require(not path.is_symlink(), 'Unexpected link')
        if path.is_dir():
            require(name in ('frozen', 'models'), 'Unexpected directory')
            continue
        require(name in INDEX or ARCHIVE.fullmatch(name), 'Unexpected data path')
        require(path.is_file() and 0 < path.stat().st_size < 50_000_000, 'Invalid data file')
        data = path.read_bytes()
        item = json.loads(data.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)
        require(isinstance(item, dict) and item.get('system') == 'DC20-FULL'
                and type(item.get('schema')) is int and item['schema'] == 1, 'Wrong data origin or schema')
        files[name] = blob(data)
        if name in INDEX:
            dates.add(day(item.get('asof')))
        if name == 'audit.json':
            manifest = item.get('files')
            continue
        hashes[name] = hashlib.sha256(data).hexdigest()
        if name.startswith('frozen/'):
            require(day(item.get('d')) == path.stem, 'Frozen date mismatch')
        if name.startswith('models/'):
            require(path.stem == hashes[name], 'Model fingerprint mismatch')
    require(INDEX <= files.keys() and len(dates) == 1, 'Missing or inconsistent index')
    require(manifest == hashes, 'Incomplete or mismatched audit')
    return files


def oid(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value), 'Invalid Git object')
    return value


def api(route, data=None, method=None, absent=False):
    if data is not None:
        require(route in ('git/blobs', 'git/trees', 'git/commits', 'git/refs', 'git/' + REF)
                and data.get('ref', REF) == REF and not data.get('force'), 'Unsafe write')
    req = request.Request('https://api.github.com/repos/' + REPO + '/' + route, method=method,
                          data=None if data is None else json.dumps(data).encode(),
                          headers={'Content-Type': 'application/json', 'User-Agent': 'DC20-FULL-risk'})
    req.add_unredirected_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    for attempt in range(3):
        try:
            with request.urlopen(req, timeout=45) as response:
                return json.load(response)
        except error.HTTPError as exc:
            if absent and exc.code == 404:
                return None
            if data is not None or exc.code < 500 or attempt == 2:
                raise
        except (TimeoutError, error.URLError):
            if data is not None or attempt == 2:
                raise
        time.sleep(2 ** attempt)


def head():
    info = api('git/ref/heads/risk-full-data', absent=True)
    if info is None:
        return ''
    require(info['ref'] == REF and info['object']['type'] == 'commit', 'Unexpected branch')
    return oid(info['object']['sha'])


def remote(parent):
    if not parent:
        return None, {}
    tree = oid(api('git/commits/' + oid(parent))['tree']['sha'])
    packet = api('git/trees/' + tree + '?recursive=1')
    require(not packet['truncated'] and packet['sha'] == tree, 'Incomplete data tree')
    files = {}
    for item in packet['tree']:
        name = item['path']
        if item['type'] == 'tree':
            require(name in ('frozen', 'models'), 'Unexpected remote directory')
            continue
        require(item['type'] == 'blob' and item['mode'] == '100644', 'Unexpected remote mode')
        files[name] = oid(item['sha'])
    require(INDEX <= files.keys(), 'Incomplete remote history')
    return tree, files


def delta(old, new):
    require(old.keys() <= new.keys(), 'Risk history deletion refused')
    changed = sorted(name for name in new if new[name] != old.get(name))
    require(all(name in INDEX or name not in old for name in changed), 'Risk history rewrite refused')
    return changed


def publish():
    files = validate(ROOT)
    parent = os.environ['RISK_PARENT']
    require(head() == parent, 'Risk branch has advanced')
    base, old = remote(parent)
    entries = []
    for name in delta(old, files):
        data = (ROOT / name).read_bytes()
        require(blob(data) == files[name], 'Delivery changed since validation')
        obj = api('git/blobs', dict(content=base64.b64encode(data).decode(), encoding='base64'))
        require(obj['sha'] == files[name], 'Blob mismatch')
        entries.append(dict(path=name, mode='100644', type='blob', sha=obj['sha']))
    if not entries:
        print('Unchanged risk-full-data', parent)
        return
    payload = dict(tree=entries)
    if base:
        payload['base_tree'] = base
    tree = oid(api('git/trees', payload)['sha'])
    commit = oid(api('git/commits', dict(message='DC20-FULL · 风险研究数据',
                                         tree=tree, parents=[parent] if parent else []))['sha'])
    require(remote(commit) == (tree, files) and head() == parent, 'Unexpected tree or stale parent')
    if parent:
        api('git/' + REF, dict(sha=commit, force=False), method='PATCH')
    else:
        api('git/refs', dict(ref=REF, sha=commit))
    require(head() == commit and remote(commit) == (tree, files), 'Risk branch readback failed')
    print('Verified risk-full-data', commit)


if __name__ == '__main__':
    if sys.argv[1:] == ['check']:
        print('Verified DC20-FULL risk files', len(validate(ROOT)))
    elif sys.argv[1:] == ['publish']:
        publish()
    else:
        raise SystemExit('usage: python risk_cycle/publish.py [check|publish]')
