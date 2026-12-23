"""Separate local Korean word realignment, original transcript fixed. No reference inputs."""
from pathlib import Path
from collections import Counter
import json,hashlib,wave
import numpy as np
ROOT=Path(__file__).resolve().parent
P=ROOT.parent/'segments31'
A=ROOT.parent/'audio30'
def load(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(p,base,manifest):
    if sha(p)!=load(manifest)[str(p.relative_to(base))]:raise ValueError(p)
    return p
def data(k):
    return load(check(P/f'signals/{k}.json',P,P/'sealed.json'))
def waveform(k):
    with wave.open(str(check(A/f'audio/{k}.wav',A,A/'v30/sealed.json'))) as f:
        assert (f.getnchannels(),f.getsampwidth(),f.getframerate())==(1,2,16000)
        return np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype('float32')/32768.
def save(p,o):
    with p.open('x',encoding='utf8') as f:json.dump(o,f,ensure_ascii=False,indent=1)
def plans(rows,d):
    for size,pad,offset in [(7500,450,0),(10800,720,3500),(13900,500,6400)]:
        points=[(a+b)//2 for a,b,s in rows]
        for left in range(-offset,d,size):
            indices=[i for i,t in enumerate(points) if left<=t<left+size]
            if not indices:continue
            l,r=indices[0],indices[-1]+1
            a=rows[l][0]
            b=rows[r-1][1]
            # Include context on both sides, preserving the original token-to-audio pairing.
            while l and rows[l-1][0]>=a-2200:l-=1
            while r<len(rows) and rows[r][1]<=b+2200:r+=1
            start,end=max(0,rows[l][0]-pad),min(d,rows[r-1][1]+pad)
            if end-start<600 or end-start>26000:continue
            yield start,end,l,r,indices[0],indices[-1]+1

def main():
    import torch
    from qwen_asr import Qwen3ForcedAligner
    torch.set_num_threads(3)
    out=ROOT/'forced'
    out.mkdir(exist_ok=True)
    model=Qwen3ForcedAligner.from_pretrained(str(ROOT.parents[2]/'models/asr3/Qwen3-ForcedAligner-0.6B'),
                   dtype=torch.float32,device_map='cuda:0',attn_implementation='sdpa')
    proc=model.aligner_processor
    proc.tokenize_korean=lambda tokenizer,text:proc.tokenize_space_lang(text)
    for p in sorted((P/'signals').glob('a??.json')):
        k=p.stem
        if (out/p.name).exists():continue
        src=data(k)
        rows=src['rows']
        x=waveform(k)
        jobs=list(plans(rows,src['duration']))
        aligned=[[] for _ in rows]
        print(k,len(jobs),'windows')
        for s in range(0,len(jobs),8):
            chunk=jobs[s:s+8]
            texts=[' '.join(w[2].strip() for w in rows[l:r]) for a,b,l,r,i,j in chunk]
            with torch.inference_mode():
                preds=model.align(audio=[(x[a*16:b*16].copy(),16000) for a,b,*_ in chunk],text=texts,language='Korean')
            for z,(a,b,l,r,i,j) in zip(preds,chunk,strict=True):
                tokenmap=[u for u in range(l,r) for _ in proc.tokenize_space_lang(rows[u][2])]
                assert len(tokenmap)==len(z.items)
                ranges={}
                for u,it in zip(tokenmap,z.items):
                    if i<=u<j:
                        t=a+round(1000*it.start_time)
                        e=a+round(1000*it.end_time)
                        ranges[u]=[ranges.get(u,[t])[0],e]
                for u,(t,e) in ranges.items():
                    if a<=t<e<=b and e-t<=3200:aligned[u].append([t,e])
        save(out/p.name,aligned)
        print(k,Counter(map(len,aligned)))
if __name__=='__main__':main()
