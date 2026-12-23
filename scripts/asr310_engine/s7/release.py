from select37 import *
def replace(t,old):
 a,b=t['a'],t['b']
 assert norm(old)==a
 if not b:return ''
 if t['why']=='title':return b
 if b.isascii():return b.upper()
 if len(a)==len(b):
    new=iter(b)
    return ''.join((ch if norm(ch)==u else u.upper() if u.isascii() else u)if u else ch for ch in old for u in [next(new)if norm(ch)else ''])
 # map surviving internal word boundaries using longest shared prefix and suffix
 i=0
 while i<min(len(a),len(b)) and a[i]==b[i]:i+=1
 h=0
 while h<min(len(a),len(b))-i and a[-1-h]==b[-1-h]:h+=1
 return ''.join(ch for ch in old[:0])+''.join((' 'if n and (n<=i and n in cuts(old) or n>=len(b)-h and n-len(b)+len(a)in cuts(old))else'')+u for n,u in enumerate(b))
def cuts(s):return {len(norm(s[:p]))for p,t in enumerate(s)if t==' '}
def generate_one(k,mode):
 r=base(k);audit=[]
 for t in plan(k,mode):
    m=t['idx'];s=r[m][2];l,h=t['l'],t['h']
    new=s[:l]+replace(t,s[l:h])+s[h:]
    if not norm(new):continue
    assert norm(new)==norm(s[:l])+t['b']+norm(s[h:])
    r[m][2]=new
    audit.append(dict(t,cue=m+1,ms=r[m][0],before=s,after=new))
 p=Path('release')/mode/(k+'.srt')
 p.parent.mkdir(exist_ok=True,parents=True)
 with p.open('x')as f:
    for i,(a,b,s)in enumerate(r,1):
        print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{re.sub(" +"," ",s).strip()}\n',file=f)
 parsed=read_srt(p)
 assert [(c.index,round(c.start*1000),round(c.end*1000),norm(c.text))for c in parsed]==[(i,a,b,norm(s))for i,(a,b,s)in enumerate(r,1)]
 write(p.with_suffix('.json'),audit)
 print(k,mode,len(audit))
if __name__=='__main__':
 for k in meta:
    for v in variants:generate_one(k,v)
 write('sealed.json',dict(inputs=guard['files'],validation=sha(run/'validation.json'),files={str(p):sha(p)for p in Path('.').rglob('*')if p.is_file()}))
