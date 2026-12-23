from evidence import *
def answers(k):
    rows=baseline(k);x=flatten(rows)[0];off=0
    src=sources(k)
    packets=dict(read(parent/f'packets/{k}.json'))
    for i,(a,b,t) in enumerate(rows):
        s=norm(t);start=off;off+=len(s)
        if not t.endswith('?') or len(s)<2:continue
        p=packets.get(i,{})
        large=[w.cut(start,off)for w in src.values()]
        shifts=[Path(f'answers/{m}/{k}-{i}-{n}.json')for n in (0,1)for m in ('wh','q')]
        if not all(w.exists()for w in shifts):continue
        fresh=[read(w)for w in shifts]
        ev=large+[norm(w)for w in p.get('短窗',['',''])]+[norm(join(w))for w in fresh]
        for r in ('응','네','맞아','맞아요','아니요'):
            if r in s[-2:]or any(norm(t1).startswith(r)for a1,b1,t1 in rows[i+1:i+3]):continue
            def aligned(w):
                return (s[-2:]+r)in w
            hits=[j for j,w in enumerate(ev) if aligned(w)]
            if len(hits)<2:continue
            stems_ok=sum((s[-2:]+r)in norm(v)or norm(v)==r for z in p.get('两路分轨',[])for voice in z for v in voice)
            yield k,i,t,r,hits,stems_ok,ev
def variants(k):
    for i,d in read(parent/f'packets/{k}.json'):
        s=baseline(k)[i][2]
        for src,dst in [('그치','그렇지'),('그쵸','그렇죠'),('맞어','맞아'),('그래여','그래요'),('아뇨','아니요')]:
            if not re.search(r'(?:^|\s)'+src+r'[.?!]*$',s):continue
            voices=[v for z in d['两路分轨']for t in z for v in t]
            mixed=[norm(v)for v in d['混音']]
            if sum(dst in norm(w)for w in voices)>=2 or sum(dst in w for w in mixed)>=2:
                yield k,i,s,s.replace(src,dst)
if __name__=='__main__':
 for k in meta:
    for z in answers(k):print(z[:6])
    for z in variants(k):print('style',z)
