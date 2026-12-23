"""ASR 3.0 experiment. Inputs: PCM, two Whisper decodes and Qwen forced alignment."""
from pathlib import Path
from collections import defaultdict
from bisect import bisect_left, bisect_right
import json, math, re, unicodedata, wave, hashlib
import numpy as np
from video_translate.utils.timecode import format_srt_time

ROOT=Path(__file__).resolve().parent
def key(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())

def chars(rows):
    out=[]
    for i,(a,b,s,p) in enumerate(rows):
        t=key(s)
        for j,c in enumerate(t):
            out.append((c,round(a+(b-a)*(j+.5)/len(t)),i))
    return out

def align(x,y,limit=1300):
    """Maximum-weight, order-preserving matching of local syllables, no reuse."""
    pos=defaultdict(list)
    for j,(c,t,_) in enumerate(y):
        pos[c].append((t,j))
    for l in pos.values(): l.sort()
    tree=[(0,-1)]*(len(y)+1)
    paths=[]
    def best(n):
        v=(0,-1)
        while n:
            v=max(v,tree[n])
            n-=n&-n
        return v
    for i,(c,t,_) in enumerate(x):
        l=pos[c]
        for u,j in sorted(l[bisect_left(l,(t-limit,)):bisect_right(l,(t+limit,len(y)))],
                          key=lambda z:-z[1]):
            val,prev=best(j)
            node=(val+limit-abs(t-u)*.78,len(paths))
            paths.append((i,j,prev))
            n=j+1
            while n<len(tree):
                tree[n]=max(tree[n],node)
                n+=n&-n
    k=best(len(y))[1]
    m={}
    while k>=0:
        i,j,k=paths[k]
        m[i]=j
    return dict(sorted(m.items()))

def span(wordchars):
    spans={}
    for j,(_,_,i) in enumerate(wordchars):
        spans[i]=(spans.get(i,(j,))[0],j+1)
    return spans

def join(rows):
    return ''.join(r[2] for r in rows).strip()

def flat(rows):
    return key(join(rows))

def consensus(base,alt,q):
    a,b,c=map(chars,(base,alt,q))
    ab,bc=align(a,b),align(b,c)
    sa,sb=span(a),span(b)
    anchors=[(-1,-1)]
    for i,(s,e) in sa.items():
        if s not in ab: continue
        j=b[ab[s]][2]
        l,h=sb[j]
        if h-l==e-s and all(ab.get(k)==l+k-s for k in range(s,e)):
            anchors.append((i,j))
    anchors.append((len(base),len(alt)))
    edits=[]
    out=list(base)
    for (i,j),(r,t) in reversed(list(zip(anchors,anchors[1:]))):
        old,new=base[i+1:r],alt[j+1:t]
        if not new or flat(new)==flat(old) or max(len(new),len(old))>11: continue
        if j+1 not in sb or t-1 not in sb: continue
        l,h=sb[j+1][0],sb[t-1][1]
        if not 2<=h-l<=32: continue
        if l not in bc or h-1 not in bc: continue
        left,right=bc[l],bc[h-1]
        if right-left!=h-l-1 or any(bc.get(k)!=left+k-l for k in range(l,h)):continue
        u,v=q[c[left][2]][0],q[c[right][2]][1]
        if v-u<100 or v-u>6500 or max(abs(u-new[0][0]),abs(v-new[-1][1]))>1000:continue
        if sum(z[3] for z in new)/len(new)<.45:continue
        if old:
            if min(z[3] for z in old)>.78 or len(flat(old))>h-l+3: continue
            if u>old[-1][1]+200 or v<old[0][0]-200:continue
        elif (i>=0 and u<base[i][1]-300) or (r<len(base) and v>base[r][0]+300):continue
        if (i>=0 and u<base[i][0]-100) or (r<len(base) and v>base[r][1]+100):continue
        edits.append(dict(start=u,end=v,old=join(old),new=join(new)))
        out[i+1:r]=new
    return out,edits[::-1]

def gaps(rows,alt,q,d):
    """Recover untranscribed islands only when independent audio passes overlap."""
    result,log=[],[]
    for i in range(len(rows)+1):
        left=rows[i-1][1] if i else 0
        right=rows[i][0] if i<len(rows) else d
        if right-left>=1100:
            before,after=flat(rows[max(i-5,0):i]),flat(rows[i:i+5])
            cand=[w for w in alt if left+35<=(w[0]+w[1])/2<=right-35 and w[1]-w[0]<3000]
            while cand and before.endswith(key(cand[0][2])):cand.pop(0)
            while cand and after.startswith(key(cand[-1][2])):cand.pop()
            runs=[]
            for w in cand:
                if not runs or w[0]-runs[-1][-1][1]>850:runs.append([])
                runs[-1].append(w)
            for run in runs:
                if not run:continue
                segment=[w for w in q if left-120<=(w[0]+w[1])/2<=right+120]
                a=chars(run)
                hit=align(a,chars(segment),1100)
                if len(hit)<2:continue
                lo,hi=a[min(hit)][2],a[max(hit)][2]+1
                part=run[lo:hi]
                if len(hit)<len(flat(part))*.55:continue
                if len(hit)<4 and len(hit)<len(a)*.7:continue
                if sum(w[3] for w in part)/len(part)<.39 or part[-1][1]-part[0][0]<100:continue
                if len(part)>3 and len({key(w[2]) for w in part})<=len(part)*.35:continue
                result.extend(part)
                log.append(dict(start=part[0][0],end=part[-1][1],new=join(part),match=len(hit)))
        if i<len(rows):result.append(rows[i])
    return result,log

def retime(rows,q,duration):
    a,b=map(chars,(rows,q))
    m=align(a,b,1650)
    sa,sb=span(a),span(b)
    proposed=[]
    for i,(l,r,s,p) in enumerate(rows):
        conf=.4
        if i in sa:
            j,k=sa[i]
            hits=[u for u in range(j,k) if u in m]
            if hits and len(hits)>=.65*(k-j):
                start,end=hits[0],hits[-1]
                f,g=b[m[start]][2],b[m[end]][2]
                left,right=q[f][0],q[g][1]
                if (right>left and right-left<max(1450,420*(k-j))
                    and (len(hits)>=2 or abs((l+r-left-right)/2)<550
                         or (m.get(j-1)==m[start]-1 and m.get(k)==m[end]+1))):
                    if start==j and m[start]==sb[f][0]: l=left
                    if end==k-1 and m[end]==sb[g][1]-1:r=right
                    conf=2.
        proposed.append((l,r,s,conf))
    # Weighted isotonic projection: even zero-duration words get positive space.
    delta=min(36,duration//(3*len(rows)))
    blocks=[]
    for i,(l,r,s,w) in enumerate(proposed):
        for j,y in enumerate((l,r)):
            blocks.append((y-(i+j)*delta,w,1))
            while len(blocks)>1 and blocks[-2][0]>blocks[-1][0]:
                x,b,n=blocks.pop()
                z,c,h=blocks.pop()
                blocks.append(((x*b+z*c)/(b+c),b+c,n+h))
    v=[min(duration-len(rows)*delta,max(0,round(x))) for x,_,n in blocks for _ in range(n)]
    return [[v[2*i]+i*delta,v[2*i+1]+(i+1)*delta,s] for i,(_,_,s,_) in enumerate(proposed)]

def boundary(x,y,energy):
    a,b,s=x
    gap=y[0]-b
    suffix=key(s)
    if gap>=700: return -9.
    pause=min(3.,gap/130)
    # Check for a short acoustic dip, independent of the word timestamps.
    if b>300 and b//10+30<len(energy):
        w=energy[b//10-26:b//10+26]
        if np.min(w[21:31]) < np.median(w)*.24: pause+=.52
    if re.search(r'[.?!…]$',s.strip()): pause+=2.1
    elif re.search(r'(습니다|니다|요|죠|잖아|거든|네요|는데|까요|더라|거야|맞아|구나|예요|니까|세요|싶다|겠다)$',suffix):
        pause+=1.35
    elif s.endswith(','): pause+=.7
    if not y[2].startswith(" "): pause-=2.5
    if re.search(r'(저는|제가|이게|나는|이거를|저희가|내가|있는|같은|하는|그런|이런|어떤)$',suffix): pause-=1.2
    return 1.65-pause

def group(rows,energy,duration):
    n=len(rows)
    gaps=[boundary(x,y,energy) for x,y in zip(rows,rows[1:])]+[0.]
    dp=[0.]+[math.inf]*n
    prev=[0]*(n+1)
    for i in range(n):
        length=0
        for j in range(i,min(n,i+35)):
            if j>i and gaps[j-1]==-9:break
            length+=len(key(rows[j][2]))
            secs=(rows[j][1]-rows[i][0])/1000.
            if j>i and (secs>5.0 or length>34):break
            cost=(1.35*((length-12)/12)**2+((secs-2.45)/1.95)**2
                  +4*max(0,.86-secs)+gaps[j])
            if dp[i]+cost<dp[j+1]:
                dp[j+1],prev[j+1]=dp[i]+cost,i
    cues=[]
    while n:
        i=prev[n]
        a,b=rows[i][0],rows[n-1][1]
        limit=duration if n==len(rows) else rows[n][0]
        b=min(limit,b+max(105,min(390,760-(b-a))))
        cues.append([a,b,join(rows[i:n])])
        n=i
    return cues[::-1]

def predict(wav):
    k=wav.stem
    with wave.open(str(wav)) as f:
        assert (f.getframerate(),f.getnchannels(),f.getsampwidth())==(16000,1,2)
        pcm=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(float)
    d=len(pcm)//16
    energy=np.mean(pcm[:len(pcm)//160*160].reshape(-1,160)**2,axis=1)
    def load(branch):
        data=json.loads((ROOT/branch/(k+'.json')).read_bytes())
        assert data['duration']==d
        return data['words']
    base=json.loads((ROOT/'v22'/k/'words.json').read_bytes())['words']
    base=[[round(w["start"]*1000),round(w["end"]*1000),w["text"],w.get("probability") or 0.] for w in base]
    alt,q=load('wh'),load('qwen')
    words,edits=consensus(base,alt,q)
    words,additions=gaps(words,alt,q,d)
    aligned=retime(words,q,d) if words else []
    cues=group(aligned,energy,d)
    assert flat(cues)==flat(words)
    assert all(0<=a<b<=d and s.strip() for a,b,s in cues)
    assert all(x[1]<=y[0] for x,y in zip(cues,cues[1:]))
    return cues,dict(edits=edits,additions=additions,words_ms=aligned)

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def run():
    output=ROOT/'v30'
    output.mkdir()
    files=[Path(__file__),ROOT/'recognize.py']
    for wav in sorted((ROOT/'audio').glob('a??.wav')):
        k=wav.stem
        cues,audit=predict(wav)
        srt=output/(k+'.srt')
        with srt.open('x') as f:
            for i,(a,b,s) in enumerate(cues,1):
                print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{s}\n',file=f)
        with (output/(k+'.json')).open('x') as f:
            json.dump(audit,f,ensure_ascii=False,indent=1)
        files.extend([wav,ROOT/'v22'/k/'source.asr2.srt',ROOT/'v22'/k/'words.json',
                      ROOT/'wh'/(k+'.json'),ROOT/'qwen'/(k+'.json'),srt,output/(k+'.json')])
        print(k,len(cues),len(audit['edits']))
    with (output/'sealed.json').open('x') as f:json.dump({str(p.relative_to(ROOT)):digest(p) for p in files},f,indent=2)

if __name__=='__main__':run()
