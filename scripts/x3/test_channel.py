"""Exercise both publications using only checked-in evidence and an in-memory Git service."""
import argparse
import base64
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import channel as C
import daily as D
import ledger as L


class TestChannel(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.store = self.path / 'store'
        self.calendar = L.HERE / 'forward_x3/seed/calendar.csv'
        shutil.copytree(L.HERE / 'bootstrap/freeze', self.store / 'freeze')
        self.args = argparse.Namespace(root=self.path, pool=self.path, store=self.store)
        self.days = L.calendar(self.calendar)
        L.indexes(self.args, self.days, L.instant('2026-12-22T04:00:00+08:00'))

    def test_only_indexes_may_change(self):
        state = C.validate(self.store)
        self.assertEqual(C.delta(state, state), [])
        self.assertEqual(C.delta(state, dict(state, **{'training.json':'x'})), ['training.json'])
        for key in C.BASE:
            with self.assertRaises(ValueError):
                C.delta(state, dict(state, **{key:'y'}))
        with self.assertRaises(ValueError):
            C.delta(state, {})
        (self.store/'extra.csv').write_text('extra')
        with self.assertRaises(ValueError):
            C.validate(self.store)

    def test_public_rows_match_frozen_evidence(self):
        key = self.store / 'freeze/formal/20261221.json'
        obj = json.loads(key.read_bytes())
        obj['data']['flag'] = True
        key.write_text(json.dumps(obj))
        with self.assertRaises(ValueError):
            C.validate(self.store)

    def test_git_create_replay_and_nonforced_patch(self):
        staged, versions, refs = {}, {}, []
        def api(route, data=None, method=None, absent=False):
            if route == 'git/ref/heads/x3-data':
                return {'ref':C.REF,'object':{'sha':refs[-1]}} if refs else None
            if route == 'git/blobs':
                return {'sha':C.blob(base64.b64decode(data['content']))}
            if route == 'git/trees':
                tree = dict(staged.get(data.get('base_tree'), {}))
                tree.update({x['path']:x['sha'] for x in data['tree']})
                sha = C.blob(L.encode(tree))
                staged[sha] = tree
                return {'sha':sha}
            if route == 'git/commits':
                self.assertEqual(data['parents'], refs[-1:])
                sha = C.blob(L.encode(data))
                versions[sha] = data['tree']
                return {'sha':sha}
            if route.startswith('git/commits/'):
                return {'tree':{'sha':versions[route.split('/')[-1]]}}
            if route.startswith('git/trees/'):
                tree = staged[route.split('/')[-1].split('?')[0]]
                return {'truncated':False,'tree':[dict(path=k, sha=v, mode='100644',type='blob') for k,v in tree.items()]}
            self.assertEqual(route, 'git/' + C.REF if refs else 'git/refs')
            if refs:
                self.assertEqual(method, 'PATCH')
                self.assertIs(data['force'], False)
            else:
                self.assertEqual(data['ref'], C.REF)
            refs.append(data['sha'])
        with patch.object(C, 'ROOT', self.path), patch.object(C, 'api', api), patch.dict(os.environ, GITHUB_RUN_ID='42'):
            parent = self.path / 'parent'
            parent.write_text('\n')
            C.publish()
            with self.assertRaises(ValueError):
                C.publish()
            parent.write_text(refs[-1])
            C.publish()
            self.assertEqual(len(refs), 1)
            (self.store / 'cache').mkdir()
            (self.store / 'cache/20261222.json.gz').write_bytes(b'opaque test payload')
            C.publish()
            self.assertEqual(len(refs), 2)
            self.assertEqual(C.remote(refs[-1])[1], C.validate(self.store))

    def test_session_guard(self):
        with patch.object(D, 'CAL', self.calendar):
            for d,h,value in [(26,21,False),(21,14,False),(21,20,True)]:
                self.assertEqual(D.session(datetime(2026,12,d,h,tzinfo=L.BJ))[2],value)
            with self.assertRaises(ValueError):
                D.session(datetime(2029,1,1,20,tzinfo=L.BJ))


if __name__ == '__main__':
    unittest.main()
