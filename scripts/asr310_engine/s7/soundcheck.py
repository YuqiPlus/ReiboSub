from common import *
from video_translate.cache import cuda_library_dirs,prepend_library_path
if not os.getenv('WH_LIB'):
 env=dict(os.environ,WH_LIB='1')
 prepend_library_path(env,cuda_library_dirs())
 os.execve(sys.executable,[sys.executable,'-Bu',*sys.argv],env)
from video_translate.ocr4.speech import whisper_engine
from faster_whisper.tokenizer import Tokenizer
from faster_whisper.audio import pad_or_trim
model=whisper_engine()
tok=Tokenizer(model.hf_tokenizer,True,task="transcribe",language="ko")
def rank(y,texts):
    f=model.feature_extractor(y)
    enc=model.encode(pad_or_trim(f))
    out=[]
    for s in texts:
        w=tok.encode(' '+s.strip())
        a=model.model.align(enc,tok.sot_sequence,[w],f.shape[-1])[0]
        p=np.array(a.text_token_probs)
        assert len(p)==len(w)
        out.append(round(float(np.log(p.clip(1e-8,1)).sum()),4))
    return out
def hear(k):
 r=base(k);x=pcm(k)
 assert sha(ds/'audio'/f'{k}.wav')==meta[k]['sha']
 grouped=defaultdict(list)
 for i,t in enumerate(read(k+'.jobs.json')):
    p=Path(f'checks/{k}-{i}.json')
    if not p.exists():continue
    n,c,cat=read(f'votes/{k}-{i}.json')
    y=t['options'][n-1]['y']
    if not y:continue
    m=t['idx'];a,b=t['l'],t['h'];s=r[m][2]
    if len(y)==len(t['old']):
        it=iter(y);y=''.join(next(it) if norm(c)else c for c in s[a:b])
    grouped[m].append((i,s[:a]+y+s[b:]))
 print(k,len(grouped))
 result={}
 for m,group in grouped.items():
    texts=[r[m][2]]+[t for i,t in group]
    for w in (0,1):
        left=max(m-w,0);right=min(m+w,len(r)-1)
        y=x[max(0,r[left][0]-120)*16:(r[right][1]+120)*16]
        ins=[' '.join([q[2]for q in r[left:m]]+[s]+[q[2]for q in r[m+1:right+1]]) for s in texts]
        scores=rank(y,ins)
        for (i,_),h in zip(group,scores[1:]):
            result.setdefault(i,[]).append(round(h-scores[0],3))
 write(k+'.likelihood.json',result)
for k in meta:hear(k)
