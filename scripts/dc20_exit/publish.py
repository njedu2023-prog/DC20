"""Publish only the approved exit book on main via a non-forced GitHub API update."""
import base64
import json
import os
from pathlib import Path
import urllib.request
from .core import BOOK, SIDES, encode, load, require, at, CN
from datetime import datetime

REPO='njedu2023-prog/DC20'


def api(path, body=None, method=None):
    data=None if body is None else encode(body)
    request=urllib.request.Request("https://api.github.com/repos/"+REPO+path,
        data=data, method=method, headers={'Authorization':'Bearer '+os.environ['GITHUB_TOKEN'],
        'Accept':'application/vnd.github+json','Content-Type':'application/json'})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)


def check_transition(old,new,clock):
    """Re-read the parent and disallow deletion, repricing and backdating."""
    for side in SIDES:
        require(old[side].keys() <= new[side].keys(), 'LOST_HISTORY')
        for d,day in new[side].items():
            prev=old[side].get(d)
            if prev is None:
                require(at(day['t'],22)<=clock<at(day['u'],9), 'LATE_PLAN')
                continue
            for key in prev.keys()-{'rows','plan_sha256'}:
                require(day[key]==prev[key], 'PLAN_SOURCE_CHANGED')
            require(day['rows'].keys()==prev['rows'].keys(), 'ROSTER_CHANGED')
            for code,before in prev['rows'].items():
                after=day['rows'][code]
                if before==after:
                    continue
                if before['state']=='MISSING' and after['state']!='MISSING':
                    require(clock<at(day['u'],9) and before['rank']==after['rank'], 'REPAIR_WINDOW')
                    continue
                require(before['active'] and before['check'] in ('REVIEW','PENDING') and
                        clock>=at(day['u'],15), 'CHECK_ONCE')
                allowed={'check','result','checked_at','session_sha256'}
                require(all(before.get(k)==after.get(k) for k in (before.keys()|after.keys())-allowed),
                        'REPRICE')


def main():
    env=os.environ
    require(env['GITHUB_REPOSITORY']==REPO and env['GITHUB_REF']=='refs/heads/main'
            and env['GITHUB_EVENT_NAME'] in ('schedule','workflow_dispatch'), 'ENTRY')
    base=env['GITHUB_SHA']
    doc=load(Path.cwd())
    require(api('/git/ref/heads/main')['object']['sha']==base,'STALE_SOURCE')
    previous=api('/contents/'+str(BOOK)+'?ref='+base)
    require(previous['sha'] and previous['type']=='file','MISSING_BASE_BOOK')
    parent=json.loads(base64.b64decode(api('/git/blobs/'+previous['sha'])['content']))
    check_transition(parent,doc,datetime.now(CN))
    tree=api('/git/commits/'+base)['tree']['sha']
    blob=api('/git/blobs',dict(content=encode(doc).decode(),encoding='utf-8'))['sha']
    require(blob!=previous['sha'],'UNCHANGED')
    tree=api('/git/trees',dict(base_tree=tree,tree=[dict(path=str(BOOK),mode='100644',type='blob',sha=blob)]))['sha']
    head=api('/git/commits',dict(message='DC20 · 冻结三档退出计划及模拟核验',tree=tree,parents=[base]))['sha']
    # The parent and unchanged source SHA were checked before constructing a one-file tree.
    require(api('/git/ref/heads/main')['object']['sha']==base,'NEWER_SOURCE')
    updated=api('/git/refs/heads/main',dict(sha=head,force=False),'PATCH')
    require(updated['object']['sha']==head,'PUBLISH')
    with open(env['GITHUB_OUTPUT'],'a') as output:
        print('commit='+head,file=output)


if __name__=='__main__':
    main()
