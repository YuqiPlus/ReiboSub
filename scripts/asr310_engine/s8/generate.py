from fusion import *
def check(x):
    a,b=map(norm,[x['当前'],x['提议']])
    raw=list(map(norm,x['短窗']+x['混音']))
    if len(a)<5 or sim(a,b)<.68:return False
    tags=[]
    for op,i,j,l,r in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if op=='equal':continue
        s=a[i:j];t=b[l:r]
        if not s:
            if len(t)<3 or i==0 or i!=len(a)or not x['提议'].endswith('?'):return False
            if t in norm(x['后'])[:len(t)+4]:return False
            if not any(sum(t[-2:] in norm(u)for u in tr)>=3 for z in x['两路分轨'] for tr in z):return False
            tags.append('question')
        elif not t:
            if i==0 or j==len(a):return False
            if len(s)>1 and s not in a[:i]:return False
            if sum((a[i-1]+a[j])in w for w in raw)<3 and sum(b in w for w in raw)<3:return False
            tags.append('echo')
        else:
            if len(s)==len(t)==1 and (s in '을를에의이가는은아어' or t in '을를에의이가는은아어'):return False
            if len(s)==len(t)==1 and i==0 and not any(b in w for w in raw[:2]):return False
            if any(a in w for w in raw[:2]):return False
            if not all(b in w for w in raw[:2]) or sum(b in w for w in raw)<4:return False
            tags.append('lexical')
    return tags
def organise(x,t):
    # In overlapping interviews put the completed question before the answering turn.
    if not t.endswith('?'):return t
    for z in x['两路分轨']:
        for p,q in (z,z[::-1]):
            for mat in re.finditer(r' +',t):
                a,b=t[:mat.start()],t[mat.end():]
                if min(len(norm(a)),len(norm(b)))<4 or not norm(a).endswith(('냐면','라면','인데','하자면')):continue
                if sum(norm(a)[-4:] in norm(w) for w in p)>=2 and sum(norm(b)[:3]in norm(w) and norm(b)[-2:]in norm(w) for w in q)>=2:
                    return b+'\n- '+a
    return t
def save(k,v,rows):
    d=Path('release')/v
    d.mkdir(parents=True,exist_ok=True)
    with (d/f'{k}.srt').open('x',encoding='utf8')as f:
        for j,(a,b,s)in enumerate(rows,1):
            print(j,format_srt_time(a/1000)+' --> '+format_srt_time(b/1000),s,'',sep='\n',file=f)
def generate(k,vs):
    data=dict(edits(k));rej={int(j) for f in Path('need').glob(k+'-*')for j,_ in read(f)['fix']}
    m=induce(k)
    opts={i:(t,h)for i,t,h in proposals(k)}
    out={}
    for v in vs:
        rows=[];why=[]
        for i,(a,b,s)in enumerate(base(k)):
            t=rename(s,m);tag='nickname'
            if t!=s and v=='Conserve38':t=t.replace('쨩','짱')if '쨩'not in s else t
            if t==s and i in opts and v!='Nick38':
                y,h=opts[i]
                vote=check(data[i])if i in rej else False
                if vote:
                    tag=vote;t=organise(data[i],y) if v!='Order38' else y
                elif v=='Wide38'and h and i in rej:
                    tag='wide';t=y
            if t!=s:why.append([i,s,t,tag])
            rows.append([a,b,t])
        save(k,v,rows);out[v]=why
    print(k,[(i,t,g)for i,s,t,g in out['Guard38']if g!='nickname'])
    write(f'release/{k}.json',dict(forms=m,edits=out))
if __name__=='__main__':
 vs=['Nick38','Conserve38','Order38','Guard38','Wide38']
 for k in meta:generate(k,vs)
 write('sealed.json',dict(versions=vs,inputs=protected,files={str(p):sha(p)for p in Path('.').rglob('*')if p.is_file()}))
