from fix import *
def save(k,v,rows):
    d=Path('release')/v
    d.mkdir(parents=True,exist_ok=True)
    with (d/f'{k}.srt').open('x',encoding='utf8')as f:
        for j,(a,b,s)in enumerate(rows,1):
            print(j,format_srt_time(a/1000)+' --> '+format_srt_time(b/1000),s,'',sep='\n',file=f)
def linepair(e,t):
    if not e['distinct'] or '\n'in t:return t
    pair=re.split(r'(?<=[?!.])\s+',t)
    if len(pair)!=2 or min(len(norm(v)) for v in pair)<4:return t
    for j in (0,1):
        if not all(tie(norm(pair[z]),v)>=3 for z in (0,1)for v in multi(e,j^z)):continue
        result=[]
        for z,text in enumerate(pair):
            w,q=multi(e,j^z);src=norm(text)
            if w==q and .68<=sim(w,src)<1 and w[:2]==src[:2]and w[-2:]==src[-2:]:
                text=e['new'][j^z][0].strip()+text[len(text.rstrip('.?!')):]
            result.append(text)
        return '\n- '.join(result)
    return t
if __name__=='__main__':
 f=read('lock.json')
 assert all(sha(p)==h for p,h in f['files'].items())
 d={e['key']:e for e in events()}
 for v in ('Safe310','Pair310'):
    logs=[];held=[]
    for k in meta:
        rows=[r.copy()for r in original(k)]
        for r in read('release/Guard310/changes.json'):
            if r['k']!=k:continue
            e=d[r['key']];t=r['after']
            if r['tag']=='answer':
                question=norm(t.split('\n- ')[-1])
                if not any(question in norm(q)for tr in e['old'] for q in tr):
                    held.append(r);continue
                assert question not in context(e)
            rows[r['index']-1][2]=t
            logs.append(r)
        if v=='Pair310':
            for e in d.values():
                if e['k']!=k:continue
                for i in e['active']:
                    before=rows[i][2];after=linepair(e,before)
                    if after!=before:
                        rows[i][2]=after
                        logs.append(dict(k=k,index=i+1,key=e['key'],tag='two lines',before=before,after=after))
        save(k,v,rows)
    print(v,len(logs),[r['after']for r in logs])
    write(f'release/{v}/changes.json',logs)
    write(f'release/{v}/held.json',held)
    f['versions'].append(v)
 f['files'].update({str(p):sha(p)for p in Path('release').rglob('*')if p.is_file()})
 write('protected.json',f)
