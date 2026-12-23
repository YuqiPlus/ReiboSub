"""Resolve LLM votes jointly over the whole file. Return ordered word spans only."""
import re,sys,math
from pathlib import Path
from segment31 import ROOT,SRC,plans,read,save,digest
from video_translate.subtitle.srt import read_srt
from video_translate.utils.timecode import format_srt_time

def clean(s):return ''.join(s.split())
def lengths(s):return sum(1 if ord(c)>255 else .56 for c in s if c.isalnum())
def ends_llm(k,data):
    votes=set()
    strong=set()
    for _,start,end,lo,hi,_ in plans(k,data):
        z=read(ROOT/'votes'/f'{k}-{start:04}.json')
        assert (start,end,lo,hi)==(z['start'],z['end'],z['lo'],z['hi'])
        votes.update(z['ends'])
        strong.update(z['strong'])
    return votes,strong

def original(k,rows):
    ptr=0
    out=[]
    for cue in read_srt(SRC/'v30'/f'{k}.srt'):
        a=ptr
        while ptr<len(rows) and rows[ptr][1]<=round(cue.end*1000):
            ptr+=1
        assert text(rows,a,ptr)==cue.text
        out.append(ptr)
    assert ptr==len(rows)
    return out

def text(rows,i,j):
    return ''.join(r[2] for r in rows[i:j]).strip()

def cutcost(data,i,votes,strong):
    rows=data['rows']
    if i==len(rows):return 0.
    gap,quiet=data['stats'][i-1]
    word,nextword=rows[i-1][2].strip(),rows[i][2].strip()
    cost=2.53-2.1*(i in votes)-.16*(i in strong)
    cost-=min(1.7,gap/490+quiet/750)
    if re.search(r'[?!…。.]$',word):cost-=2.55 if word.endswith(('?','!')) else 1.6
    elif re.search(r'(요|죠|니다|거든|잖아|거야|구나|까요|겠다|같아|맞아|더라|네요)$',word):cost-=.79
    elif re.search(r'(니까|는데|해서|면|고|지만|처럼|면요)$',word):cost-=.15
    if not re.search(r'[?!…。.]$',word):
        if (word in {'것','거','것만','거랑'} and nextword.startswith('같')) or (word=='수' and nextword.startswith(('있','없'))):
            cost+=4.5
        if re.search(r'(을|를|에서|에|은|이|가|는|적인|던|으신|하신|으로|이랑)$',word) and gap<700:
            cost+=.95
        if word.endswith(('고','에','도')) and nextword.startswith(('있','없')):
            cost+=1.8
        if re.search(r'^(오늘|지금|우선|일단|여기|저기|아까|이제|지금은)$',word):
            cost+=.95
        if (re.search(r'^(때문|거든|같[아요은다지았고은던네]|수$|중에|것$|거예요|때$|거야|거지|거죠|건데|위해)',nextword)
            or word in {'제가','저는','나는','내가','이런','그런','한','할','이렇게','그렇게','어떤','하는','너무','되게','가장','근데','그리고','저희가','그냥','있는','어떻게','진짜','같은','뭔가','오늘은','우리','아주'}
            or re.search(r'(하고있는|이라는|하려고|할수|라는)$',word)):
            cost+=2.05 if gap<550 else .95
        if re.search(r'^(내가|저는|그리고|그래서|그러니까|근데|그러면)$',nextword):cost-=.31
    return cost

def split(data,votes,strong):
    rows=data['rows']
    n=len(rows)
    edge=[None]+[cutcost(data,i,votes,strong) for i in range(1,n+1)]
    dp=[0.]+[math.inf]*n
    prev=[0]*(n+1)
    for i in range(n):
        syll=0
        for j in range(i+1,min(i+32,n)+1):
            span=rows[j-1][1]-rows[i][0]
            syll+=lengths(rows[j-1][2])
            if j>i+1 and (data['stats'][j-2][0]>=1080 or span>6100 or syll>32):break
            duration=span/1000
            # Avoid meaningless flash phrases; allow short natural backchannels.
            price=.56*((syll-12)/11)**2+.52*((duration-2.65)/2.1)**2
            price+=max(0,syll-19)*.16+max(0,duration-4.1)*.62
            price+=max(0,.84-duration)*2.6+max(0,3-syll)*.21
            score=dp[i]+price+edge[j]
            if score<dp[j]:
                dp[j]=score
                prev[j]=i
    result=[]
    while n:
        result.append(n)
        n=prev[n]
    return result[::-1]

def display(data,cuts,new):
    rows=data['rows']
    probs=data['voice']
    total=data['duration']
    cues=[]
    for i,j in zip([0]+cuts,cuts):
        a,b=rows[i][0],rows[j-1][1]
        if not new:
            limit=total if j==len(rows) else rows[j][0]
            b=min(limit,b+max(105,min(390,760-(b-a))))
        else:
            # Brief lead and reading tail. Link short breaths, retain actual silence.
            lead=115
            t=a//32
            if t>3 and max(probs[t-3:t])<20:lead=72
            a=max(0,a-lead)
            tail=290
            t=b//32
            if probs[t:t+5] and max(probs[t:t+5])<20:tail=190
            b=min(total,b+max(tail,min(500,850-(b-a))))
            if cues:
                prev=cues[-1]
                gap,quiet=data['stats'][i-1]
                base=rows[i-1][1]
                if gap<520 or (gap<740 and quiet<245):
                    # Shared boundary, never overlap or reverse word order.
                    meet=base+round(.59*gap)
                    prev[1]=a=meet
                elif prev[1]>a:
                    prev[1]=a
        cues.append([a,b,text(rows,i,j)])
    assert all(0<=a<b<=total and s for a,b,s in cues)
    assert all(x[1]<=y[0] for x,y in zip(cues,cues[1:]))
    assert clean(''.join(x[2] for x in cues))==clean(text(rows,0,len(rows)))
    return cues

def assemble(k):
    data=read(ROOT/'signals'/f'{k}.json')
    rows=data['rows']
    assert rows==read(SRC/f'v30/{k}.json')['words_ms']
    old=original(k,rows)
    votes,strong=ends_llm(k,data)
    new=split(data,votes,strong)
    nocall=split(data,set(),set())
    arms={'timing':(old,True),'segment':(new,False),'no_llm':(nocall,True),'v31':(new,True)}
    results={v:display(data,cuts,t) for v,(cuts,t) in arms.items()}
    cuts={v:c for v,(c,t) in arms.items()}
    return results,dict(cuts=cuts,old=old,votes=sorted(votes),strong=sorted(strong),
                        words=len(rows),matched_votes=len(set(new)&votes))

def run():
    items={}
    sealed=read(SRC/'v30/sealed.json')
    for path,sha in sealed.items():
        assert digest(SRC/path)==sha
    for f in sorted((ROOT/'signals').glob('a??.json')):
        k=f.stem
        results,trace=assemble(k)
        print(k,len(trace['old']),len(trace['votes']),trace['matched_votes'])
        for v,cues in results.items():
            print(v,len(cues),'under500',sum(b-a<500 for a,b,s in cues),'max',max(b-a for a,b,s in cues))
        items[k]=(results,trace)
    if '--dry' in sys.argv:return
    target=ROOT/'predictions'
    target.mkdir(exist_ok=True)
    for k,(results,trace) in items.items():
        audit=target/f'{k}.json'
        if audit.exists():assert read(audit)==trace
        else:save(audit,trace)
        for v,cues in results.items():
            path=target/f'{k}.{v}.srt'
            if not path.exists():
              with path.open('x') as f:
                for n,(a,b,s) in enumerate(cues,1):
                    print(f'{n}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{s}\n',file=f)
            assert [(round(c.start*1000),round(c.end*1000),c.text) for c in read_srt(path)]==[tuple(z) for z in cues]
    files=[Path(__file__),ROOT/'segment31.py']
    for sub in ['signals','votes','predictions']:files+=list((ROOT/sub).glob('*'))
    save(ROOT/'sealed.json',{str(p.relative_to(ROOT)):digest(p) for p in files})

if __name__=='__main__':run()
