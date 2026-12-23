from lab import *
import torch
from pyannote.audio import Pipeline
from collections import Counter
torch.set_num_threads(3)
pipe=Pipeline.from_pretrained(str(diar),token=None).to(torch.device('cuda'))
for k in read('validation.json'):
    dest=Path('diar')/f'{k}.json'
    if dest.exists():continue
    x=wav(k)
    with torch.inference_mode():
        result=pipe({'waveform':torch.from_numpy(x[None,:]),'sample_rate':16000})
    turns=[[round(s.start*1000),round(s.end*1000),n] for s,_,n in result.speaker_diarization.itertracks(yield_label=True)]
    save(dest,turns)
    print(k,len(turns),Counter(t[-1]for t in turns))
