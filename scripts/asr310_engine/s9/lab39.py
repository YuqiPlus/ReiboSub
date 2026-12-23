from prep import *
sys.path.insert(0,str(parent.resolve()))
from lab38 import *
lock=read(parent/'safety-seal.json')
@lru_cache(None)
def baseline(k):
    p=f'release/Safe38/{k}.srt'
    assert k in meta and sha(parent/p)==lock['files'][p]
    return [[round(c.start*1000),round(c.end*1000),c.text] for c in read_srt(parent/p)]
def join(w):
    return ''.join(t[2]for t in w).strip()
def clean(w):
    return re.sub(r'(.{1,6})\1{2,}',r'\1\1',join(w))[:52]
def align(k):
    extracts=defaultdict(list)
    for key,n,z,ev in stems(k):extracts[key].append(ev)
    for key,kk,a,b,_,_ in read(run/'zones.json'):
        if k!=kk:continue
        z=zones(k).get(key,{})
        d=read('condition/'+key+'.json');c=Path('condition/'+key+'.npy')
        tracks=extracts.get(key,[[[]for _ in range(4)]for _ in range(2)])
        if not z and not c.exists():continue
        scores=[0.,0.];perm=[0,1]
        if c.exists()and z:
            x=np.load(c)[:,(a-d['l'])*16:(b-d['l'])*16]
            y=np.load(run/f'wide/{key}.npy')[z['pair'],(a-z['wide'])*16:(b-z['wide'])*16]
            co=np.nan_to_num(np.abs(np.corrcoef(np.vstack((x,y)))[:2,2:]))
            if np.trace(co[:,::-1])>np.trace(co):perm.reverse()
            scores=[round(float(co[p,i]),3)for i,p in enumerate(perm)]
        for j,p in enumerate(perm):
            for m in ('wh','q'):
                w=read(f'decode/{m}/{key}-{p}.json')if c.exists()else []
                tracks[j].append([t for t in w if a-350<=(t[0]+t[1])/2<=b+350])
        yield dict(k=k,key=key,a=a,b=b,strength=scores,distinct=z.get('distinct',False),cued=d['cued'],tracks=tracks)
def context(e,pad=1900):
 return [(i,t)for i,(a,b,t)in enumerate(baseline(e['k']))if b>e['a']-pad and a<e['b']+pad]
def brief(e):
 return [e['key'],context(e),[[clean(w)for w in track]for track in e['tracks']]]
def cover(s,t):
 return sum(b.size for b in SM(None,s,t,autojunk=False).get_matching_blocks())/max(1,len(s))
