"""One edition per process. Restrict publication to this run's validated files."""
import argparse
import base64
import json
import os
from pathlib import Path
import re

from . import core, edition, nightly, store
from .core import require
from .publish import REPO, api


def reconcile(head, base, side):
    """An unrelated change (e.g. the other edition) can land during data collection."""
    if head == base:
        return
    diff = api('/compare/' + base + '...' + head)
    files = diff['files']
    require(diff['status']=='ahead' and len(files)<300, 'STALE_PARENT')
    protected = ['scripts/dc20_exit/', 'exit-plans/'+side+'/', '.github/workflows/dc20_', 'requirements.lock']
    if side == 'formal':
        protected += ['scripts/rc25/','data/market/raw/','outputs/decision/candidate_profit_v1/',
                      'outputs/decision/three_rank_top10_']
    for item in files:
        for key in ('filename','previous_filename'):
            require(not item.get(key,'').startswith(tuple(protected)), 'INPUT_CHANGED_RETRY')


def check_changes(side, mode, folder, old, paths, clock):
    require(len(paths)==len(set(paths)) and paths, 'EMPTY_OR_DUPLICATE')
    files=set()
    for path in paths:
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(folder.resolve()),
                'OUTSIDE_FOLDER')
        name=str(path.relative_to(folder))
        require('..' not in name, 'PATH')
        files.add(name)
    if mode=='train':
        from . import retrain
        retrain.run(side,folder,check=True)
        receipt=store.read(folder/'training.json')
        target=receipt['model_sha256']
        require('training.json' in files and files <= {'training.json',f'models/{target}.json'},
                'TRAIN_FILES')
        return
    require(mode=='daily', 'MODE')
    new=store.read_book(folder,side)
    store.transition(old,new,clock)
    touched={d for d,v in new['features'].items() if old['features'].get(d)!=v}
    require(files=={'book.json'} | {'features/'+d+'.json' for d in touched},'DAILY_FILES')
    for d in touched:
        store.check_evidence(new,d,store.read(folder/'features'/(d+'.json')))


def remote_bytes(path, head):
    meta=api('/contents/'+str(path)+'?ref='+head)
    require(meta['type']=='file' and meta['sha'], 'NO_PARENT')
    raw=api('/git/blobs/'+meta['sha'])
    require(raw['sha']==meta['sha'] and raw['encoding']=='base64', 'PARENT_BLOB')
    return base64.b64decode(raw['content'])


def remote_read(path, head):
    return json.loads(remote_bytes(path, head))


def publish(side,mode,paths):
    env=os.environ
    require(env['GITHUB_REPOSITORY']==REPO and env['GITHUB_REF']=='refs/heads/main'
            and env['GITHUB_EVENT_NAME'] in ('schedule','workflow_dispatch'), 'ENTRY')
    folder=store.folder_for(side)
    parent=api('/git/ref/heads/main')['object']['sha']
    require(re.fullmatch('[0-9a-f]{40}',parent), 'HEAD')
    reconcile(parent,env['GITHUB_SHA'],side)
    old=remote_read(folder/'book.json',parent)
    store.validate(old,side)
    check_changes(side,mode,folder,old,paths,nightly.now())
    if mode=='train':
        require(old==store.read_book(folder,side),'TRAIN_BOOK')
        remote_read(folder/'training.json',parent)
    else:
        current=store.read_book(folder,side)
        for d, sha in old['features'].items():
            if current['features'][d]==sha:
                continue
            path=folder/'features'/(d+'.json')
            before=remote_read(path,parent)
            store.check_evidence(old,d,before)
            after=store.read(path)
            require({k:v for k,v in before.items() if k!='rows'} ==
                    {k:v for k,v in after.items() if k!='rows'}, 'REPAIR_HEADER')
            for code, data in before['rows'].items():
                if old['days'][d]['rows'][code]['state']!='MISSING' or current['days'][d]['rows'][code]['state']=='MISSING':
                    require(after['rows'][code]==data, 'REPAIR_CHANGED_SIBLING')
    changes=[]
    for p in paths:
        sha=api('/git/blobs',dict(content=p.read_text(encoding='utf8'),encoding='utf-8'))['sha']
        changes.append(dict(path=str(p),mode='100644',type='blob',sha=sha))
    root=api('/git/commits/'+parent)['tree']['sha']
    tree=api('/git/trees',dict(base_tree=root,tree=changes))['sha']
    require(tree!=root,'EMPTY_COMMIT')
    label='正式' if side=='formal' else '全池'
    action='独立重训候选退出模型' if mode=='train' else '冻结退出方案与核对组合模拟'
    commit=api('/git/commits',dict(message=f'DC20 {label}版 · {action}',tree=tree,parents=[parent]))['sha']
    require(api('/git/ref/heads/main')['object']['sha']==parent, 'NEWER_HEAD_RETRY')
    if mode=='daily':
        store.transition(old,current,nightly.now())
    updated=api('/git/refs/heads/main',dict(sha=commit,force=False),'PATCH')
    require(updated['object']['sha']==commit,'REF')
    return commit


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('side',choices=core.SIDES)
    parser.add_argument('mode',choices=('daily','train','verify'))
    parser.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    side,mode=args.side,args.mode
    folder=store.folder_for(side)
    require(not args.publish or mode!='verify','READ_ONLY')
    issues=[]
    if mode=='daily':
        from .features import Market
        def source(d):
            if side=='formal':
                return core.formal('.',d)
            return core.full(Path('pool-source/latest.json').read_bytes(),d)
        revision=dict(main=os.getenv('GITHUB_SHA'),pool=os.getenv('POOL_SHA') if side=='full' else None)
        archive = None
        if side=='formal' and args.publish:
            def archive(path):
                return remote_bytes(path, revision['main'])
        issues,changed=edition.run(side,folder,Market(),source,revision=revision,archive=archive)
    else:
        from . import retrain
        store.production(folder,side)
        changed=retrain.run(side,folder,check=mode=='verify')
        report=store.read(folder/'training.json')
        print(side,'shadow only',report['rows'],'positions',report['days'],'signal dates',
              report['model_sha256'])
    for value in issues:
        print('::warning::',side,value)
    print(side,mode,'changed',list(map(str,changed)))
    if args.publish:
        commit=publish(side,mode,changed) if changed else ''
        with open(os.environ['GITHUB_OUTPUT'],'a') as fp:
            print('commit='+commit,file=fp)
            print('issues='+str(len(issues)),file=fp)


if __name__=='__main__':
    main()
