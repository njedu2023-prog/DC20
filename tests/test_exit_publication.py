"""The unattended publisher can change only one edition, never a signed ranking."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.dc20_exit import core, edition, runner, store
from test_exit_edition import Client, seed, source, D, T, U, NEXT, A


class GateTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/'formal'
        self.client=Client()
        seed(self.folder,self.client,'formal')
        self.old=store.read_book(self.folder,'formal')
        self.now=core.at(U,23)
        issues,self.paths=edition.run('formal',self.folder,self.client,source,clock=lambda:self.now)
        self.assertEqual(issues,[])

    def check(self,paths=None):
        runner.check_changes('formal','daily',self.folder,self.old,paths or self.paths,self.now)

    def test_writes_are_atomic_and_scoped(self):
        self.check()
        for paths in (self.paths[:1],self.paths[1:],self.paths+[self.folder/'production.json'],
                      self.paths+[self.paths[0]]):
            with self.assertRaises(ValueError):
                self.check(paths)
        sibling=self.folder.parent/'full'/'book.json'
        store.write(sibling,{})
        with self.assertRaises(ValueError):
            self.check(self.paths+[sibling])
        self.now=core.at(NEXT,9)
        with self.assertRaisesRegex(ValueError,'LATE_PLAN'):
            self.check()

    def test_no_history_rewrites(self):
        path=self.folder/'book.json'
        new=store.read(path)
        new['names'][D][A]='改'
        store.write(path,store.seal(new))
        with self.assertRaisesRegex(ValueError,'FROZEN_DAY'):
            self.check()

    def test_repair_requires_matching_features(self):
        path=self.folder/'features'/(T+'.json')
        state=store.read(path)
        state['rows'][A]['x'][1]=.5
        store.write(path,state)
        with self.assertRaisesRegex(ValueError,'FEATURE_RECEIPT'):
            self.check()

    def test_fork_and_push_events_cannot_publish(self):
        with patch.dict(os.environ,dict(GITHUB_REPOSITORY=runner.REPO,
                GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='push')):
            with self.assertRaisesRegex(ValueError,'ENTRY'):
                runner.publish('formal','daily', self.paths)
        with patch.dict(os.environ,dict(GITHUB_REPOSITORY='other/fork',
                GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='schedule')):
            with self.assertRaisesRegex(ValueError,'ENTRY'):
                runner.publish('formal','daily', self.paths)

    def test_no_overwrite_on_concurrent_change(self):
        patchset={'status':'ahead','files':[{'filename':'exit-plans/full/book.json'}]}
        with patch.object(runner,'api',return_value=patchset):
            runner.reconcile('b','a','formal')
            with self.assertRaisesRegex(ValueError,'INPUT_CHANGED_RETRY'):
                runner.reconcile('b','a','full')
            patchset['files'][0]['previous_filename']='scripts/dc20_exit/core.py'
            with self.assertRaisesRegex(ValueError,'INPUT_CHANGED_RETRY'):
                runner.reconcile('b','a','formal')

    def test_publisher_binds_to_parent_no_force(self):
        calls=[]
        head='1'*40
        def api(key,body=None,method=None):
            if key=='/git/ref/heads/main':
                return dict(object=dict(sha=head))
            if key=='/git/commits/'+head:
                return dict(tree=dict(sha='old'))
            if key=='/git/refs/heads/main':
                self.assertEqual(body,dict(sha='result',force=False))
                self.assertEqual(method,'PATCH')
                return dict(object=dict(sha='result'))
            calls.append((key,deepcopy(body)))
            return dict(sha='result')
        with patch.dict(os.environ,dict(GITHUB_REPOSITORY=runner.REPO,GITHUB_REF='refs/heads/main',
                     GITHUB_SHA=head,GITHUB_EVENT_NAME='schedule')), \
             patch.object(runner,'api',side_effect=api), patch.object(runner,'remote_read',return_value=self.old), \
             patch.object(store,'folder_for',return_value=self.folder),patch.object(runner.nightly,'now',return_value=self.now):
            self.assertEqual(runner.publish('formal','daily',self.paths),'result')
        self.assertEqual([item['path'] for item in calls[-2][1]['tree']],list(map(str,self.paths)))
        self.assertEqual(calls[-1][1]['parents'],[head])
