"""Scoped GitHub channel. Fixed repository, branch and allowlisted derived files only."""
import base64,gzip,hashlib,json,os,re,time
from pathlib import Path
from urllib.request import Request,build_opener
from urllib.error import HTTPError,URLError
from engine import PROJECT,VERSION,check,digest,dump
from minute import Reject

BASE='https://api.github.com/repos/njedu2023-prog/DC20/'
BRANCH='rotation-data'
FILES=('state.json.gz','latest.json','README.md','audit.json')

def api(path,body=None,method=None,missing=False,raw=False):
    check(re.fullmatch('[a-zA-Z0-9_.?=/&-]+',path) and '..' not in path,'非法路径')
    headers={'Accept':'application/vnd.github.raw+json' if raw else 'application/vnd.github+json',
             'Authorization':'Bearer '+os.environ['GITHUB_TOKEN'],'X-GitHub-Api-Version':'2022-11-28'}
    if body is not None:headers['Content-Type']='application/json'
    req=Request(BASE+path,data=dump(body) if body is not None else None,headers=headers,method=method)
    for attempt in range(3):
        try:
            with build_opener(Reject()).open(req,timeout=30) as f:data=f.read(42000001)
            check(len(data)<=42000000,'存档超过安全上限')
            return data if raw else json.loads(data)
        except HTTPError as exc:
            if exc.code==404 and missing:return None
            if body is not None or exc.code<500 or attempt==2:raise RuntimeError('GitHub HTTP '+str(exc.code)) from None
        except (TimeoutError,URLError):
            if body is not None or attempt==2:raise RuntimeError('GitHub 请求失败') from None
        time.sleep(2+attempt)

def sha(v):
    check(re.fullmatch('[0-9a-f]{40}',v or ''),'提交标识无效')
    return v

def head(name):
    obj=api('git/ref/heads/'+name,missing=name==BRANCH)
    return sha(obj['object']['sha']) if obj else ''

def file(path,rev):
    return api('contents/'+path+'?ref='+sha(rev),raw=True)

def restore():
    ref=head(BRANCH)
    if not ref:return '',None
    audit=json.loads(file('audit.json',ref))
    check(audit['project']==PROJECT and audit['version']==VERSION,'研究档案版本冲突')
    b=file('state.json.gz',ref)
    check(digest(b)==audit['files']['state.json.gz'],'归档摘要与收据不符')
    data=json.loads(gzip.decompress(b))
    check(data['project']==PROJECT and data['version']==VERSION and max(data['days'])==audit['d'],'研究存档异常')
    return ref,data

def publish(path):
    root=Path(path)
    check(set(p.name for p in root.iterdir())==set(FILES),'仅接收指定文件')
    contents={p:(root/p).read_bytes() for p in FILES}
    receipt=json.loads(contents['audit.json']);parent=receipt['parent']
    check(receipt['project']==PROJECT and receipt['version']==VERSION,'研究发布版本冲突')
    for p in FILES[:-1]:check(digest(contents[p])==receipt['files'][p],'发布包摘要错误')
    check(head(BRANCH)==parent,'研究数据分支已更新，拒绝覆盖')
    if parent:
        t=api('git/trees/'+sha(parent))
        check(not t.get('truncated') and {x['path'] for x in t['tree']}==set(FILES),'分支有额外文件，停止更新')
    for b in contents.values():check(len(b)<=24000000,'需分卷归档')
    entries=[]
    for name,b in contents.items():
        obj=api('git/blobs',{'encoding':'base64','content':base64.b64encode(b).decode()})
        entries.append(dict(path=name,mode='100644',type='blob',sha=sha(obj['sha'])))
    tree=sha(api('git/trees',dict(tree=entries))['sha'])
    rev=sha(api('git/commits',dict(tree=tree,parents=[sha(parent)] if parent else [],
        message='全池轮动观察 '+receipt['d']+' · '+receipt['created']))['sha'])
    if parent:api('git/refs/heads/'+BRANCH,dict(sha=rev,force=False),'PATCH')
    else:api('git/refs',dict(ref='refs/heads/'+BRANCH,sha=rev))
    check(head(BRANCH)==rev and file('latest.json',rev)==contents['latest.json'],'发布读回未通过')
    print('研究分支已校验',rev)

if __name__=='__main__':publish('delivery')
