from split import *
def generate(k):
 bank=list(stems(k))
 rows,x,loc,src,ps=mix(k)
 out=[]
 def context(m):
    return dict(前=' / '.join(r[2]for r in rows[max(0,m-2):m]),本句=rows[m][2],后=' / '.join(r[2]for r in rows[m+1:m+3]))
 for t in parts(k,rows):
    m=t['cue'];present=t["key"]
    other=next(ev for key,j,z,ev in bank if key==present and j!=t['stem'])
    other=[''.join(w[2]for w in ws).strip()for ws in other]
    if sum(t['s'] in norm(s) for s in other)>=2:continue
    msg=dict(**context(m),提议插话=t['s'],本轨=t['tracks'],另轨=other)
    out.append(dict(type='split',ops=[t],msg=msg))
 for m in sorted(set(t['cue']for t in ps)):
    ops=sorted([t for t in ps if t['cue']==m],key=lambda v:-v['weight'])[:8]
    l=max(0,min(t['l']for t in ops)-11);h=min(len(x),max(t['h']for t in ops)+11)
    msg=dict(**context(m),底稿局部=x[l:h],局部语音={v:p.cut(l,h)for v,p in src.items() if len(v)==1},
        备选=[str(n)+': '+x[l:t['l']]+'【'+t['s']+'】'+x[t['h']:h] for n,t in enumerate(ops)])
    out.append(dict(type='mix',ops=ops,msg=msg))
 return out
if __name__=='__main__':
 for k in sys.argv[1:] or meta:
    jobs=generate(k)
    write(k+'.cases.json',jobs)
    print(k,Counter(j['type']for j in jobs))
