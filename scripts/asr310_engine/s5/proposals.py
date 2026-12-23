from propose import *
jobs=[]
for k in read('validation.json'):
 rows=base(k)
 for key,z in core(k).items():
    d=sample(rows,key,z)
    if d:jobs.append((key,d))
print('windows',len(jobs))
with cf.ThreadPoolExecutor(4)as pool:
 list(pool.map(worker,[jobs[j:j+5]for j in range(0,len(jobs),5)]))
for key,_ in jobs:
 p=Path('backup')/(key+'.json')
 assert p.is_file()
 save('proposals/'+p.name,read(p))
