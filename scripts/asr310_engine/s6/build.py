from choose import *
def decide(j,v,c,broad):
    # Two complementary endings of the same missed clause: use independent contextual reading.
    if j['type']=='mix' and v['pick']>=0 and c['pick']>=0 and v['pick']!=c['pick']:
        a,b=[j['ops'][r['pick']]for r in (v,c)]
        if not a['b'] and not b['b'] and a['l']==b['l'] and a['s'][:3]==b['s'][:3] and min(len(a['s']),len(b['s']))>=4 and len(b['like'])>=3 and c['p']>=90:
            return b,'use'
    if v['pick']==c['pick']==-1:return None,'keep'
    t=j['ops'][v['pick'] if v['pick']>=0 else c['pick']]
    return t,admit(j,v,c,broad)
def render(t,v,c,src):
    s=t['s']
    if not s:return ''
    opts=[]
    for z in [v,c]:
        a=z.get('text') or ''
        if norm(a)==s and re.fullmatch(r"[가-힣 A-Za-z0-9?!.,]+",a):opts.append(a)
    if 'stem'in t:
        opts+=[x for x in t['tracks'] if norm(x)==s]
    else:
        for m in ['W','w']:
            p=src[m]
            a,b=p.interval(t['l'],t['h'])
            i=p.y.find(s,max(0,a-3),b+3)
            if i>=0:opts.append(p.render(i,i+len(s)))
    ans=max([s]+opts,key=lambda x:x.count(" ")*2+int('?'in x)).strip()
    assert norm(ans)==s
    return ans
def splice(t,a,loc,row):
    i,j=t['l'],t['h'];m=t['cue']
    l=loc[i][1] if i<len(loc) and loc[i][0]==m else len(row)
    h=loc[j-1][1]+1 if i!=j else l
    assert norm(row[l:h])==t['b']
    left,right=row[:l],row[h:]
    if not a:return re.sub(' +',' ',left+right).strip()
    if not t['b']:
        return ' '.join(w for w in (left.rstrip(),a,right.lstrip())if w)
    return (left+a+right).strip()
def build(k):
    rows,x,loc,src,_=mix(k)
    for name in ['ASR36','Wide36']:
        out=[r[:] for r in rows]; audit=[];used=set()
        for i,j in enumerate(read(k+'.cases.json')):
            v=read(f'votes/{k}-{i}.json')
            path=Path(f'checks/{k}-{i}.json')
            if not path.exists():
                assert v['pick']==-1
                continue
            c=read(path)
            t,why=decide(j,v,c,name=='Wide36')
            if why!='use':continue
            m=t['cue'];row=rows[m][2]
            if m in used:continue
            a=render(t,v,c,src)
            if j['type']=='split':
                # If the stem contains the preceding turn ending, continue that speaker first.
                prior=norm(rows[m-1][2]) if m else ''
                prefixes=[norm(w).split(t['s'])[0] for w in t['tracks']if t['s'] in norm(w)]
                lead=any(len(w)>=3 and prior.endswith(w) for w in prefixes)
                after=a+'\n- '+row if lead else row+'\n- '+a
                assert norm(row) in norm(after)
            else:
                after=splice(t,a,loc,row)
                if not norm(after):continue
                if not t['s'] and len(t['b'])>=2 and t['b'] not in norm(after) and name=='ASR36':continue
            assert len(norm(after))-len(norm(row))==len(t['s'])-len(t.get('b',''))
            used.add(m)
            out[m][2]=after
            audit.append(dict(case=i,cue=m+1,start=rows[m][0],end=rows[m][1],old=row,new=after,kind=j['type'],evidence=t))
        yield name,out,audit
if __name__=='__main__':
    manifest={}
    for k in meta:
        for name,out,audit in build(k):
            print(k,name,len(audit),len(out))
            p=Path('predictions')/name/(k+'.srt')
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('x')as f:
                for i,(l,h,s)in enumerate(out,1):
                    print(f'{i}\n{format_srt_time(l/1000)} --> {format_srt_time(h/1000)}\n{s}\n',file=f)
            write(p.with_suffix('.json'),audit)
            parsed=[[round(t.start*1000),round(t.end*1000),t.text]for t in read_srt(p)]
            assert parsed==out and [r[:2]for r in out]==[r[:2]for r in sub(k)]
            manifest[str(p)]=sha(p)
    write('freeze.json',dict(files=manifest,validation=sha(run/'validation.json'),pipeline={str(p):sha(p)for p in Path('.').rglob('*') if p.is_file()}))
