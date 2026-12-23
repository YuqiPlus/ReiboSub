from lab import *
from collections import Counter
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
def norm(x):return x/np.maximum(1e-8,np.linalg.norm(x,axis=-1,keepdims=True))
def make(k):
    tags=read(f'vectors/{k}.json');vs=np.load(f'vectors/{k}.npy')
    vectors=dict(zip(map(tuple,tags),vs))
    solo=[(tuple(t),v)for t,v in zip(tags,vs)if len(t)==3]
    if not solo:return {},[],[]
    x=np.stack([v for t,v in solo]);models=[]
    for n in range(2,min(9,len(x)//10+1)):
        y=KMeans(n_clusters=n,n_init=10,random_state=5).fit_predict(x)
        if min(np.bincount(y))<max(6,len(x)*.035):continue
        sil=silhouette_score(x,y,metric='cosine')
        models.append((sil-.009*n,n,y))
    score,n,y=max(models,default=(0,1,None))
    if score<.12:n=1;y=np.zeros(len(x),dtype=int)
    proto=[]
    for i in range(n):
        z=x[y==i];sim=z@norm(z.mean(0))
        proto.append(norm(z[sim>=np.quantile(sim,.22)].mean(0)))
    P=np.stack(proto)
    refs=[]
    for (t,v),i in zip(solo,y):
        s=v@P.T;delta=s[i]-(np.partition(s,-2)[-2]if n>1 else 0)
        if s[i]>=.39 and delta>.07:refs.append([*t[1:],int(i)])
    print(k,n,round(score,3),len(refs))
    return vectors,P,refs
def link(k):
    vs,P,refs=make(k)
    allrows={}
    for key,episode,a,b,l,r in read('zones.json'):
        if episode!=k:continue
        w=read(f'wide/{key}.json')
        if not w['usable'] or not read(f'stems/{key}.json')['usable']:continue
        def clip(x,offset):return x[:,(a-offset)*16:(b-offset)*16]
        short=clip(np.load(old/'stems'/f'{key}.npy'),l)
        wide=clip(np.load(f'wide/{key}.npy'),w['l'])
        corr=np.abs(np.corrcoef(np.vstack([short,wide])))[:2,2:]
        pair=(0,1)if np.trace(corr)>=np.trace(corr[:,::-1])else (1,0)
        voices=[];vec=[]
        for i,j in enumerate(pair):
            signals=[vs[t]for t in [(key,'stems',i,u)for u in [0,1]]+[(key,'wide',j,u)for u in [0,1]] if t in vs]
            if not signals:break
            v=norm(np.mean(signals,0));vec.append(v)
            sim=v@P.T;who=int(sim.argmax())
            margin=sim[who]-(np.partition(sim,-2)[-2]if len(P)>1 else 0)
            agree=sum(int((s@P.T).argmax()==who)for s in signals)
            ok=bool(sim[who]>=.26 and margin>=.045 and agree>=3 and corr[i,j]>=.51)
            voices.append(dict(who=who,conf=round(float(sim[who]),3),margin=round(float(margin),3),agree=agree,ok=ok,corr=round(float(corr[i,j]),3)))
        if len(voices)!=2:continue
        cos=float(vec[0]@vec[1])
        distinct=all(v['ok']for v in voices)and voices[0]['who']!=voices[1]['who']and cos<.58
        allrows[key]=dict(a=a,b=b,l=l,r=r,wide=w['l'],pair=list(pair),voices=voices,cos=round(cos,3),distinct=distinct,near=[t for t in refs if t[0]<=b+5500 and t[1]>=a-5500])
    print(len(allrows),Counter((sum(v['ok']for v in z['voices']),z['distinct']) for z in allrows.values()))
    save(f'profiles/{k}.json',dict(n=len(P),ref=refs,zones=allrows))
if __name__=='__main__':
    for k in read('validation.json'):link(k)
