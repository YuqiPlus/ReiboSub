from prepare import *
from distance import fast
import fusion as f
from video_translate.subtitle.srt import read_srt
import numpy as np,re
from collections import Counter
def get(k):
    raw=read(A/'v22'/k/'words.json')['words']
    x=[[round(w['start']*1000),round(w['end']*1000),w['text'],w.get('probability')or 0.]for w in raw]
    words=[w for z in read_srt(Path('predictions/ASR22')/(k+'.srt')) for w in z.text.split() if f.key(w)]
    t=f.key(''.join(words))
    diff=fast(f.flat(x),t)
    idx=[i for op,i,j in diff if op=='=']
    assert len(idx)==len(t)
    ptr=0;rows=[]
    spans=f.chars(x)
    for s in words:
        n=len(f.key(s));ii=[spans[i][2] for i in idx[ptr:ptr+n]]
        rows.append([x[ii[0]][0],x[ii[-1]][1],' '+s,min(x[i][3]for i in ii)])
        ptr+=n
    assert ptr==len(t)
    return [rows]+[read(A/v/(k+'.json'))['words']for v in ['wh','qwen']]
def substring(z,c,l,r):
    if l==r:return ''
    bits=[]
    for i in range(l,r):
        if i>l and c[i][2]!=c[i-1][2]:bits.append(' ')
        bits.append(c[i][0])
    return ''.join(bits)
def cand(k):
    base,wh,q=get(k)
    ov=np.load(f'overlap/{k}.npy')
    vd=np.array(read(C/'speech'/(k+'.json')))
    a,b,c=map(f.chars,(base,wh,q))
    ab,ac=f.align(a,b,1550),f.align(a,c,1550)
    spans=f.span(a)
    anchors=[(-1,0,0)]
    for i,(l,r) in spans.items():
        if all(l in m and all(m.get(j)==m[l]+j-l for j in range(l,r))for m in (ab,ac)):
            anchors.append((i,ab[l]+r-l,ac[l]+r-l))
    anchors.append((len(base),len(b),len(c)))
    events=[]
    for (i,j,t),(h,u,v) in zip(anchors,anchors[1:]):
        l=i+1;r=h
        m=0 if h==len(base)else len(f.key(base[h][2]))
        opts=[f.join(base[l:r]),substring(wh,b,j,u-m),substring(q,c,t,v-m)]
        keys=list(map(f.key,opts))
        if len(set(keys))==1:continue
        times=[];p=[]
        for orig,ch,x,y in [(base,a,spans[l][0]if l<len(base)else len(a),spans[r][0]if r<len(base)else len(a)),(wh,b,j,u-m),(q,c,t,v-m)]:
            if x==y:times.append(None);p.append(0);continue
            w=orig[ch[x][2]:ch[y-1][2]+1]
            times.append([w[0][0],w[-1][1]])
            p.append(round(100*sum(o[3]for o in w)/len(w)))
        seg=[x for x in times if x]
        start=max(0,min(z[0]for z in seg))
        end=max(start+10,max(z[1]for z in seg))
        d=slice(start//10,(end+9)//10)
        overlap=int(sum(ov[d]>.45)*10);speech=int(sum(vd[d]>=45)*10)
        events.append(dict(id=len(events),i=l,j=r,opts=opts,p=p[:2],times=times,start=start,end=end,ov=overlap,voice=speech,
            pre=f.join(base[max(l-10,0):l]),post=f.join(base[r:r+10])))
    return events
if __name__=='__main__':
    Path('candidates').mkdir(exist_ok=True)
    for k in read(Path('validation.json')):
        e=cand(k)
        print(k,len(e),Counter(('sub' if a else 'add')+('2' if f.key(b)==f.key(c)else '1'if f.key(a)in(f.key(b),f.key(c))else '3')for a,b,c in [z['opts']for z in e]))
        dest=Path(f'candidates/{k}.json')
        if not dest.exists():
            with dest.open('x')as h:json.dump(e,h,ensure_ascii=False)
        assert e==read(dest)
