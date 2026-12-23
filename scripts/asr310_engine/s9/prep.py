from pathlib import Path
import sys,os
sys.path.insert(0,str(Path('../s6').resolve()))
from listen import *
parent=Path('../s8')
def zones(k):
 return read(run/f'profiles/{k}.json')['zones']
def prep():
 from video_translate.cache import cuda_library_dirs,prepend_library_path
 if not os.getenv('SEP_LIB'):
    env=dict(os.environ,SEP_LIB='1')
    prepend_library_path(env,cuda_library_dirs())
    os.execve(sys.executable,[sys.executable,'-Bu',*sys.argv],env)
 import torch
 from scipy.signal import resample_poly
 from video_translate.ocr4.overlap import separator,separate_wave
 torch.set_num_threads(2)
 model=separator(Path('../../models/sepformer-whamr16k'),'cuda')
 d=Path('condition');d.mkdir(exist_ok=True)
 for k in meta:
    x=pcm(k)
    for key,kk,a,b,_,_ in read(run/'zones.json'):
        if kk!=k or (d/f'{key}.json').exists():continue
        l=max(0,a-625);h=min(len(x)//16,b+625)
        raw=x[l*16:h*16]
        ref={}
        for u,v,p in zones(k).get(key,{}).get('near',[]):
            if u<b and v>a:continue
            ref.setdefault(p,x[u*16:min(v,u+1400)*16])
        prefix=np.zeros(0,'f')
        if len(ref)>=2:
            a1,a2=list(ref.values())[:2]
            # staggered overlap of two nearby clean turns as a speaker cue
            T=min(len(a1),len(a2));n=T//3
            prefix=np.zeros(T+n+1200,'f')
            for start,w in [(0,a1),(n,a2)]:
                prefix[start:start+T]+=w[:T]*np.clip(np.std(raw)/max(np.std(w),.001),.3,2.)
        sample=np.concatenate([prefix,raw]);slowed=resample_poly(sample,11,10)
        waves,_=separate_wave(slowed,model,'cuda')
        y=np.array([resample_poly(t,10,11)[len(prefix):len(sample)]for t in waves])
        seg=y[:,(a-l)*16:(b-l)*16]
        power=np.linalg.norm(seg,axis=1)
        corr=np.nan_to_num(np.corrcoef(*seg)[0,1],nan=1.)
        info=dict(a=a,b=b,l=l,h=h,cued=bool(len(prefix)),ratio=float(min(power)/max(.0001,max(power))),corr=float(corr))
        if info['ratio']>.045 and abs(corr)<.78:
            with (d/f'{key}.npy').open('xb') as f:np.save(f,y)
        write(d/f'{key}.json',info)
    print(k,'done')
if __name__=='__main__':prep()
