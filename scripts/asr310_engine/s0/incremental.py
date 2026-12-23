"""Pipelined replay of ASR 3.0 + 3.1, one file at a time. No scoring inputs."""
from pathlib import Path
import json,os,sys,time,concurrent.futures as cf
import fusion as a, segment31 as b,build31
from video_translate.utils.timecode import format_srt_time
os.umask(0o077)
def prep(k):
    wav=a.ROOT/'audio'/(k+'.wav')
    v=a.ROOT/'v30'
    cuepath=v/(k+'.srt');features=v/(k+'.json')
    cues,log=a.predict(wav)
    if not cuepath.exists():
        with cuepath.open('x') as f:
            for i,(l,h,s) in enumerate(cues,1):print(f'{i}\n{format_srt_time(l/1000)} --> {format_srt_time(h/1000)}\n{s}\n',file=f)
    if not features.exists():b.save(features,log)
    assert b.read(features)==log
    plan=b.ROOT/'signals'/(k+'.json')
    if not plan.exists():b.save(plan,b.evidence(k,{str(p.relative_to(a.ROOT)):a.digest(p)for p in (wav,features)}))
    return list(b.plans(k,b.read(plan)))
def request(job):
    k,start,end,lo,hi,msg=job
    target=b.ROOT/'votes'/f'{k}-{start:04}.json'
    if target.exists():return
    try:return b.ask(job)
    except RuntimeError:
        if end-start<70:raise
    groups=[]
    for l,r in ((start,(start+end)//2),((start+end)//2,end)):
        x,y=max(lo,l-10),min(hi,r+10)
        lines=msg.splitlines()[x-lo:y-lo]
        small='\n'.join(f"{i} "+s.split(" ",1)[1]for i,s in enumerate(lines,1))
        b.ask((k+"s",l,r,x,y,small))
        groups.append(b.read(b.ROOT/'votes'/f'{k}s-{l:04}.json'))
    b.save(target,dict(start=start,end=end,lo=lo,hi=hi,halves=True,ends=sum([x['ends']for x in groups],[]),strong=sum([x['strong']for x in groups],[])))
def run():
    for p in [a.ROOT/'v30',b.ROOT/'signals',b.ROOT/'votes']:p.mkdir(exist_ok=True)
    pending=[z.stem for z in sorted((a.ROOT/'audio').glob('a??.wav'))]
    assert len(pending)==1
    while pending:
        for k in list(pending):
            files=[a.ROOT/'v22'/k/'source.asr2.srt',a.ROOT/'wh'/(k+'.json'),a.ROOT/'qwen'/(k+'.json')]
            if not all(p.exists() for p in files):raise FileNotFoundError(files)
            jobs=prep(k)
            print(k,len(jobs),'votes',flush=True)
            with cf.ThreadPoolExecutor(3)as pool:list(pool.map(request,jobs))
            pending.remove(k)
        if pending:time.sleep(3)
    files=[a.ROOT/'fusion.py',a.ROOT/'recognize.py']
    for wav in sorted((a.ROOT/'audio').glob('a??.wav')):
        k=wav.stem
        files.extend([wav,a.ROOT/'v22'/k/'source.asr2.srt',a.ROOT/'v22'/k/'words.json',a.ROOT/'wh'/(k+'.json'),a.ROOT/'qwen'/(k+'.json'),a.ROOT/'v30'/(k+'.srt'),a.ROOT/'v30'/(k+'.json')])
    if not (a.ROOT/'v30/sealed.json').exists():b.save(a.ROOT/'v30/sealed.json',{str(p.relative_to(a.ROOT)):a.digest(p)for p in files})
    build31.run()
if __name__=='__main__':run()
