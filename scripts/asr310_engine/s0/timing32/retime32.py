"""ASR 3.2 boundary-only experiment. Uses sealed 3.1 words and audio evidence, no references."""
from align32 import ROOT,P,A,data,load,save,sha,check,np
from video_translate.subtitle.srt import read_srt
from video_translate.utils.timecode import format_srt_time
from collections import Counter
import sys

def bounded(x,lo,hi):return int(max(lo,min(hi,x)))
def anchor(times,side):
    # Require at least two consistent windows, even for the first/last words.
    values=sorted(p[side] for p in times)
    if len(values)<2:return None
    if values[-1]-values[0]<=240:return int(np.median(values))
    if len(values)==3:
        l,r=values[1]-values[0],values[2]-values[1]
        if min(l,r)<=95 and max(l,r)>=280:
            return (values[0]+values[1])//2 if l<r else (values[1]+values[2])//2
    return None

class Track:
    def __init__(self,source,secondary):
        self.duration=source['duration']
        self.rows=source['rows']
        self.clock=np.arange(len(secondary))*10+5
        p=np.asarray(secondary)
        q=np.interp(self.clock,16+np.arange(len(source['voice']))*32,source['voice'])
        self.support=(p>=55)&(q>=35)
        self.active=np.convolve(((p>=65)|(q>=55)).astype(float),np.ones(9)/9,mode='same')>=.5
        self.silent=np.convolve(((p<48)&(q<25)).astype(float),np.ones(11)/11,mode='same')>.7
        self.times=self.clock[self.active]
    def portion(self,mask,a,b):
        x=mask[max(0,a//10):max(0,b//10)]
        return np.mean(x) if len(x) else 0.
    def voiced(self,a,b):return self.portion(self.active,a,b)
    def quiet(self,a,b):return self.portion(self.silent,a,b)
    def nearby(self,a,b):
        return self.times[np.searchsorted(self.times,a):np.searchsorted(self.times,b)]
    def adjust(self,old,lo,hi,fa,prev,nxt):
        rows=self.rows
        raw_l,raw_r=rows[lo][0],rows[hi-1][1]
        l,r=old
        start,end=l,r
        why=[]
        left=anchor(fa[lo],0)
        right=anchor(fa[hi-1],1)
        # A repeat or hallucination must not jump to a distant occurrence.
        if left is not None and right is not None and right-left>=170:
            move=left-raw_l
            if abs(move)>640 and abs(move-(right-raw_r))<460 and self.quiet(l,r)>.58 and self.voiced(left,right)>.53:
                if prev<=left-90 and right+170<=nxt and abs(move)<4000:
                    start,end=left-90,right+170
                    why.append('whole_shift')
                    return start,end,why
        if left is not None and 160<abs(left-raw_l)<1200:
            if left<raw_l and self.voiced(left,raw_l)>.62 and l-prev>=310:
                start=max(l-370,left-85)
                why.append('onset_recover')
            if left>raw_l and self.quiet(raw_l,left)>.58 and self.voiced(left,left+300)>.38:
                start=min(l+620,left-100)
                why.append('onset_trim')
        if right is not None and 155<abs(right-raw_r)<1300:
            if right>raw_r and self.voiced(raw_r,right)>.55 and nxt-r>240:
                end=max(r,min(right+180,r+420))
                why.append('tail_recover')
            if right<raw_r and self.quiet(right,raw_r)>.63:
                end=max(r-650,right+225)
                why.append('tail_trim')
        # Look inside cues for flat, unsupported margins. Never erase a full cue.
        ticks=self.nearby(l,r)
        if len(ticks)>=15:
            lead,stop=int(ticks[0]),int(ticks[-1])
            if lead-l>435 and self.quiet(l,lead)>.68:
                start=max(start,min(l+820,lead-126))
                why.append('quiet_head')
            if r-stop>525 and self.quiet(stop,r)>.7:
                end=min(end,max(r-950,stop+305))
                why.append('quiet_tail')
        # Short, bounded reading tail in genuine gaps, conditional on voice at
        # the last token. Cap added hold at last speech evidence + 365ms.
        if (nxt-r>=180 and end>=r and self.voiced(raw_r-310,raw_r+10)>.30
            and self.portion(self.support,raw_r-330,raw_r+40)>.12):
            near=self.nearby(raw_r-310,min(raw_r+290,nxt))
            if len(near):
                hold=min(raw_r+430,int(near[-1])+365,r+240,nxt-65)
                if hold> end+40:
                    end=hold
                    why.append('read_tail')
        if end-start<min(570,r-l):
            start,end=l,r
            why=['protect_short']
        return start,end,why

def rebuild(k):
    source=data(k)
    t=Track(source,load(ROOT/f'speech/{k}.json'))
    fa=load(ROOT/f'forced/{k}.json')
    path=check(P/f'predictions/{k}.v31.srt',P,P/'sealed.json')
    cuts=load(check(P/f'predictions/{k}.json',P,P/'sealed.json'))['cuts']['v31']
    orig=[(round(c.start*1000),round(c.end*1000),c.text) for c in read_srt(path)]
    assert len(orig)==len(cuts) and cuts[-1]==len(fa)==len(t.rows)
    result=[]
    for n,((a,b,s),lo,hi) in enumerate(zip(orig,[0]+cuts,cuts)):
        assert ''.join(w[2] for w in t.rows[lo:hi]).strip()==s
        prev=orig[n-1][1] if n else 0
        nxt=orig[n+1][0] if n+1<len(orig) else t.duration
        x,y,why=t.adjust((a,b),lo,hi,fa,prev,nxt)
        x=max(prev,x)
        y=min(nxt,y)
        if y-x<min(550,b-a):x,y,why=a,b,[]
        result.append(dict(a=x,b=y,old_a=a,old_b=b,text=s,why=why))

    for n,cut in enumerate(cuts[:-1]):
        l,r=result[n],result[n+1]
        meet=l['old_b']
        if meet==r['old_a']==l['b']==r['a']:
            before,after=anchor(fa[cut-1],1),anchor(fa[cut],0)
            if before is not None and after is not None and 0<=after-before<=420:
                mid=(before+after)//2
                if 155<=abs(mid-meet)<=850 and t.voiced(mid-220,mid+220)>.5:
                    x=bounded(mid,meet-270,meet+270)
                    if x-l['a']>=600 and r['b']-x>=600:
                        l['b']=r['a']=x
                        for row in (l,r):row['why'].append('joint_boundary')
        if l['b']>r['a']:
            # Do not expand either side across a pre-existing pause.
            l['b'],r['a']=l['old_b'],r['old_a']
            for row in (l,r):row['why'].append('rollback_collision')

    assert all(0<=r['a']<r['b']<=t.duration and r['b']-r['a']>=min(r['old_b']-r['old_a'],500) for r in result)
    assert all(l['b']<=r['a'] for l,r in zip(result,result[1:]))
    return result

def run():
    out=ROOT/'predictions'
    if '--dry' not in sys.argv:out.mkdir()
    files=[ROOT/n for n in ('align32.py','activity32.py','retime32.py')]
    for p in sorted((P/'signals').glob('a??.json')):
        k=p.stem
        rows=rebuild(k)
        edits=[r for r in rows if r['a']!=r['old_a'] or r['b']!=r['old_b']]
        print(k,len(rows),len(edits),Counter(why for r in edits for why in r['why']))
        if '--dry' in sys.argv:continue
        save(out/p.name,rows)
        path=out/f'{k}.srt'
        with path.open('x') as f:
            for n,r in enumerate(rows,1):
                print(f"{n}\n{format_srt_time(r['a']/1000)} --> {format_srt_time(r['b']/1000)}\n{r['text']}\n",file=f)
        assert [(round(c.start*1000),round(c.end*1000),c.text) for c in read_srt(path)]==[(r['a'],r['b'],r['text']) for r in rows]
        files.extend([out/p.name,path,ROOT/'forced'/p.name,ROOT/'speech'/p.name])
    if '--dry' not in sys.argv:save(ROOT/'sealed.json',{str(f.relative_to(ROOT)):sha(f) for f in files})

if __name__=='__main__':run()
