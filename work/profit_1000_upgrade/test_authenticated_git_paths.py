import hashlib
import unittest
from work.profit_1000_upgrade.authenticated_git_paths import VerifiedPaths


def tree(entries):
    items = [dict(path=n, mode='040000' if t == 'tree' else '100644', type=t, sha=s) for n,t,s in entries]
    body = b''.join(x['mode'].lstrip('0').encode()+b' '+x['path'].encode()+b'\0'+bytes.fromhex(x['sha']) for x in sorted(items,key=lambda x:(x['path']+('/' if x['type']=='tree' else '')).encode()))
    s=hashlib.sha1(b'tree '+str(len(body)).encode()+b'\0'+body).hexdigest()
    return s,dict(sha=s,truncated=False,tree=items)


class Tests(unittest.TestCase):
    def fixture(self):
        leaf,ld=tree([('needed.json','blob','1'*40)])
        root,rd=tree([('required','tree',leaf),('unrelated','tree','2'*40)])
        calls=[]
        def read(s):
            calls.append(s)
            return {root:rd,leaf:ld}[s]
        return VerifiedPaths(root,read),calls,root,rd,leaf,ld

    def test_selected_paths_and_absence_cache(self):
        p,c,r,_,l,_=self.fixture()
        self.assertEqual(p['required/needed.json']['sha'],'1'*40)
        self.assertNotIn('required/missing.json',p)
        self.assertNotIn('missing/path',p)
        self.assertEqual(c,[r,l]) # unrelated subtree, regardless of size, is never read

    def test_tampering(self):
        p,_,_,_,_,ld=self.fixture();ld['tree'][0]['sha']='3'*40
        with self.assertRaisesRegex(ValueError,'SHA_MISMATCH'):p['required/needed.json']

    def test_truncation_is_not_absence(self):
        p,_,_,rd,_,_=self.fixture();rd['truncated']=True
        with self.assertRaisesRegex(ValueError,'COMPLETE_DIRECT'):p.get('missing')

    def test_duplicate(self):
        p,_,_,rd,_,_=self.fixture();rd['tree'].append(rd['tree'][0])
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):p.get('required')

    def test_invalid_paths(self):
        for value in ['../x','/x','a//b','a/./b','a\\b']:
            p,*_=self.fixture()
            with self.assertRaises(ValueError):p.get(value)

    def test_no_iteration(self):
        p,*_=self.fixture()
        with self.assertRaises(ValueError):list(p)

    def test_budget(self):
        p,*_=self.fixture();p.max_trees=1
        with self.assertRaisesRegex(ValueError,'BUDGET'):p.get('required/needed.json')

    def test_blob_parent(self):
        p,*_=self.fixture()
        with self.assertRaisesRegex(ValueError,'NOT_DIRECTORY'):p.get('required/needed.json/child')

if __name__=='__main__':unittest.main()

class AdditionTests(unittest.TestCase):
    def test_exact_additions_and_unrelated_mutation(self):
        from work.profit_1000_upgrade.authenticated_git_paths import verify_only_additions
        old,od=tree([('untouched','blob','1'*40)])
        new,nd=tree([('untouched','blob','1'*40),('new','blob','2'*40)])
        docs={old:od,new:nd}
        verify_only_additions(VerifiedPaths(old,docs.__getitem__),VerifiedPaths(new,docs.__getitem__),{'new':'2'*40})
        changed,cd=tree([('untouched','blob','3'*40),('new','blob','2'*40)])
        docs[changed]=cd
        with self.assertRaisesRegex(ValueError,'UNRELATED'):
            verify_only_additions(VerifiedPaths(old,docs.__getitem__),VerifiedPaths(changed,docs.__getitem__),{'new':'2'*40})

    def test_missing_addition_and_existing_file(self):
        from work.profit_1000_upgrade.authenticated_git_paths import verify_only_additions
        root,doc=tree([('exists','blob','1'*40)])
        for name in ['missing','exists']:
            with self.assertRaises((ValueError,KeyError)):
                verify_only_additions(VerifiedPaths(root,lambda _:doc),VerifiedPaths(root,lambda _:doc),{name:'1'*40})
