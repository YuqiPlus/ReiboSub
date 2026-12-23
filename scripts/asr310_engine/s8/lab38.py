"""No reference text or target lists. All paths below refer to frozen validation ASR runs."""
from pathlib import Path
import sys
old=Path('../s7')
sys.path.insert(0,str(old.resolve()))
from common import *
import common
from phon import near,sound
from functools import lru_cache
protected=read(old/'protection.json')
assert len(meta)==1 and all(sha(old/p)==h for p,h in protected.items())
@lru_cache(None)
def base(k):
 assert k in meta
 p=old/'release/Guard37'/f'{k}.srt'
 return [[round(t.start*1000),round(t.end*1000),t.text]for t in read_srt(p)]
common.base=base
def overlap(a,b,l,h):return max(0,min(b,h)-max(a,l))
def regions(k):
 rows=base(k)
 diar=read(run/f'diar/{k}.json')
 ov=np.load(run/f'overlap/{k}.npy')
 zones=read(run/f'profiles/{k}.json')['zones']
 def info(a,b):
    voices=Counter()
    for l,h,v in diar:
        if overlap(a,b,l,h)>=110:voices[v]+=overlap(a,b,l,h)
    return len(voices)
 jobs=[]
 for i,(a,b,s)in enumerate(rows):
    dt=sum(ov[a//10:b//10]>.5)*10
    if dt>=130 or info(a-180,b+180)>1 or '\n'in s:
        jobs.append([i,max(0,a-430),min(meta[k]['duration_ms'],b+500)])
 return jobs
if __name__=='__main__':
 for k in meta:
    jobs=regions(k);print(k,len(base(k)),len(jobs));write(f'{k}.regions.json',jobs)
