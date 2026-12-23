from propose import *
def locate(ws,p):
    if not ws:return
    chars=f.chars(ws)
    i=canonical(txt(ws)).find(p)
    if i<0:return
    j=i+len(p)-1
    w=ws[chars[i][2]:chars[j][2]+1]
    prob=[v[3]for v in w if v[3]is not None]
    return [w[0][0],w[-1][1],round(float(np.mean(prob)),3) if prob else None]
def gen(k):
 rows=base(k)
 for key,z in core(k).items():
    p=Path(f'proposals/{key}.json')
    if Path(f'backup/{key}.json').exists():p=Path(f'backup/{key}.json')
    if not p.exists():continue
    s=read(p)
    if s['op']=='keep':continue
    j=s['track'];x=s['after'].strip();y=(s.get('before')or'').strip()
    part=canonical(x)
    if not part or len(part)>18 or '\n'in x or re.search(r'(.{1,4})\1\1',part):continue
    a,b=z['a'],z['b']
    tr=window(key,z)
    support=[locate(w,part)for w in tr[j]]
    evidence=[w for w in support if w and w[1]>w[0]and w[0]<b+100 and w[1]>a-100]
    if not evidence:continue
    l,h=[int(np.median(t))for t in zip(*[w[:2] for w in evidence])]
    alt=sum(part in canonical(txt(w))for w in tr[1-j])
    local=nearby(rows,l-1600,h+1600)
    nearby_text=canonical(''.join(t[3]for t in local))
    if s['op']=='add'and part in nearby_text:continue
    if s['op']=='fix'and (not canonical(y) or part==canonical(y)):continue
    src=nearby(rows,max(a-150,l-300),min(b+150,h+300))
    if s['op']=='fix':src=[t for t in src if y in t[3] and t[3].count(y)==1]
    if not src:continue
    target=max(src,key=lambda r:min(r[2],h)-max(r[1],l))
    if min(target[2],h)<=max(target[1],l):continue
    wh=max([v[2]for v in evidence if v[2]!=None]or[0])
    hit=[int(bool(w))for w in support]
    z0=z['voices'][j]
    role=[q for q in z['near']if q[2]==z0['who']]
    yield dict(key=key,cue=target[0],s=s,ms=[l,h],hits=hit,conf=wh,valid=len(evidence),opposite=alt,
        voice=z0,distinct=z['distinct'],turns=role,tracks=[[txt(w)for w in track]for track in tr],
        context=[r[3]for r in local],original=target[3])
if __name__=='__main__':
 for k in read('validation.json'):
    res=list(gen(k));print(k,len(res))
    for v in res:
        if v['distinct']: print(v['key'],v['s'].get('before'),v['s']['after'],v['hits'],v['conf'],v['opposite'])
