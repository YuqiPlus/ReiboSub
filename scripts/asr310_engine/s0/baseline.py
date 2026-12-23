"""Shared acoustic segmentation for single engines, no ground truth or language model."""
from pathlib import Path
import json, math, wave
import numpy as np
from fusion import ROOT,retime,flat,key
from video_translate.utils.timecode import format_srt_time
from video_translate.subtitle.srt import read_srt

def segment(rows,energy,space):
    n=len(rows)
    score=[0]+[math.inf]*n
    prev=[None]*(n+1)
    for i in range(n):
        length=0
        for j in range(i+1,min(i+35,n)+1):
            if j>i+1 and rows[j-1][0]-rows[j-2][1]>=700:break
            a,b=rows[i][0],rows[j-1][1]
            length+=len(key(rows[j-1][2]))
            if j>i+1 and (length>34 or b-a>5000):break
            duration=(b-a)/1000
            gap=rows[j][0]-b if j<n else 1000
            pause=min(3.,gap/130)
            if b>300 and b//10+30<len(energy):
                w=energy[b//10-26:b//10+26]
                if np.min(w[21:31])<np.median(w)*.24:pause+=.52
            cost=(1.35*((length-12)/12)**2+((duration-2.45)/1.95)**2+4*max(0,.86-duration)+1.65-pause)
            if score[i]+cost<score[j]:score[j]=score[i]+cost;prev[j]=i
    cues=[]
    while n:
        i=prev[n]
        text=space.join(r[2].strip() for r in rows[i:n])
        cues.append([rows[i][0],rows[n-1][1],text])
        n=i
    return cues[::-1]

def make(model,k):
    obj=json.loads((ROOT/model/(k+'.json')).read_bytes())
    orig=obj['words'];d=obj['duration']
    with wave.open(str(ROOT/'audio'/(k+'.wav'))) as f:
        x=np.frombuffer(f.readframes(f.getnframes()),'<i2').astype(float)
    assert len(x)//16==d
    energy=np.mean(x[:len(x)//160*160].reshape(-1,160)**2,axis=1)
    # Passing no other text: just the same 36ms monotone timestamp projection on both engines.
    raw=retime(orig,[],d)
    cues=segment(raw,energy,' ')
    assert flat(cues)==flat(orig)
    assert all(0<=a<b<=d and txt.strip() for a,b,txt in cues)
    assert all(p[1]<=q[0]for p,q in zip(cues,cues[1:]))
    out=ROOT/(model+'_alone')
    out.mkdir(exist_ok=True)
    p=out/(k+'.srt')
    if not p.exists():
        with p.open('x')as f:
            for j,(a,b,s) in enumerate(cues,1):
                print(f'{j}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{s}\n',file=f)
    assert [(round(c.start*1000),round(c.end*1000),c.text) for c in read_srt(p)]==[tuple(r)for r in cues]
    stats=dict(words=len(orig),zero=sum(a==b for a,b,*_ in orig),overlap=sum(u[1]>v[0]for u,v in zip(orig,orig[1:])),cues=len(cues),moved=sum(r[:2]!=t[:2]for r,t in zip(raw,orig)))
    print(k,model,stats)
    return stats
if __name__=='__main__':
 for model in ('wh','qwen'):
    for src in sorted((ROOT/model).glob('a??.json')):make(model,src.stem)
