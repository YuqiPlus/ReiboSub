from lab310 import *
def run_decode(m):
    from video_translate.cache import cuda_library_dirs,prepend_library_path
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
        engine=Qwen3ASRModel.from_pretrained(str(root/'Qwen3-ASR-1.7B'),**cfg,max_inference_batch_size=8,max_new_tokens=85,forced_aligner=str(root/'Qwen3-ForcedAligner-0.6B'),forced_aligner_kwargs=cfg)
    d=Path('decode')/m;d.mkdir(exist_ok=True,parents=True)
    for k in meta:
        import time
        assert not (len(list(Path('moss').glob(k+'-*.json')))<sum(kk==k for _,kk,*_ in samples())), "upstream evidence missing"
        jobs=[]
        for key,kk,a,b,*_ in samples():
            if k!=kk:continue
            p=Path('moss')/key
            if not p.with_suffix('.npy').exists():
                assert p.with_suffix('.json').exists()
                continue
            z=read(p.with_suffix('.json'))
            for index,x in enumerate(np.load(p.with_suffix('.npy'))):
                tag=key+'-'+str(index)
                if (d/f'{tag}.json').exists():continue
                x=x/max(.02,float(np.abs(x).max()))*.84
                jobs.append((tag,z['l'],x))
        for i in range(0,len(jobs),8):
            batch=jobs[i:i+8]
            if m=='q':
                with torch.inference_mode():res=engine.transcribe(audio=[(x,16000)for a,l,x in batch],language='Korean',return_time_stamps=True)
            for j,(a,l,x) in enumerate(batch):
                if m=='q':
                    words=[[l+round(w.start_time*1000),l+round(w.end_time*1000),w.text]for w in res[j].time_stamps or []]
                else:
                    ss,_=engine.transcribe(x,language='ko',beam_size=4,temperature=0.,word_timestamps=True,vad_filter=False,condition_on_previous_text=False)
                    words=[[l+round(w.start*1000),l+round(w.end*1000),w.word]for s in ss for w in s.words or []]
                write(d/f'{a}.json',words)
            if i%40==0:print(k,i,len(jobs))
if __name__=='__main__':run_decode(sys.argv[1])
