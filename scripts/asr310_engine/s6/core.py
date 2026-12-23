"""ASR 3.6 validation only. No reference transcripts, episode-specific vocabulary or audit labels."""
from listen import *
import unicodedata,re,struct,subprocess
from collections import Counter,defaultdict
from difflib import SequenceMatcher as SM
from video_translate.subtitle.srt import read_srt
from video_translate.utils.timecode import format_srt_time
seal=read(run/'sealed.json')
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKC',re.sub('[ㅋㅎㅠㅜ]+','',s)).casefold()if c.isalnum())
def sub(k,v='ASR35'):
 p=Path('predictions')/v/(k+'.srt')
 assert sha(run/p)==seal['files'][str(p)]
 return [[round(t.start*1000),round(t.end*1000),t.text]for t in read_srt(run/p)]
def fast(x,y):
 assert sha(run/'edit')==sha(ds.parent/'edit')
 data=struct.pack('<II',len(x),len(y))+x.encode('utf-32le')+y.encode('utf-32le')
 return subprocess.check_output([str(run/'edit')],input=data).decode()
def fresh(k,m):
 ws=[]
 for t in range(0,meta[k]['duration_ms'],8400):
    p=Path(f'relisten/{m}/{k}-{t}.json')
    ws.extend([w for w in read(p) if t<=(w[0]+w[1])/2<t+8400])
 return ws
def flatten(rows):
 s='';where=[];ts=[];bounds={0}
 for n,(a,b,t,*_)in enumerate(rows):
    for i,c in enumerate(t):
        if not norm(c) or not i:bounds.add(len(s))
        for u in norm(c):
            s+=u;where.append((n,i));ts.append((a,b))
 bounds.add(len(s))
 assert s==''.join(norm(w[2])for w in rows)
 return s,where,ts,bounds
def sim(a,b):return SM(None,a,b,autojunk=False).ratio()
class Project:
 def __init__(self,x,words):
    self.y,self.loc,self.times,self.bounds=flatten(words)
    self.words=words
    self.before={};self.after={};self.blocks=[]
    i=j=0;u=v=0
    for op in fast(x,self.y)+'=':
        self.before.setdefault(i,j);self.after[i]=j
        if op=='=':
            if (u,v)!=(i,j):self.blocks.append((u,i,v,j))
            u=i+1;v=j+1
        i+=op!='I';j+=op!='D'
 def interval(self,i,j):
    return self.before[i],self.after[j]
 def cut(self,i,j):
    a,b=self.interval(i,j)
    return self.y[a:b]
 def render(self,a,b):
    if a==b:return ''
    i,j=self.loc[a];k,l=self.loc[b-1]
    if i==k:return self.words[i][2][j:l+1]
    return self.words[i][2][j:]+''.join(w[2]for w in self.words[i+1:k])+self.words[k][2][:l+1]
def audio(k):
 out={}
 for n,d in [('W','wh'),('Q','qwen')]:
    x=read(ds/d/f'{k}.json')
    assert abs(x['duration']-meta[k]['duration_ms'])<3
    out[n]=x['words'];out[n.lower()]=fresh(k,n.lower()if d=='qwen'else'wh')
 for v in ['ASR22','ASR32']:out[v]=sub(k,v)
 return out
def stems(k):
 for key,z in read(run/f'profiles/{k}.json')['zones'].items():
    for n,m in enumerate(z['pair']):
        ev=[]
        for folder,index,l in [('decode',n,z['l']),('wide-dec',m,z['wide'])]:
            for engine in ['wh','q']:
                ws=read(run/f'{folder}/{engine}/{key}.json')[index]
                ev.append([[a+l,b+l,s]for a,b,s,_ in ws if z['a']-410<=(a+b)/2+l<=z['b']+410])
        yield key,n,z,ev
def candidates(k):
 rows=sub(k)
 x,loc,times,bounds=flatten(rows)
 src={v:Project(x,w)for v,w in audio(k).items()}
 spans=set()
 for v,p in src.items():
    if len(v)>1:continue
    for h,(i,j,a,b)in enumerate(p.blocks):
        spans.add((i,j))
        for l,r,_,_ in p.blocks[h+1:h+4]:
            if l-j>2 or r-i>16:break
            spans.add((i,r))
 return rows,x,loc,times,bounds,src,spans
