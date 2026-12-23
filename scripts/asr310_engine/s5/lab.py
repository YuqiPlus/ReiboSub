import os,sys,json,wave,hashlib,shutil
from pathlib import Path
import numpy as np
os.umask(0o077)
old=Path('../s4')
A=Path('audio30')
models=Path('../../models').resolve()
diar=models/'pyannote-speaker-diarization-community-1'
def read(p):return json.loads(Path(p).read_bytes())
def save(p,z):
    p=Path(p);p.parent.mkdir(exist_ok=True,parents=True)
    if p.exists():assert read(p)==z;return
    with p.open('x')as h:json.dump(z,h,ensure_ascii=False)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def cp(p,h=None):
    p=Path(p)
    if h is not None:assert sha(old/p)==h
    p.parent.mkdir(exist_ok=True,parents=True)
    if not p.exists():shutil.copyfile(old/p,p)
    assert sha(p)==sha(old/p)
def wav(k):
    with wave.open(str(old/A/'audio'/f'{k}.wav'))as h:
        assert h.getframerate()==16000 and h.getnchannels()==1
        return np.frombuffer(h.readframes(h.getnframes()),'<i2').astype('float32')/32768.
if __name__=='__main__':
    s=read(old/'sealed.json')
    cp('validation.json',s['validation_sha256'])
    for p,h in s['files'].items():cp(p,h)
    for p,h in s['evidence'].items():
        if p.startswith(('zones.','overlap/','decode/','stems/')):cp(p,h)
    for k,z in read('validation.json').items():assert sha(old/A/'audio'/f'{k}.wav')==z['sha']
    for p in ['edit','distance.py','edit.cpp',A/'fusion.py']:cp(p)
    Path('edit').chmod(0o700)
    print(len(s['files']))
