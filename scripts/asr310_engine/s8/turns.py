from generate import *
def braid(s,packet):
    words=re.sub(r'\s*\n-\s*',' ',s).split()
    candidates=[]
    for z in packet['两路分轨']:
        for p,q in (z,z[::-1]):
            for j in range(1,len(words)-1):
                for u in range(j+1,len(words)):
                    left,middle,right=[' '.join(w)for w in (words[:j],words[j:u],words[u:])]
                    l,m,r=map(norm,[left,middle,right])
                    if min(len(l),len(m),len(r))<3 or r in m or m in r:continue
                    # A,B,A interleaving: confirm both fragments on A and independent B.
                    anchor=l[-3:]+r[:3]
                    link=sum(anchor in norm(w)for w in p)
                    other=sum(m[:3] in norm(w) or m[-3:]in norm(w)for w in q)
                    if link>=1 and other>=3 and not any(r in norm(w)for w in q):
                        candidates.append((link+other,left+' '+right+'\n- '+middle))
                    # appended B opener found before B's answer
                    if '\n'in s and sum(r in norm(w)and m in norm(w)and norm(w).index(r)<norm(w).index(m)for w in q)>=2 and sum(l[:3]in norm(w)for w in p)>=2:
                        candidates.append((6,left+'\n- '+right+' '+middle))
    return max(candidates,default=(0,s))
if __name__=='__main__':
 for k in meta:
    for i,x in read('packets/'+k+'.json'):
        n,t=braid(x['当前'],x)
        if n:print(k,i,n,x['当前'],t)
