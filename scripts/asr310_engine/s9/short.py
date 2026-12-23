from dedup import *
from judge39 import worth
def extra():
 for key,k,a,b,*_ in read('extra.json'):
    if not Path(f'additional/{key}.npy').exists():continue
    e=dict(k=k,key=key,a=a,b=b,tracks=[[read(f'extra-asr/{m}/{key}-{j}.json')for m in ('wh','q')]for j in range(2)])
    idx=int(key.split('extra')[1]);s=baseline(k)[idx][2]
    local=norm(''.join(t for _,t in context(e,1700)))
    for j in (0,1):
        a1,a2=reco(e,j)
        if min(len(a1),len(a2))<2 or voiced(e,1-j)<2:continue
        x=SM(None,a1,a2,autojunk=False).find_longest_match()
        if x.size<2:continue
        w=a1[x.a:x.a+x.size]
        if w in local or cover(w,local)>.65 or any(w in n for n in reco(e,1-j)):continue
        if len(w)<max(len(a1),len(a2))*.55:continue
        yield key,j,w,brief(e)
if __name__=='__main__':
 for key,j,w,v in extra():print(key,j,w,v[2],v[1])
