from prep import *
out=[]
for k in meta:
    ov=np.load(run/f'overlap/{k}.npy')
    existing=[(a,b)for _,kk,a,b,*_ in read(run/'zones.json') if kk==k]
    for i,a,b in read(parent/f'{k}.regions.json'):
        l=a+430;h=b-500
        if any(l<y and x<h for x,y in existing):continue
        if h-l<200:continue
        out.append([f'{k}-extra{i}',k,l,h,a,b])
write('extra.json',out)
print(len(out))
