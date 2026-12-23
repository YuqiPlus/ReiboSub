from detect import *
def cover(x,y):
 return sum(t.size for t in SM(None,x,y,autojunk=False).get_matching_blocks())/max(1,len(x))
def parts(k,rows):
 found={}
 for key,n,z,ev in stems(k):
    texts=[''.join(w[2]for w in ws).strip()for ws in ev]
    ans=list(map(norm,texts))
    local=''.join(norm(t)for a,b,t in rows if a<z['b']+1650 and b>z['a']-1650)
    for ix in (0,2,1,3):
        txt=ans[ix]
        matching=SM(None,txt,local,autojunk=False).get_matching_blocks()
        # isolate unexplained spans also inside a stem that starts with the dominant voice
        ranges=[(0,len(txt))]
        a=0
        for m in matching:
            if m.size>=3 or m.size==0:
                if a<m.a:ranges.append((a,m.a))
                a=m.a+m.size
        for a,b in set(ranges):
            alt=txt[a:b]
            if not 2<=len(alt)<=19 or alt in local or cover(alt,local)>.65 or re.search(r'(.{1,4})\1\1',alt):continue
            if re.fullmatch('[음하으어아오와웃흐헐네예응]+',alt):continue
            e=[j for j,s in enumerate(ans)if alt in s]
            support=[j for j,s in enumerate(ans)if j in e or cover(alt,s)>=.6]
            if len(support)<2 or (len(e)<2 and (len(alt)<4 or len(support)<3)):continue
            if not any(j in support for j in (0,2)):continue
            if not (any(j<2 for j in support)and any(j>=2 for j in support)):continue
            w=ev[ix];_,loc,times,_=flatten(w)
            t0=times[a][0];t1=times[b-1][1]
            if t0>z['b'] or t1<z['a']or t1-t0<130:continue
            target=max(range(len(rows)),key=lambda i:min(rows[i][1],t1)-max(rows[i][0],t0))
            if min(rows[target][1],t1)-max(rows[target][0],t0)<80 or '\n'in rows[target][2]:continue
            weight=len(e)*1.25+len(support)+int(z['distinct'])*.45+min(.8,len(alt)*.1)
            item=dict(cue=target,key=key,stem=n,tracks=texts,s=alt,exact=e,like=support,distinct=z['distinct'],weight=weight,center=(t0+t1)//2)
            if weight>found.get((key,n),{}).get('weight',0):found[key,n]=item
 return list(found.values())
if __name__=='__main__':
 for k in meta:
    p=parts(k,sub(k));print(k,len(p),' '.join(o['s']for o in p[:30]))
