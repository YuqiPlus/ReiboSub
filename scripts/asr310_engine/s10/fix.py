from edits import *
def joints():
 for e in events():
    for j in (0,1):
        a,b=multi(e,j);v,q=multi(e,1-j)
        if a!=b or len(a)<2 or len(v)<3 or not v in q:continue
        for i in e['active']:
            s=original(e['k'])[i][2]
            if '\n'in s:continue
            for m in list(re.finditer(' ',s))[::-1]:
                l,r=s[:m.start()],s[m.end():]
                if norm(r)not in a or len(norm(r))<2:continue
                x,indices,_,_=flatten([[0,0,l]])
                u,w,t=SM(None,x,v,autojunk=False).find_longest_match()
                if t<3 or len(x)-u-t!=1 or len(v)-w-t not in [1,2]:continue
                target=l[:indices[u+t][1]]+v[w+t:]
                yield e,i,s,target+'\n- '+r
def more():
    # When two speakers share a cue, recover words bracketed by matching words
    # if confirmed by a second, original unsplit decode.
    for k in meta:
        packets=dict(read(parent/f'packets/{k}.json'))
        for e in read(f'{k}-pairs.json'):
            if not e['distinct']:continue
            for i in e['active']:
                t=original(k)[i][2]
                d=packets.get(i,{})
                raw=[norm(s)for s in d.get('短窗',[])+d.get('混音',[])]
                for tr in e['new']:
                    x,loc,_,_=flatten([[0,0,t]])
                    w,y=map(norm,tr)
                    for op,a,b,c,h in SM(None,x,w,autojunk=False).get_opcodes():
                        if op!='replace'or not 2<=h-c<=5 or not 2<=b-a<=5 or a<2 or b+2>len(x):continue
                        if x[a-2:a]!=w[c-2:c]or x[b:b+2]!=w[h:h+2]:continue
                        u=w[c:h];s=x[a:b]
                        if not any(u in z for z in raw) or any(s in z for z in raw) or (not u in y and near(u,s)<.3):continue
                        yield e,i,t,t[:loc[a][1]]+u+t[loc[b-1][1]+1:]
def candidates():
    for e,i,j,s,t,n,l,h in answers():
        if not (e['distinct']or n):continue
        # A response whose onset was attached to the previous turn.
        if s.split()[-1]==t.split()[0]:s0=s.rsplit(' ',1)[0]
        else:s0=s
        if not s0:continue
        yield 'answer',e,i,s,s0+'\n- '+t
    for e,i,s,t in joints():yield 'joint',e,i,s,t
    for e,i,s,t in more():yield 'memory',e,i,s,t
    for e,i,j,s,t,u,v,l,r,p in changes():
        if '\n' in s or ' ' in v or len(v)>len(u)+1 or {u,v}=={'거','것'}:continue
        if not l or not r or len(v)!=len(u) or min(l,r)<2:continue
        yield 'local',e,i,s,t
if __name__=='__main__':
 for tag,e,i,s,t in candidates():print(tag,e['key'],t)
