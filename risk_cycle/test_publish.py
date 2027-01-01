"""Offline bundle and branch checks. No GitHub connection or token needed."""
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from risk_cycle import publish as P


def encode(**fields):
    return json.dumps(dict({'schema': 1, 'system': 'DC20-FULL'}, **fields)).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class TestPublish(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = '20261231'
        self.freeze = 'frozen/' + self.day + '.json'
        model = encode(weights=[1])
        self.model = 'models/' + digest(model) + '.json'
        self.files = {self.freeze: encode(d=self.day), self.model: model,
                      'latest.json': encode(asof=self.day), 'state.json': encode(asof=self.day)}
        self.write()

    def write(self, **override):
        packet = dict(self.files, **override)
        for name, data in packet.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        audit = encode(asof=self.day, files={name: digest(data) for name, data in packet.items()})
        (self.root / 'audit.json').write_bytes(audit)

    def test_bundle(self):
        self.assertEqual(set(P.validate(self.root)), set(self.files) | {'audit.json'})
        for key, bad in [('latest.json', encode(asof=self.day, system='DC20')),
                         ('state.json', encode(asof='20261230')),
                         ('state.json', encode(asof=self.day, schema=True)),
                         (self.model, encode(weights=[2])), (self.freeze, encode(d='20261230')),
                         (self.freeze, b'[]'), (self.freeze, b'{"d":1,"d":2}')]:
            with self.subTest(key=key, data=bad):
                self.write(**{key: bad})
                with self.assertRaises(ValueError):
                    P.validate(self.root)
        self.write()
        (self.root / self.freeze).write_bytes(encode(d=self.day, changed=True))
        with self.assertRaises(ValueError):
            P.validate(self.root)

    def test_unlisted_or_unsafe_file(self):
        extra = self.root / 'frozen/20261230.json'
        extra.write_bytes(encode(d='20261230'))
        with self.assertRaises(ValueError):
            P.validate(self.root)
        extra.unlink()
        extra.symlink_to(self.root / 'state.json')
        with self.assertRaises(ValueError):
            P.validate(self.root)
        extra.unlink()
        self.write(**{'main.json': encode()})
        with self.assertRaises(ValueError):
            P.validate(self.root)

    def test_immutable_archives(self):
        old = P.validate(self.root)
        for name in (self.freeze, self.model):
            with self.assertRaises(ValueError):
                P.delta(old, dict(old, **{name: 'a' * 40}))
            with self.assertRaises(ValueError):
                P.delta(old, {k: v for k, v in old.items() if k != name})

    def test_create_replay_incremental_and_readback(self):
        trees, commits, refs, changes = {}, {}, [], []

        def api(route, data=None, method=None, absent=False):
            if route == 'git/ref/heads/risk-full-data':
                self.assertTrue(absent)
                return dict(ref=P.REF, object=dict(type='commit', sha=refs[-1])) if refs else None
            if route == 'git/blobs':
                return dict(sha=P.blob(base64.b64decode(data['content'])))
            if route == 'git/trees':
                changes.append({x['path'] for x in data['tree']})
                tree = dict(trees.get(data.get('base_tree'), {}))
                tree.update({x['path']: x['sha'] for x in data['tree']})
                key = P.blob(json.dumps(tree).encode())
                trees[key] = tree
                return dict(sha=key)
            if route == 'git/commits':
                self.assertEqual(data['parents'], refs[-1:])
                key = P.blob(json.dumps(data).encode())
                commits[key] = data['tree']
                return dict(sha=key)
            if route.startswith('git/commits/'):
                return dict(tree=dict(sha=commits[route.split('/')[-1]]))
            if route.startswith('git/trees/'):
                key = route.split('/')[-1].split('?')[0]
                return dict(sha=key, truncated=False, tree=[
                    dict(path=k, sha=v, mode='100644', type='blob') for k, v in trees[key].items()])
            if refs:
                self.assertEqual((route, method), ('git/refs/heads/risk-full-data', 'PATCH'))
                self.assertIs(data['force'], False)
            else:
                self.assertEqual((route, data['ref']), ('git/refs', 'refs/heads/risk-full-data'))
            refs.append(data['sha'])

        with patch.object(P, 'ROOT', self.root), patch.object(P, 'api', api), patch.dict(os.environ, RISK_PARENT=''):
            P.publish()
            with self.assertRaises(ValueError):
                P.publish()
            os.environ['RISK_PARENT'] = refs[-1]
            P.publish()
            self.assertEqual(len(refs), 1)
            self.write(**{'state.json': encode(asof=self.day, updated=True)})
            P.publish()
            self.assertEqual(len(refs), 2)
            self.assertEqual(changes[-1], {'state.json', 'audit.json'})
            self.assertEqual(P.remote(refs[-1])[1], P.validate(self.root))
