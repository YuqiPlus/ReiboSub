from turns import *
def allow(x):
    s,t=map(norm,(x['当前'],x['提议']))
    raw=list(map(norm,x['短窗']+x['混音']))
    complete=sum(t in w for w in raw)
    result=check(x)
    if result==['question']:return 'question'
    diff=[(s[i:j],t[l:r],i,j)for op,i,j,l,r in SequenceMatcher(None,s,t,autojunk=False).get_opcodes()if op!='equal']
    if len(diff)!=1:return None
    u,v,i,j=diff[0]
    if u and not v and u in s[:i] and len(u)>=2 and s[i-1:i]!=u[-1:] and sum(t.replace('것','거')in w.replace('것','거')for w in raw)>=5:return 'echo'
    if result==['echo'] and len(u)==1 and u not in '지않안못':return 'local'
    if not u:
        if i and i<len(s)and complete==6 and v in ['을','를','에','이','가','는','은']:return 'particle'
        if len(v)>=2 and i==len(s)and complete>=4 and all(t in w for w in raw[:2])and v not in norm(x['后'])[:5]:return 'tail'
    if u and v and len(u)==len(v) and len(s)>=5 and complete>=4 and all(t in w for w in raw[:2]):
        if len(u)>1 or (i==0 and not any(s in w for w in raw)and u not in '아어음네'):return 'lexical'
def process38(k):
    original=base(k)
    bank=dict(read(f'packets/{k}.json'));verified=dict(edits(k))
    req={int(j)for f in Path('need').glob(k+'-*')for j,_ in read(f)['fix']}
    options={i:t for i,t,h in proposals(k)if i in req}
    m=induce(k)
    # Don't infer honorific solely by substring of a longer proposed rephrasing.
    for u in list(m):
        if u.endswith(('짱','쨩','씨')) or not m[u].endswith(('짱','쨩')):continue
        if not all(any(p==u and v[:-1]==m[u][:-1] and v[-1:] in ['짱','쨩'] for e in read(f'cast/{k}-{l}.json')for p,v in e['pairs']) for l in (0,1)):del m[u]
    records=[]
    for mode in ['Safe38','Braid38']:
        rows=[]
        for i,(a,b,s)in enumerate(original):
            t=rename(s,m);why='name'
            if t==s and i in options:
                tag=allow(verified[i])
                if tag:t=organise(verified[i],options[i]);why=tag
            if t==s and mode=='Braid38'and i in bank:
                n,t=braid(s,bank[i]);why='braid'
                if n:assert Counter(norm(t))==Counter(norm(s))
            if t!=s:records.append(dict(mode=mode,i=i+1,a=a,b=b,original=s,current=t,reason=why))
            rows.append((a,b,t))
        save(k,mode,rows)
    write(f'release/{k}-review.json',records)
    print(k,Counter(x['reason']for x in records if x['mode']=='Safe38'))
if __name__=='__main__':
 f=read('sealed.json')
 assert all(sha(p)==h for p,h in f['files'].items())
 for k in meta:process38(k)
 f['versions']+=['Safe38','Braid38']
 f['files'].update({str(p):sha(p)for p in list(Path('release').rglob('*'))+list(Path('.').glob('*.py'))if p.is_file()})
 write('safety-seal.json',f)
