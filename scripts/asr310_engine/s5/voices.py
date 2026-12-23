from lab import *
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
def solos(k,x):
    ov=np.load(f'overlap/{k}.npy')
    sp=read(f'diar/{k}.json')
    c=np.zeros(len(ov))
    for a,b,s in sp:c[a//10:b//10]+=1
    for a,b,s in sp:
        ii=np.where((c[a//10:b//10]==1)&(ov[a//10:b//10]<.18))[0]+a//10
        for g in np.split(ii,np.where(np.diff(ii)>7)[0]+1):
            if len(g)<95:continue
            for u in range(g[0],g[-1],210):
                v=min(g[-1]+1,u+235)
                if v-u>=95:yield (s,int(u)*10,int(v)*10),x[u*160:v*160]
for k in read('validation.json'):
    samples=dict(solos(k,wav(k)))
    print(k,Counter(t[0]for t in samples))
    for key,label,a,b,l,r in read('zones.json'):
        if label!=k:continue
        for mode in ('wide','stems'):
            info=read(f'{mode}/{key}.json')
            if not info['usable']:continue
            z=np.load((old if mode=='stems' else Path('.'))/mode/f'{key}.npy')
            start=info.get('l',l)
            for j,s in enumerate(z):
                for n,pad in enumerate([120,620]):
                    u=max(0,a-start-pad);v=min(b-start+pad,len(s)//16)
                    if v-u<290:continue
                    vclip=s[u*16:v*16]
                    samples[key,mode,j,n]=vclip/max(.02,float(np.abs(vclip).max()))
    em=encode(samples)
    ref=[t for t in em if len(t)==3]
    print(k,len(ref),len(em))
    save(f'vectors/{k}.json',list(map(list,em)))
    with open(f'vectors/{k}.npy','xb')as f:np.save(f,np.stack(list(em.values())) if em else np.empty((0,0)))
