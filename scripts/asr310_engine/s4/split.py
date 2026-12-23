from common34 import *
import sys
from video_translate.cache import cuda_library_dirs,prepend_library_path
if not os.getenv('SEP_LIB'):
    env=dict(os.environ,SEP_LIB='1')
    prepend_library_path(env,cuda_library_dirs())
    os.execve(sys.executable,[sys.executable,'-Bu',*sys.argv],env)
from video_translate.ocr4.overlap import separator,separate_wave
import torch
torch.set_num_threads(3)
sep=separator(Path('../../models/sepformer-whamr16k'),'cuda')
Path('stems').mkdir(exist_ok=True)
last=None
for j,(key,k,a,b,l,r) in enumerate(read('zones.json')):
    if Path('stems/'+key+'.json').exists():continue
    if last!=k:
        with wave.open(str(A/'audio'/f'{k}.wav'))as h:x=np.frombuffer(h.readframes(h.getnframes()),'<i2').astype('float32')/32768
        last=k
    y,scale=separate_wave(x[l*16:r*16],sep,'cuda')
    core=np.stack(y)[:,(a-l)*16:(b-l)*16]
    levels=np.linalg.norm(core,axis=1)
    rho=abs(float(np.corrcoef(*core)[0,1]))
    rat=float(min(levels)/max(max(levels),1e-6))
    ok=bool(rat>=.06 and rho<.8)
    if ok:
        with open(f'stems/{key}.npy','xb') as f:np.save(f,np.stack(y))
    save(f'stems/{key}.json',dict(ratio=rat,rho=rho if np.isfinite(rho)else 1.,usable=ok))
    if j%30==0:print(j,key)
print('done')
