from core import *
def compact(x,i,j,s):
 while i<j and s and s[0]==x[i]:i+=1;s=s[1:]
 while i<j and s and s[-1]==x[j-1]:j-=1;s=s[:-1]
 return i,j,s
def mix(k):
 rows,x,loc,times,bounds,src,spans=candidates(k)
 proposals={}
 for i,j in sorted(spans):
    if j-i>18:continue
    old=x[i:j]
    values={v:p.cut(i,j)for v,p in src.items()}
    for text in sorted(set(values.values())-{old}):
        if len(text)>22:continue
        l,h,s=compact(x,i,j,text);b=x[l:h]
        if l<h and loc[l][0]!=loc[h-1][0]:continue
        if not s and not (len(b)>1 and (x[:l].endswith(b)or x[h:].startswith(b)or b in x[max(0,l-8):l])):continue
        if s and len(b)>len(s)+1:continue
        if re.fullmatch(r'[음아에으오하어와네예응휴우흐엉잉악앗]+',s):continue
        if s and not b and (s in x[max(0,l-13):l]or s in x[h:h+13]):continue
        if s and re.search(r'(.{1,4})\1\1',s):continue
        args=[v for v in 'WwQq'if values[v]==text]
        if not args:continue
        t0=times[max(l-1,0)][0] if not b else times[l][0]
        t1=times[min(h,len(x)-1)][1] if not b else times[h-1][1]
        def relevant(v):
            p=src[v];u,w=p.interval(i,j)
            if u==w:return True
            return p.times[u][0]<t1+850 and p.times[w-1][1]>t0-850
        if not all(relevant(v)for v in args):continue
        exact=len(args)
        like=[v for v in 'WwQq' if v in args or sim(text,values[v])>=.52 and sim(text,values[v])>sim(old,values[v])+.1 and relevant(v)]
        against=sum(values[v]==old for v in 'WwQq')
        size=len(s)-len(b)
        long=size>=2 and len(like)>=2
        cross=len(set(v.upper() for v in args))>1
        if not (long or exact>=3 or (exact>=2 and (not against or (cross and size>0))) or (not b and len(s)>=4 and against==0)):continue
        if not s and exact<3:continue
        if size<2 and len(s)<=1 and exact<3 and not (size==1 and cross):continue
        if size>=2 and exact==1 and len(like)<3 and not (len(s)>=4 and (not against or len({v.upper()for v in like})>=2)):continue
        if s and not b and len(s)==1 and s in '아오음응어네예와':continue
        # Use timed source intervals to assign additions at a cue boundary.
        time=[]
        for v in args:
            p=src[v];u,w=p.interval(i,j);u+=l-i;w-=j-h
            if w>u:time.append((p.times[u][0]+p.times[w-1][1])/2)
        center=int(np.median(time))if time else (t0+t1)//2
        before=loc[max(0,l-1)][0];after=loc[min(l,len(loc)-1)][0]
        row=after if b or before==after else min([before,after],key=lambda m:max(0,rows[m][0]-center,center-rows[m][1]))
        if not b and not rows[row][0]-440<=center<=rows[row][1]+440:continue
        obj=dict(cue=row,l=l,h=h,b=b,s=s,exact=args,like=like,against=against,center=center)
        weight=(len(like)+exact+int(len({v.upper()for v in like})>1)*2-2*against+min(4,size)+.05*len(b))
        key=(l,h,s)
        if key not in proposals or proposals[key]['weight']<weight:
            proposals[key]=dict(obj,weight=weight)
 return rows,x,loc,src,list(proposals.values())
if __name__=='__main__':
 for k in sys.argv[1:]or meta:
    rows,x,loc,src,ps=mix(k)
    print(k,len(ps),len(set(p['cue']for p in ps)))
    print(' '.join(p['b']+'→'+p['s']for p in ps[:25]))
