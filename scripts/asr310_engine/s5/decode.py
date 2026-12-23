from lab import *
import sys
from video_translate.cache import cuda_library_dirs,prepend_library_path
m=sys.argv[1]
if m=='wh'and not os.getenv('WH_LIB'):
    env=dict(os.environ,WH_LIB='1')
    prepend_library_path(env,cuda_library_dirs())
    os.execve(sys.executable,[sys.executable,'-Bu',*sys.argv],env)
if m=='wh':
    from video_translate.ocr4.speech import whisper_engine
    engine=whisper_engine()
else:
    import torch
    from qwen_asr import Qwen3ASRModel
    torch.set_num_threads(2)
    cfg=dict(dtype=torch.bfloat16,device_map='cuda:0',attn_implementation='sdpa')
    root=Path('../../models/asr3')
    engine=Qwen3ASRModel.from_pretrained(str(root/'Qwen3-ASR-1.7B'),**cfg,max_inference_batch_size=8,max_new_tokens=70,forced_aligner=str(root/'Qwen3-ForcedAligner-0.6B'),forced_aligner_kwargs=cfg)
def batch(X):
    if m=='wh':
        for z in X:
            ss,_=engine.transcribe(z,language='ko',temperature=0.,beam_size=3,word_timestamps=True,condition_on_previous_text=False,vad_filter=False,without_timestamps=True,max_new_tokens=74)
            yield [[round(w.start*1000),round(w.end*1000),w.word,round(float(w.probability),3)]for s in ss if s.no_speech_prob<.70 and s.avg_logprob>-1.25 for w in s.words or []]
    else:
        with torch.inference_mode():
            res=engine.transcribe(audio=[(z,16000)for z in X],language='Korean',return_time_stamps=True)
        for z in res:
            yield [[round(w.start_time*1000),round(w.end_time*1000),w.text,None]for w in z.time_stamps or []]
def dest(key):return Path(f'wide-dec/{m}/{key}.json')
jobs=[key for key,*_ in read('zones.json')if read(f'wide/{key}.json')['usable']]
if len(sys.argv)>2:jobs=jobs[int(sys.argv[2])::2]
jobs=[key for key in jobs if not dest(key).exists()]
print(m,len(jobs))
for i in range(0,len(jobs),4):
    ask=jobs[i:i+4]
    if all(dest(k).exists()for k in ask):continue
    x=[s/max(.025,float(np.abs(s).max()))for key in ask for s in np.load('wide/'+key+'.npy')]
    result=list(batch(x))
    assert len(result)==len(x)
    for n,key in enumerate(ask):save(dest(key),result[2*n:2*n+2])
    if i%24==0:print(m,i,ask[0])
print('done')
