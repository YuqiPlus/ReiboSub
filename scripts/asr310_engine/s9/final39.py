from release import save
from responses import *
def infer(k):
    rows=baseline(k)
    for p in read('release/ASR39/changes.json'):
        if p['k']!=k:continue
        if p['method']=='extend':
            e=next(z for z in read(f'bank/{k}.json') if z['key']==p['key'])
            h,l,r=timestamp(e,p['stem'],p['delta'])
            if len(h)<5 or len(p['hits'])<5:continue
            if not overlap(l,r,*rows[p['i']][:2]):continue
        yield dict(p,kind='voice')
    for _,i,t,r,hits,sp,ev in answers(k):
        if len(hits)<4 or not any(j<4 for j in hits)or not any(j>=6 for j in hits):continue
        if '\n'in t:continue
        times=[]
        for j in hits:
            if j<6:continue
            m=('wh','q')[j%2]
            w=read(f'answers/{m}/{k}-{i}-{(j-6)//2}.json')
            for a,b,s in w:
                if norm(s)==r and b-a>=65 and abs(a-rows[i][1])<=450:times.append([a,b])
        if not times:continue
        l,h=map(int,np.median(times,axis=0))
        dst=max(range(i,min(i+2,len(rows))),key=lambda j:overlap(*rows[j][:2],l,h))
        if not overlap(*rows[dst][:2],l,h):continue
        before=rows[dst][2]
        if '\n'in before or norm(before).startswith(r)or norm(before).endswith(r):continue
        new=before+'\n- '+r if dst==i else r+'\n- '+before
        yield dict(k=k,i=dst,original=before,new=new,kind='reply',hits=hits,delta=r,ms=[l,h],both=any(a%2 for a in hits)and any(not a%2 for a in hits))
    for _,i,s,t in variants(k):
        yield dict(k=k,i=i,original=s,new=t,kind='style')
if __name__=='__main__':
 f=read('sealed.json')
 assert all(sha(p)==h for p,h in f['files'].items())
 for m in ('q','wh'):assert len(list(Path(f'answers/{m}').glob('*')))==2*sum(t.endswith('?')for k in meta for a,b,t in baseline(k))
 allopts=[p for k in meta for p in infer(k)]
 print([(p['k'],p['i'],p['kind'],p['new'])for p in allopts])
 for v in ['Cross39','Voice39','Standard39']:
    log=[]
    for k in meta:
        rows=[t.copy()for t in baseline(k)]
        for p in allopts:
            if k!=p['k']:continue
            if p['kind']=='style'and v!='Standard39':continue
            if v=='Cross39'and not p.get('both',True):continue
            i=p['i']
            if rows[i][2]!=p['original']:continue
            rows[i][2]=p['new'];log.append(p)
        save(k,v,rows)
    f['versions'].append(v);write(f'release/{v}/changes.json',log)
 f['files'].update({str(p):sha(p)for p in Path('.').rglob('*') if p.is_file()})
 write('final-seal.json',f)
