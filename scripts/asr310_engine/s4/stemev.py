from judge import *
from difflib import SequenceMatcher
def alltracks(k):
    for key,ch,a,b,l,r in read('zones.json'):
        if ch!=k:continue
        info=read(f'stems/{key}.json')
        if not info['usable']:continue
        if not Path(f'decode/wh/{key}.json').exists():continue
        for j,(w,q)in enumerate(zip(read(f'decode/wh/{key}.json'),read(f'decode/q/{key}.json'))):
            yield key,j,a,b,l,r,w,q,info
def normwords(w):return f.key(''.join(s[2]for s in w))
def stem_additions(k):
    rows=base(k);orig=sources(k)
    seen=set()
    for key,j,a,b,l,r,w,q,info in alltracks(k):
        if not w or not q:continue
        cw,cq=f.chars(w),f.chars(q)
        v,u=normwords(w),normwords(q)
        mix=context(rows,l-300,r+300)
        mixkey=f.key(mix)
        for i,h,n in SequenceMatcher(None,v,u,autojunk=False).get_matching_blocks():
            if n<2:continue
            seg=v[i:i+n]
            if seg in mixkey:continue
            if seg in seen and len(seg)>16:continue
            ww=w[cw[i][2]:cw[i+n-1][2]+1]
            qq=q[cq[h][2]:cq[h+n-1][2]+1]
            t0,t1=l+qq[0][0],l+qq[-1][1]
            if t0>b+250 or t1<a-250:continue
            prev=text(cells(rows))
            raw=[raw_text(x,l-300,r+300)for x in orig]
            yield dict(key=key,sp=j,a=a,b=b,l=l,r=r,t0=t0,t1=t1,w=''.join(z[2]for z in w).strip(),q=' '.join(z[2]for z in q),part=seg,conf=round(sum(s[3]for s in ww)/len(ww),2),mix=mix,raw=raw,ratio=round(info['ratio'],2),rho=round(info['rho'],2),full=seg in [u,v],whole=seg==normwords(ww),draft=f.key(context(base(k,'ASR32'),l-300,r+300)),surface=''.join(z[2]for z in ww).strip())
            seen.add(seg)
if __name__=='__main__':
    for k in read('validation.json'):
        seq=list(stem_additions(k))
        print(k,len(seq))
        for e in seq[:12]:print(e['key'],e['part'],e['conf'],e['whole'],e['mix'][:50],e['w'],e['q'])
