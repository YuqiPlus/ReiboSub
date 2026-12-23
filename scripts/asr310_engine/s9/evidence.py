from restore import *
def timestamp(e,n,s):
 hits=[];spans=[]
 for j,ws in enumerate(e['tracks'][n]):
    x,_,t,_=flatten(ws)
    p=x.find(s)
    if p<0:continue
    a,b=t[p][0],t[p+len(s)-1][1]
    if b>a and overlap(a,b,e['a']-150,e['b']+150):
        hits.append(j);spans.append([a,b])
 if not spans:return [],0,0
 a,b=map(int,np.median(spans,axis=0))
 return hits,a,b
def voiced(e,n):
 m=norm(''.join(t for _,t in context(e,450)))
 return sum(max((z.size for z in SM(None,w,m,autojunk=False).get_matching_blocks()),default=0)>=min(3,len(w))for w in reco(e,n) if len(w)>=2)
def simple(s):
 return s.replace('그쵸','그렇죠').replace('그치','그렇지').replace('맞어','맞아').replace('것같','거같')
def reports():
 return [r for p in sorted(Path('affirm').glob('*'))for r in read(p)['r']if len(r)==6 and r[2]!='skip']
