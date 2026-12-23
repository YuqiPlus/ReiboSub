from lab import *
from video_translate.cache import cuda_library_dirs,prepend_library_path
if not os.getenv('SEP_LIB'):
    env=dict(os.environ,SEP_LIB='1')
    prepend_library_path(env,cuda_library_dirs())
    os.execve(sys.executable,[sys.executable,'-Bu',*sys.argv],env)
from video_translate.ocr4.overlap import separator,separate_wave
import torch
torch.set_num_threads(3)
sep=separator(models/'sepformer-whamr16k','cuda')
Path('wide').mkdir(exist_ok=True)
last=None
for j,(key,k,a,b,_,_) in enumerate(read('zones.json')):
    if Path('wide/'+key+'.json').exists():continue
    if last!=k:x=wav(k);last=k
    l=max(0,a-1950);r=min(len(x)//16,b+1950)
    y,scale=separate_wave(x[l*16:r*16],sep,'cuda')
    core=np.stack(y)[:,(a-l)*16:(b-l)*16]
    levels=np.linalg.norm(core,axis=1)
    rho=abs(float(np.corrcoef(*core)[0,1]))
    rat=float(min(levels)/max(max(levels),1e-6))
    ok=bool(rat>=.065 and rho<.78)
    if ok:
        with open(f'wide/{key}.npy','xb')as f:np.save(f,np.stack(y))
    save(f'wide/{key}.json',dict(l=l,r=r,ratio=rat,rho=rho if np.isfinite(rho)else 1.,usable=ok))
    if j%60==0:print(j,key)
print('done')
