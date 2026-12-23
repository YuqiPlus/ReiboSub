from lex import *
variants=['Acoustic37','ASR37','Explore37']
def compact(a,b):
    while len(a)>1 and len(b)>1 and a[0]==b[0]:a=a[1:];b=b[1:]
    return short(a,b)
def proposals(k):
    lk=read(k+'.likelihood.json')
    data=read(k+'.jobs.json')
    for i,t in enumerate(data):
        n,c,cat=read(f'votes/{k}-{i}.json')
        if not n or c<80:continue
        ok,conf,bcat=read(f'checks/{k}-{i}.json')
        if not ok or min(c,conf)<85:continue
        op=t['options'][n-1]
        a=t['old'];b=op['y']
        ls=lk.get(str(i),[-99,-99])
        yield dict(case=i,idx=t['idx'],l=t['l'],h=t['h'],a=a,b=b,kind=[cat,bcat],confidence=min(c,conf),score=ls,**{z:op[z] for z in ['hits','sources','ph']})
def decide(t,mem,x,mode):
    a=t['a'];b=t['b'];n=t['hits'];s=len(t['sources']);p=t['ph']
    lo=min(t['score']);hi=max(t['score'])
    cats=set(t['kind'])
    strong=t['confidence']>=90
    entity=bool(cats & {'term','name','title'})
    count=len(mem[a,b]);repeat=count>=2
    nearword=min(len(a),len(b))>=2 and p>=.58
    special=('completion'in t['sources']and cats=={'title'} and repeat and p>=.65)
    if mode!='Acoustic37' and special and strong:return 'title'
    if not b:
        if mode=='Explore37' and n==4 and strong and len(a)<=2:return 'extra'
        return
    if (re.findall('[0-9]+',a)!=re.findall('[0-9]+',b) and not (re.search('[a-z]',b) and repeat)):return
    if re.search(r'(.{2,})\1',a) and len(b)<len(a):return
    if any(a.endswith(c)and not b.endswith(c)for c in ('님','씨','쨩','짱')):return
    if mode=='Explore37' and n>=3 and lo>-3 and strong:return 'majority'
    if cats&{'style','noise','grammar'}:return
    if len(a)==1 or len(b)==1:
        if mode=='Explore37' and n>=2 and lo>=-.5 and hi>=1.5:return 'short'
        return
    if len(b)<len(a)-1:
        if n==4 and b in a and lo>5:return 'echo'
        if mode!='Explore37':return
    if a.startswith(b)and len(b)<len(a)and not (lo>=5 and n==4 and len(a)-len(b)>=2):return
    if n>=3 and lo>=-2 and strong and (nearword or hi>4 or repeat):return 'channels'
    if n>=2 and lo>-.25 and hi>=.7 and strong and (nearword or lo>4):return 'acoustic'
    if mode=='Acoustic37':return
    if re.search('[a-z]',b) and re.search('[0-9]',a) and repeat and strong and min(len(a),len(b))>=2:return 'symbol'
    if not strong or lo<-7:return
    if 'name' in cats and s<2 and n<2 and not x.count(b) and mode!='Explore37':return
    if nearword and (s>=2 or repeat or (x.count(b)>=2 and n>=1)) and (lo>=-3.5 or s>=2 and n and hi>-4 or repeat and entity and hi>=0):
        if len(a)>=5 and compact(a,b)[0]==compact(a,b)[1]:return
        return 'memory'
    if mode=='Explore37' and ((nearword and lo>=-2)or (hi>=1 and lo>-.5 and n>=1)or (s>=2 and p>=.49)):return 'context'
def plan(k,mode):
    ps=list(proposals(k)); mem=defaultdict(set)
    r=base(k);x=flatten(r)[0]
    for t in ps:mem[t['a'],t['b']].add(t['idx'])
    taken=set();keep=[]
    for t in ps:
        t['why']=decide(t,mem,x,mode)
        t['priority']=t['hits']+len(t['sources'])*1.25+t['ph']+min(3,len(mem[t['a'],t['b']]))+.1*max(-5,min(t['score']))+10*(t['why']=='title')
    for t in sorted(ps,key=lambda z:-z['priority']):
        if not t['why']:continue
        sel={(t['idx'],p)for p in range(t['l'],t['h'])}
        if sel & taken:continue
        taken.update(sel);keep.append(t)
    return sorted(keep,key=lambda t:(t['idx'],-t['l']))
if __name__=='__main__':
 for k in meta:
    print(k,[len(plan(k,m))for m in variants])
    print(' '.join(a+'→'+b for a,b in Counter((t['a'],t['b'])for t in plan(k,'ASR37'))))
