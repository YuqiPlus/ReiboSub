import os,json,hashlib,shutil,wave
from pathlib import Path
import numpy as np
os.umask(0o077)
old=Path('../s3')
A=Path('audio30')
def read(p):return json.loads(Path(p).read_bytes())
def save(p,z):
    p=Path(p)
    p.parent.mkdir(exist_ok=True,parents=True)
    if p.exists():assert read(p)==z;return
    with p.open('x')as h:json.dump(z,h,ensure_ascii=False)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def cp(p,h=None):
    p=Path(p)
    if h is not None:assert sha(old/p)==h
    p.parent.mkdir(exist_ok=True,parents=True)
    if not p.exists():shutil.copyfile(old/p,p)
    assert sha(p)==sha(old/p)
def zones(k):
    scores=np.load('overlap/'+k+'.npy')
    points=np.where(scores>.5)[0]
    spans=[]
    for run in np.split(points,np.where(np.diff(points)>12)[0]+1):
        if len(run)<15:continue
        a=int(run[0])*10;b=int(run[-1]+1)*10
        if spans and a-spans[-1][1]<800:spans[-1][1]=b
        else:spans.append([a,b])
    for l,r in spans:
        n=1+(r-l-1)//3900
        for j in range(n):
            a=l+round((r-l)*j/n);b=l+round((r-l)*(j+1)/n)
            yield [a,b,max(0,a-850),min(len(scores)*10,b+850)]
if __name__=='__main__':
    s=read(old/'sealed.json')
    cp('validation.json',s['validation_sha256'])
    for p,h in s['files'].items():cp(p,h)
    for name in ['distance.py','edit','edit.cpp',A/'fusion.py']:cp(name)
    Path('edit').chmod(0o700)
    raw=read(old/A/'v30/sealed.json')
    alljobs=[]
    for k,item in read('validation.json').items():
        for p in [f'audio/{k}.wav',f'v22/{k}/words.json',f'wh/{k}.json',f'qwen/{k}.json']:
            cp(A/p,raw[p])
        assert sha(A/'audio'/f'{k}.wav')==item['sha']
        p=f'overlap/{k}.npy';cp(p,s['evidence'][p])
        jobs=list(zones(k))
        print(k,len(jobs),sum(b-a for a,b,l,r in jobs))
        for j,span in enumerate(jobs):alljobs.append([f'{k}-{j:03}',k,*span])
    save('zones.json',alljobs)
