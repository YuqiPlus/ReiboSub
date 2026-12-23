from pairs import *
def events():
 for k in meta:yield from read(f'{k}-pairs.json')
def multi(e,j):
    return [norm(t)for t in e['new'][j]]
def when(e,j,s):
    spans=[]
    for m in ['wh','q']:
        ws=read(f"decode/{m}/{e['key']}-{j}.json")
        x,_,times,_=flatten(ws)
        a=x.find(s)
        if a<0:continue
        l=times[a][0];r=times[a+len(s)-1][-1]
        if l<r:spans.append((l,r))
    return list(map(int,np.median(spans,axis=0))) if spans else [0,0]
def context(e):
 return norm(''.join(t for i,t in e['ctx']))
def tie(s,t):
 return SM(None,s,t,autojunk=False).find_longest_match().size
def answers():
 for e in events():
    k=e['k'];loc=context(e)
    for j in (0,1):
        w,q=multi(e,j);raw=e['new'][j][0]
        if not raw.endswith('?')or not 2<=len(w)<=7 or w not in q or w in loc or not re.fullmatch('[가-힣]+',w):continue
        if tie(w,loc)>=2 or not e['active']:continue
        x,y=multi(e,1-j)
        if min(tie(loc,x),tie(loc,y))<2 or w in x+y:continue
        l,h=when(e,j,w);rows=original(k)
        i=max(e['active'],key=lambda i:overlap(l,h,*rows[i][:2]))
        a,b,s=rows[i]
        if overlap(a,b,l,h)<100 or '\n'in s:continue
        support=sum(w in norm(v)for v in e['old'][j])
        yield e,i,j,s,raw,support,l,h
if __name__=='__main__':
 for e,i,j,s,raw,support,l,h in answers():print(e['key'],i,s,raw,support,e['distinct'],l,h)
