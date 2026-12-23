from prepare import *
import numpy as np,torch,wave
from pyannote.audio import Inference,Model
from pyannote.audio.utils.powerset import Powerset
folder=Path('overlap');folder.mkdir(exist_ok=True)
model=Model.from_pretrained(Path('../../models/pyannote-speaker-diarization-community-1/segmentation/pytorch_model.bin'))
s=model.specifications
print(s)
mask=Powerset(len(s.classes),s.powerset_max_classes).mapping.sum(dim=-1).numpy()>=2
print(mask)
def hook(scores):return np.exp(scores[:,:,mask]).sum(axis=2,keepdims=True)
infer=Inference(model,step=2.,skip_conversion=True,pre_aggregation_hook=hook,device=torch.device('cuda:0'),batch_size=10)
for k in read(Path('validation.json')):
 dest=folder/f'{k}.npy'
 if dest.exists():continue
 with wave.open(str(A/'audio'/f'{k}.wav'))as f:x=np.frombuffer(f.readframes(f.getnframes()),'<i2').astype('float32')/32768.
 out=infer({'waveform':torch.from_numpy(x[None,:]),'sample_rate':16000})
 t=out.sliding_window[0].middle+np.arange(len(out.data))*out.sliding_window.step
 y=np.interp(np.arange(5,len(x)//16,10)/1000,t,out.data[:,0])
 assert np.isfinite(y).all()and y.max()<=1.001
 with dest.open('xb')as f:np.save(f,y)
 print(k,'overlap >.5 seconds',sum(y>.5)/100)
