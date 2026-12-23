from lab310 import *
diar=Path('../../models/pyannote-speaker-diarization-community-1')
import torch
from pyannote.audio import Model
from collections import Counter
torch.set_num_threads(2)
model=Model.from_pretrained(str(diar/'embedding/pytorch_model.bin'),token=None).eval().cuda()
def unit(x):return x/np.maximum(1.e-7,np.linalg.norm(x,axis=-1,keepdims=True))
def encode(samples):
    ids=sorted(samples,key=lambda k:len(samples[k]));res={}
    for i in range(0,len(ids),20):
        keys=ids[i:i+20];n=max(16000,len(samples[keys[-1]]))
        x=np.stack([np.pad(samples[t],(0,n-len(samples[t])),mode='wrap')for t in keys])
        with torch.inference_mode():y=unit(model(torch.from_numpy(x[:,None,:]).cuda()).cpu().numpy())
        for k,z in zip(keys,y):
            if np.isfinite(z).all():res[k]=z
    return res

def profiles(k):
    tab=read(run/f'profiles/{k}.json')
    vec={tuple(key[1:]):v for key,v in zip(read(run/f'vectors/{k}.json'),np.load(run/f'vectors/{k}.npy'))if len(key)==3}
    if not tab["n"] or len({r for a,b,r in tab["ref"]}) != tab["n"]:
        write(f"profile-{k}.json",{});return
    P=unit(np.stack([np.mean([vec[a,b]for a,b,r in tab['ref']if r==j],axis=0)for j in range(tab['n'])]))
    snips={}
    for p in Path('moss').glob(k+'-*.npy'):
        z=read(p.with_suffix('.json'))
        for j,x in enumerate(np.load(p)):
            for pad in [100,520]:
                t=x[(z['a']-z['l']-min(pad,z['a']-z['l']))*16:(z['b']-z['l']+pad)*16]
                if len(t)>3800:snips[p.stem,j,pad]=t/max(.005,np.abs(t).max())
    ev=encode(snips);output={}
    for key in sorted(set(t[0]for t in ev)):
        v=[];labels=[]
        for j in range(2):
            s=[ev[key,j,pad]for pad in [100,520]if (key,j,pad)in ev]
            if not s:break
            m=unit(np.mean(s,axis=0));v.append(m)
            sc=m@P.T;who=int(sc.argmax());margin=float(sc[who]-np.partition(sc,-2)[-2])if len(sc)>1 else 0.
            labels.append([who,round(float(sc[who]),3),round(margin,3)])
        if len(v)!=2:continue
        cos=float(v[0]@v[1])
        distinct=cos<.55 and labels[0][0]!=labels[1][0]and all(c>=.22 and m>.04 for _,c,m in labels)
        output[key]=dict(labels=labels,distinct=distinct,cos=round(cos,3))
    print(k,len(output),sum(t['distinct']for t in output.values()))
    write(f'profile-{k}.json',output)
for k in meta:
    assert not (len(list(Path('moss').glob(k+'-*.json')))<sum(kk==k for _,kk,*_ in samples())), "upstream evidence missing"
    profiles(k)
