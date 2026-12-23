"""Second local speech detector. No speaker naming, no ASR and no captions."""
import os
os.environ['PYANNOTE_METRICS_ENABLED']='0'
import torch
from pyannote.audio import Model, Inference
from align32 import ROOT,P,waveform,save
import numpy as np

def run():
    model=Model.from_pretrained(ROOT.parents[2]/'models/pyannote-speaker-diarization-community-1/segmentation/pytorch_model.bin')
    print(model.specifications)
    # Nonempty classes in powerset segmentation; aggregate overlapping 10s windows.
    infer=Inference(model,step=2.,skip_conversion=True,
          pre_aggregation_hook=lambda scores:1.-np.exp(scores[:,:,:1]),
          device=torch.device('cuda:0'),batch_size=10)
    folder=ROOT/'speech'
    folder.mkdir(exist_ok=True)
    for p in sorted((P/'signals').glob('a??.json')):
        if (folder/p.name).exists():continue
        wave=waveform(p.stem)
        val=infer({'waveform':torch.from_numpy(wave[None,:]),'sample_rate':16000})
        prob=val.data[:,0]
        timestamps=val.sliding_window[0].middle+np.arange(len(prob))*val.sliding_window.step
        assert np.isfinite(prob).all() and np.min(prob)>-.001 and np.max(prob)<1.001
        grid=np.arange(5,len(wave)//16,10)/1000.
        y=np.interp(grid,timestamps,prob)
        print(p.stem,len(y),np.percentile(y,[5,10,50,90]),flush=True)
        save(folder/p.name,np.rint(y*100).astype(int).tolist())
if __name__=='__main__':run()
