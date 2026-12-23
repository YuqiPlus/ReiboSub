from lab39 import *
def reco(e,n):return [norm(clean(w))for w in e['tracks'][n]]
def bank():
 for k in meta:yield from read(f'bank/{k}.json')
def words(e,n):
 v=reco(e,n);opp=reco(e,1-n)
 local=norm(''.join(x[1]for x in context(e,2400)))
 seq=set(s[i:j] for s in v for i in range(len(s))for j in range(i+2,min(i+13,len(s))+1))
 pool=[]
 for s in seq:
    hits=[i for i,t in enumerate(v)if s in t]
    if len(hits)<3 or s in local or any(s in p for p in opp)or not re.fullmatch('[가-힣]+',s):continue
    if re.search(r'(.{1,5})\1',s)or re.fullmatch('[어으아음와오하헉네응예]+',s):continue
    if not any(t.startswith(s)or t.endswith(s) for t in v):continue
    if cover(s,local)>.57:continue
    pool.append((s,hits))
 return [(s,h)for s,h in pool if not any(s!=t and s in t and len(g)>=len(h)-1 for t,g in pool)]
if __name__=='__main__':
 for e in bank():
    for j in (0,1):
        v=words(e,j)
        if v:print(e['key'],j,','.join(t+str(len(h))for t,h in v),'/'.join(reco(e,j)[::2])[:32])
