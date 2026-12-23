from fix import *
def save(k,v,rows):
    d=Path('release')/v
    d.mkdir(parents=True,exist_ok=True)
    with (d/f'{k}.srt').open('x',encoding='utf8')as f:
        for j,(a,b,s)in enumerate(rows,1):
            print(j,format_srt_time(a/1000)+' --> '+format_srt_time(b/1000),s,'',sep='\n',file=f)

def run_all():
 votes=[{int(i):int(v)for p in Path('confirm').glob(f'{n}-*')for i,v,r in read(p)['votes']}for n in (0,1)]
 variants=['Acoustic','LLM','TwoTracks','Guard310','Lexical','Wide']
 assertions=list(candidates())
 for m in variants:
    journal=[]
    for k in meta:
        rows=[v.copy() for v in original(k)]
        for idx,(tag,e,i,s,t)in enumerate(assertions):
            if e['k']!=k:continue
            n=sum(v.get(idx,0)for v in votes)
            if tag=='answer':
                accept=e['distinct'] if m=='Acoustic'else n==2 if m=='LLM'else e['distinct'] or n==2
            elif tag=='joint':accept=m!='LLM' or n==2
            elif tag=='memory':accept=m in ['Guard310','Lexical','Wide'] and n>=1
            else:accept=(m=='Lexical'and n==2)or m=='Wide'or (m=='LLM'and n==2)
            if not accept:continue
            assert rows[i][2]==s
            journal.append(dict(k=k,index=i+1,ms=rows[i][:2],key=e['key'],tag=tag,votes=n,distinct=e['distinct'],before=s,after=t,heard=e['new']))
            rows[i][2]=t
        save(k,m,rows)
    print(m,[p['key'] for p in journal])
    write(f'release/{m}/changes.json',journal)
 write('lock.json',dict(versions=variants,inputs={str(p.relative_to(old39)):sha(p)for p in (old39/'release/Standard39').glob('*.srt')},files={str(p):sha(p) for p in Path('.').rglob('*')if p.is_file()and 'libs'not in p.parts}))
if __name__=='__main__':run_all()
