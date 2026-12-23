from common34 import *
from video_translate.subtitle.srt import read_srt
from distance import fast
import fusion as f,re
from collections import Counter
def base(k,v='ASR33'):
    return [[round(s.start*1000),round(s.end*1000),s.text]for s in read_srt(Path('predictions')/v/(k+'.srt'))]
def cells(rows):
    t=[]
    for ci,(a,b,s) in enumerate(rows):
        for j,c in enumerate(s):
            for z in f.key(c):t.append([ci,j,z])
    return t
def cut(rows,cs,l,r):
    if l==r:return ''
    i,x,_=cs[l];j,y,_=cs[r-1]
    if i==j:return rows[i][2][x:y+1]
    return ' '.join([rows[i][2][x:]]+[s for a,b,s in rows[i+1:j]]+[rows[j][2][:y+1]])
def text(cc):return ''.join(t[2]for t in cc)
def context(rows,l,r):
    return ' / '.join(s for a,b,s in rows if b>l and a<r)
def mapping(a,b):
    return {i:j for op,i,j in fast(text(a),text(b))if op=='='}
def sources(k):
    return [read(A/s/f'{k}.json')['words']for s in ('wh','qwen')]
def raw_text(x,a,b):
    return ' '.join(w.strip()for l,h,w,p in x if a<=(l+h)/2<b)
def events(k):
    rows=[base(k,v)for v in ['ASR33','ASR22','ASR32']]
    chars=list(map(cells,rows));a,b,c=chars
    ab,ac=mapping(a,b),mapping(a,c)
    sync=[(-1,-1,-1)]+[(i,ab[i],ac[i])for i in range(len(a))if i in ab and i in ac]+[(len(a),len(b),len(c))]
    blocks=[]
    for left,right in zip(sync,sync[1:]):
        if all(y==x+1 for x,y in zip(left,right)):continue
        if blocks and left[0]-blocks[-1][1][0]<2 and 0<=left[0]<len(a) and a[left[0]][0]==a[blocks[-1][1][0]][0]:
            blocks[-1][1]=right
        else:blocks.append([left,right])
    raw=sources(k)
    ans=[]
    for left,right in blocks:
        l,r=left[0]+1,right[0]
        i,j=a[min(l,len(a)-1)][0],a[max(l,r-1)if l<len(a)else -1][0]
        p=max(0,min(l,len(a)-1)-1);t=min(len(a)-1,r)
        start,end=rows[0][a[p][0]][0],rows[0][a[t][0]][1]
        opts=[cut(row,ch,x+1,y)for row,ch,x,y in zip(rows,chars,left,right)]
        if len(set(map(f.key,opts)))==1:continue
        ans.append(dict(id=len(ans),l=l,r=r,i=i,j=j,opts=opts,start=start,end=end,pre=cut(rows[0],a,max(l-36,0),l),post=cut(rows[0],a,r,min(len(a),r+36)),raw=[raw_text(x,start-420,end+500)for x in raw]))
    return ans
if __name__=='__main__':
    for k in read('validation.json'):
        es=events(k);save(f'dual/{k}.json',es)
        print(k,len(es),Counter('within'if z['i']==z['j']else 'cross'for z in es))
        print([z['opts'] for z in es[:5]])
