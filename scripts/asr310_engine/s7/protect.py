"""Post-validation conservative variant. Only needs predictions and their audio scores."""
from release import replace,variants
from common import *
from local import jamo
def pick(k):
 primary,wide=[read(f'release/{v}/{k}.json')for v in variants[1:]]
 for t in primary:
    lo,hi=sorted(t['score'])
    if t['why']=='channels' and len(t['sources'])<2 and lo<=0 and hi<1:continue
    yield t
 for t in wide:
    a,b=t['a'],t['b'];lo,hi=sorted(t['score']);c=set(t['kind'])
    if not b or t['confidence']<90 or any(t['idx']==u['idx']and t['l']<u['h'] and t['h']>u['l']for u in primary):continue
    if t['hits']==4 and lo>.25 and len(a)==len(b)==1 and jamo(b).startswith(jamo(a))and len(jamo(b))==3:
        yield dict(t,why='final_consonant')
    elif t['hits']==4 and lo>=5 and c=={'grammar'} and len(a)>1:
        yield dict(t,why='syntax')
    elif 'term'in c and t['hits']>=2 and hi>=2 and lo>=-2 and t['ph']>=.7 and len(a)==len(b)>=2:
        yield dict(t,why='phrase')
for k in meta:
    rows=base(k);audit=[]
    for t in sorted(pick(k),key=lambda u:(u['idx'],-u['l'])):
        i=t['idx'];s=rows[i][2];l,h=t['l'],t['h']
        out=(s[:l]+replace(t,s[l:h])+s[h:]).strip()
        assert norm(out)==norm(s[:l])+t['b']+norm(s[h:])
        audit.append(dict(t,before=s,after=out))
        rows[i][2]=out
    p=Path(f'release/Guard37/{k}.srt');p.parent.mkdir(exist_ok=True)
    with p.open('x')as f:
        for i,(a,b,s)in enumerate(rows,1):print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{s}\n',file=f)
    write(p.with_suffix('.json'),audit)
    print(k,len(audit))
write("protection.json",{str(p):sha(p)for p in [Path("protect.py"),Path("sealed.json"),*Path("release/Guard37").glob('*')]})
