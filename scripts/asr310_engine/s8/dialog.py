from lab38 import *
def plain(w):
 return re.sub(r'(.{1,4})\1{3,}',r'\1\1',''.join(t[2]for t in w).strip())[:74]
def packets(k):
 rows=base(k);d=sources(k); bank=list(stems(k))
 offsets=[0]
 for a,b,t in rows:offsets.append(offsets[-1]+len(norm(t)))
 tasks=[]
 for i,l,h in read(f'{k}.regions.json'):
    a,b,s=rows[i]
    short=[plain(read(f'relisten/{e}/{k}-{i}.json'))for e in ['wh','q']]
    wide=[re.sub(r'(.{1,4})\1{3,}',r'\1\1',p.cut(offsets[i],offsets[i+1]))[:55]for p in d.values()]
    stems_view=[]
    for key,n,z,ev in bank:
        if overlap(a,b,z['a'],z['b'])<95:continue
        if n==0:stems_view.append([[]])
        else:stems_view[-1].append([])
        stems_view[-1][-1]=[plain(w) for w in ev]
    content=dict(前=' / '.join(x[2]for x in rows[max(i-2,0):i]),当前=s,后=' / '.join(x[2]for x in rows[i+1:i+3]),短窗=short,混音=wide,两路分轨=stems_view)
    if (stems_view or sum(norm(t)!=norm(s)for t in wide)>=2 or not all(norm(s)in norm(t)for t in short)):
        tasks.append((i,content))
 return tasks
