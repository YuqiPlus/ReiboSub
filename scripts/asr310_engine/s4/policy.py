from evidence import *
def agree(v):
    x,y=v
    if min(x[1],y[1])>=78 and f.key(x[0])==f.key(y[0]):return f.key(x[0])
    return None
def actions(k,sep):
    assists={e['id']:(e,votes(k,'assist',i))for i,e in enumerate(read(f'assist/{k}.json'))} if sep else {}
    overlap=np.load(f'overlap/{k}.npy')
    for e in read(f'dual/{k}.json'):
        v=votes(k,'dual',e['id']);chosen=agree(v);via=False
        a,b,c=map(f.key,e['opts'])
        left,right=map(f.key,(e['pre'],e['post']))
        raw=list(map(f.key,e['raw']))
        if sep and e['id']in assists:
            ev,sv=assists[e['id']]
            y=agree(sv)
            if y and y!=a and y!=chosen and any(y in f.key(t)for st in ev['stems']for t in st[2:]) and any(f.key(z[0])==y for z in v):
                via=True;chosen=y
        if chosen in (a,None)or e['i']!=e['j']or max(len(chosen),len(a))>13:continue
        if a!=b:continue # don't undo independently accepted 3.3 repairs
        if chosen!=c:continue
        if any(len(x)>0 and x.isdigit() for x in [a,c]):continue
        def support(x,n=2):
            return sum(any((left[-h:]if h else '')+x+right[:n-h] in t for h in range(n+1))for t in raw)
        if not c:
            if sum(overlap[e['start']//10:e['end']//10]>.5)>=15 or (len(a)>=2 and a.endswith(('은','는','이','가')) and a[:2]!=right[:2]):continue
            if len(a)>5 or support('')<2 or support(a):continue
            if not(left.endswith(a)or right.startswith(a))and len(a)<2:continue
        elif not a:
            if len(c)>1 and (c in left[-13:] or c in right[:13]):continue
            if len(c)>3 and any(c[:n]==left[-n:] or c[-n:]==right[:n] for n in range(3,len(c))):continue
            if via:
                if len(c)<2 and not support(c,1):continue
            elif not support(c,1) or not all(c in t for t in raw):continue
            if len(c)==1 and support(c,2)<2 and not via:continue
        else:
            if (a[:1]!=c[:1] and left.endswith(c[0])) or (a[-1:]!=c[-1:] and right.startswith(c[-1])):continue
            if not all(c in t for t in raw)or not support(c,1):continue
            if len(c)>len(a)+2 or support(a,2)>support(c,2):continue
            if min(len(c),len(a))==1 and support(c,2)==0:continue
        yield dict(e,via=via)
def place(rows,chars,m,other,e):
    l,r=e['l'],e['r']
    q=chars
    # preserve original spaces around inserted particles using source-side word boundaries
    i,x,_=q[min(l,len(q)-1)]
    end=q[r-1][1]+1 if r>l else x
    if l==len(q):x=end=q[-1][1]+1
    s=rows[i][2]
    dest=e['opts'][2]
    if not dest:
        if x and s[x-1].isspace() and (end==len(s)or s[end].isspace()):x-=1
        return i,x,end,''
    if l==r:
        u=m.get(l-1,-1)+1
        v=m.get(r,len(other[1]))
        before=after=True
        if u<v and v<=len(other[1]):
            def br(j):
                if j<=0 or j>=len(other[1]):return True
                a,b=other[1][j-1:j+1]
                return a[0]!=b[0]or b[1]-a[1]>1
            before,after=br(u),br(v)
        if l>0 and q[l-1][0]!=i:
            prev=rows[i-1][2]
            t=q[l-1][1]+1
            if not before or (after and u<v and v<len(other[1])and other[1][v-1][0]!=other[1][v][0]):
                return i-1,t,t,(' 'if before else '')+dest
        if before and x>0 and not s[x-1].isspace():dest=' '+dest
        if after and x<len(s)and not s[x].isspace():dest+=' '
    return i,x,end,dest
