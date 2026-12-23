from choose import *
from short import extra
def save(k,v,rows):
    d=Path('release')/v
    d.mkdir(parents=True,exist_ok=True)
    with (d/f'{k}.srt').open('x',encoding='utf8')as f:
        for j,(a,b,s)in enumerate(rows,1):
            print(j,format_srt_time(a/1000)+' --> '+format_srt_time(b/1000),s,'',sep='\n',file=f)
def additional():
 for key,j,w,v in extra():
    k=key.split('-')[0]
    words=[read(f'extra-asr/{m}/{key}-{j}.json')for m in ('wh','q')]
    if any(norm(join(seq))!=w for seq in words):continue
    for t in words[0]:
        phrase=norm(t[2]);q=words[1]
        if not phrase:continue
        txt,_,time,_=flatten(q);pos=txt.find(phrase)
        if pos<0:continue
        a=(time[pos][0]+t[0])//2;b=(time[pos+len(phrase)-1][1]+t[1])//2
        rows=baseline(k)
        idx=max(range(len(rows)),key=lambda i:overlap(a,b,*rows[i][:2]))
        if overlap(a,b,*rows[idx][:2])<150:continue
        s=rows[idx][2]
        if phrase in norm(''.join(z[2]for z in rows[max(0,idx-2):idx+3])):continue
        yield dict(k=k,key=key,i=idx,original=s,new=s+'\n- '+t[2].strip(),method='switch',ms=[a,b],stem=j,delta=phrase,safe=False)
def decide(m,p):
    a=p['original'];b=p['new'];d=p['delta'];k=p['k'];i=p['i']
    if p['method']=='switch':return b if m in ['Wide39','Switch39'] else a
    e=next(e for e in read(f'bank/{k}.json')if e['key']==p['key'])
    if m=='Switch39':return a
    if m=='Wide39':return b
    if not p['safe'] and not (p['method']=='extend' and len(d)>=2 and not re.fullmatch('[아어오와우]+',d)and e['distinct']):return a
    if p['method']=='add':
        other=e['tracks'][1-p['stem']]
        q=[w[0][0]for w in other[1::2] if w and norm(join(w))[:3]in norm(a)]
        if m!='Append39' and len(q)>=2 and np.median(q)>p['ms'][0]+100:
            return b.split('\n- ')[1]+'\n- '+a
    else:
        # Require timing support for the inserted part, not just for the shared word.
        hits,l,r=timestamp(e,p['stem'],d)
        if len(hits)<4:return a
        if m=='Tight39' and not overlap(l,r,*baseline(k)[i][:2]):return a
    return b
if __name__=='__main__':
    opts=list(propose())+list(additional());write('choices.json',opts)
    vs=['Tight39','Append39','ASR39','Switch39','Wide39']
    for m in vs:
        log=[]
        for k in meta:
            rows=[r.copy()for r in baseline(k)]
            for p in opts:
                if p['k']!=k:continue
                i=p['i'];t=decide(m,p)
                if t==p['original'] or rows[i][2]!=p['original']:continue
                assert norm(p['original']) in norm(t) or cover(norm(p['original']),norm(t))==1
                assert len(norm(t))==len(norm(p['original']))+len(p['delta'])
                if any(z['k']==k and z['delta']==p['delta'] and abs(z['i']-i)<=2 for z in log):continue
                rows[i][2]=t;log.append(dict(p,new=t))
            save(k,m,rows)
        print(m,len(log),[p['key']for p in log])
        write(f'release/{m}/changes.json',log)
    write('sealed.json',dict(versions=vs,files={str(p):sha(p)for p in Path('.').rglob('*')if p.is_file()},inputs={str(p.relative_to(parent)):sha(p)for p in (parent/'release/Safe38').glob('*.srt')}))
