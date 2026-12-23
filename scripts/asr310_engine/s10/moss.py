from lab310 import *
import torch
from types import SimpleNamespace
sys.path[:0]=['libs','libs/clearvoice/models']
from mossformer2_ss.mossformer2 import MossFormer2_SS_16K
def model():
    assert sha('moss.pt')=='00a3a48bda492db1e829b85dd443f8f43a43039a3e90f1a24962ea9caf14a11a'
    raw=torch.load('moss.pt',map_location='cpu',weights_only=True)
    print(list(raw)[:5])
    state=raw.get('model',raw.get('state_dict',raw))
    args=SimpleNamespace(encoder_embedding_dim=512,mossformer_sequence_dim=512,num_mossformer_layer=24,encoder_kernel_size=16,num_spks=2)
    m=MossFormer2_SS_16K(args).model
    m.load_state_dict({k.removeprefix('module.'):v for k,v in state.items()},strict=True)
    return m.eval().cuda()
@torch.inference_mode()
def main():
    torch.set_num_threads(2);net=model()
    d=Path('moss');d.mkdir(exist_ok=True)
    for k in meta:
        x=pcm(k);jobs=[r for r in samples()if r[1]==k]
        for i,(key,kk,a,b,*_)in enumerate(jobs):
            p=d/key
            if p.with_suffix('.json').exists():continue
            l=max(0,a-580);r=min(len(x)//16,b+580)
            y=x[l*16:r*16]
            z=np.pad(y,(0,max(0,32000-len(y))))
            sig=np.stack([v[0,:len(y)].cpu().numpy()for v in net(torch.from_numpy(z[None]).cuda())])
            assert sig.shape==(2,len(y))and np.isfinite(sig).all()
            core=sig[:,(a-l)*16:(b-l)*16]
            vol=np.linalg.norm(core,axis=1)
            rho=float(np.nan_to_num(np.corrcoef(core)[0,1],nan=1.))
            ratio=float(min(vol)/max(max(vol),1.e-7))
            if abs(rho)<.8 and ratio>.035:
                with p.with_suffix('.npy').open('xb')as f:np.save(f,sig)
            write(p.with_suffix('.json'),dict(key=key,l=l,r=r,a=a,b=b,ratio=ratio,rho=rho))
            if i%60==0:print(k,i,len(jobs))
        print(k,'ready')
if __name__=='__main__':main()
