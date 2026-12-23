from review import *
# Review missed agreements in a separate namespace; do not alter first-pass decisions.
def eligible(e):
 a,b,c=map(f.key,e['opts'])
 return b==c and len(b)>=2 and a!=b and e['voice']>=90 and e['end']-e['start']<=6000
jobs=[]
Path('checks').mkdir(exist_ok=True)
for k in read(Path('validation.json')):
    seq=[e for e in events(k) if eligible(e)]
    for i in range(0,len(seq),12):jobs.append(('extra'+k+'-%04d'%i,seq[i:i+12],True))
with cf.ThreadPoolExecutor(2)as pool:list(pool.map(ask,jobs))
