from lab310 import *
def eligible(k,wait=True):
    v=read(f'profile-{k}.json')
    sep={e['key']:e for e in read(old39/f'bank/{k}.json')}
    for key,kk,a,b,*_ in samples():
        if k!=kk or key not in v:continue
        z=read(f'moss/{key}.json')
        files=[Path(f'decode/{m}/{key}-{i}.json')for i in (0,1)for m in ('wh','q')]
        if not wait and not all(f.exists()for f in files):continue
        assert not (not all(f.exists()for f in files)), "upstream evidence missing"
        w=[read(f)for f in files]
        prior=sep.get(key)
        tracks=prior['tracks']if prior else [[]for _ in range(2)]
        if not prior and 'extra' in key and (old39/f'extra-asr/q/{key}-0.json').exists():
            tracks=[[read(old39/f'extra-asr/{m}/{key}-{i}.json')for m in ('wh','q')]for i in (0,1)]
        def text(ws):return [coretext(seq,a,b)for seq in ws]
        cur=[w[:2],w[2:]]
        # Align speaker order across separators using acoustic correlation on their intersection.
        source=old39/('additional' if 'extra'in key else 'condition')/key
        corr=[0.,0.]
        if source.with_suffix('.npy').exists():
            l=read(source.with_suffix('.json'))['l']
            x=np.load(f'moss/{key}.npy')[:,(a-z['l'])*16:(b-z['l'])*16]
            y=np.load(source.with_suffix('.npy'))[:,(a-l)*16:(b-l)*16]
            if prior:
                t=zones(k).get(key)
                if t:
                    y=np.load(run/f'wide/{key}.npy')[t['pair'],(a-t['wide'])*16:(b-t['wide'])*16]
            c=np.abs(np.nan_to_num(np.corrcoef(np.vstack([x,y]))[:2,2:]))
            if c.trace()<c[:,::-1].trace():tracks.reverse();c=c[:,::-1]
            corr=[round(float(d),3)for d in c.diagonal()]
        ctx=[[i,s]for i,(l,h,s)in enumerate(original(k))if h>a-1900 and l<b+1900]
        active=[i for i,_ in ctx if overlap(*original(k)[i][:2],a,b)]
        yield dict(k=k,key=key,a=a,b=b,ctx=ctx,active=active,**v[key],corr=corr,
            new=[text(ws)for ws in cur],old=[text(ws)for ws in tracks])
def show(e):
 return [e['key'],e['ctx'],e['active'],[[e['new'][j],e['old'][j]]for j in (0,1)]]
def select(e):
    loc=norm(''.join(t for i,t in e['ctx']))
    for j,track in enumerate(e['new']):
        u,v=map(norm,track)
        for m in SM(None,u,v,autojunk=False).get_matching_blocks():
            if m.size>=2 and u[m.a:m.a+m.size]not in loc:return True
        alt=[norm(t)for t in e['old'][j]]
        for s in [u,v]:
            if any(s[i:i+2] not in loc and sum(s[i:i+2] in t for t in alt)>=2 for i in range(len(s)-1)):return True
    return False
if __name__=='__main__':
 for k in meta:
    d=list(eligible(k))
    write(f'{k}-pairs.json',d)
    print(k,len(d),sum(map(select,d)))
