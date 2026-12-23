from lex import *
def make(k):
 r,d,off=get(k);x,loc,times,bounds=flatten(r)
 pool=spans(k)
 for v,p in d.items():
    for i,j,a,b in p.blocks:
        if i==j or loc[i][0]!=loc[j-1][0]or j-i>9:continue
        y=p.y[a:b]
        if len(y)>10:continue
        opts=[p.cut(i,j) for p in d.values()]
        amt=opts.count(y);old=x[i:j]
        if amt<2:continue
        if not y:
            if amt>=3 and (j-i<=2 or x[:i].endswith(old)or x[j:].startswith(old)) and i in bounds and j in bounds:pool[i,j,y].add('drop')
        elif (amt>=3 or amt==2 and opts.count(old)==0 and len(y)>=2)and re.fullmatch('[가-힣a-z0-9]+',y)and abs(len(old)-len(y))<=2:
            pool[i,j,y].add('asr')
 # Evaluate each occurrence using local word evidence. Limit high-risk propagation.
 collect=defaultdict(list)
 for (i,j,y),ss in pool.items():
    a=x[i:j];m=loc[i][0];ph=near(a,y)
    alt=[clean(p.cut(i,j))for p in d.values()]
    z=alt.count(y)
    if 'completion'in ss and (ph<.6 or abs(len(a)-len(y))>1):continue
    if y and ph<.4 and not z and not re.search('[a-z]',y):continue
    if x.count(a)>=7 and z<2 and len(ss)<2:continue
    if x.count(a)>=4 and not z and 'completion' not in ss and len(ss)<2 and not x.count(y):continue
    if a in y and y.count(a)>=2:continue
    if y and len(a)>len(y)+1 and z<2:continue
    if not z and len(a)==1:continue
    if i not in bounds and len(a)<=2 and z<2:continue
    if a[-1:]in '님씨짱쨩'and y and y[-1:]not in '님씨짱쨩':continue
    collect[i,j].append(dict(y=y,sources=sorted(ss),hits=z,ph=round(ph,3)))
 out=[]
 for (i,j),options in sorted(collect.items()):
    n=loc[i][0]
    opts=sorted(options,key=lambda t:(-len(t['sources']),-t['hits'],-t['ph'],t['y']))[:5]
    local=[clean(p.cut(max(0,i-5),min(len(x),j+5)))for p in d.values()]
    m=8 if any('completion'in op['sources'] for op in opts)else 2
    cue=r[n][2];l=loc[i][1];h=loc[j-1][1]+1
    context=' / '.join(t for _,_,t in r[max(0,n-m):n]+[[0,0,cue[:l]+'【'+cue[l:h]+'】'+cue[h:]]]+r[n+1:n+3])
    msg=dict(前后文=context,语音=local,备选=[t['y']or'(删)'for t in opts])
    out.append(dict(idx=n,l=l,h=h,old=x[i:j],options=opts,msg=msg))
 return out
if __name__=='__main__':
 for k in meta:
    data=make(k);write(f'{k}.jobs.json',data);print(k,len(data))
