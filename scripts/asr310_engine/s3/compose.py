from review import *
import wave
from video_translate.utils.timecode import format_srt_time
def decide(e,vote,check,third):
    a,b,c=map(f.key,e['opts'])
    choose=vote['ch']
    x=[a,b,c][choose]
    verified=check and [a,b,c][check['ch']]==x and check['conf']>=78
    if x==a:
        if not (third and third['ch'] and third['conf']>=84 and (vote['conf']<75 or e['p'][0]<62)and b==c):
            return 0,'preserve'
        x=b;choose=1
    elif not verified or vote['conf']< (62 if b==c else 77):return 0,'uncertain'
    if not x or e['voice']<90 or e['end']-e['start']>6800 or max(len(a),len(x))>24:return 0,'weak'
    if re.search(r'(.{1,6})\1{2}',x):return 0,'loop'
    if not a:
        if b!=c or len(x)<2 or len(x)>11 or e['voice']<150 or e['p'][1]<45:return 0,'insertion'
        if f.key(e['pre']).endswith(x)or f.key(e['post']).startswith(x):return 0,'duplicate'
    elif len(x)>len(a)+1:
        other=b if choose==2 else c
        common=len([i for op,i,j in fast(x,other) if op=='='])
        if common<.78*len(x) or len(x)-len(a)>8 or e['voice']<100*(len(x)-len(a)):return 0,'unsupported'
    if len(x)<len(a) and (e['ov']>=100 or len(x)<len(a)-1 or a.startswith(x) or a.endswith(x)):return 0,'protect'
    if b!=c:
        if a==b or a==c or min(len(a),len(x))<2:return 0,'one_only'
        if e['p'][0]>=90 and vote['conf']<91:return 0,'strong_base'
        if len(x)<=len(a)+1 and sum(o!='=' for o,_,_ in fast(a,x))>max(2,len(a)*.55):return 0,'rewrite'
    return choose,('turn' if e['ov']>=100 else 'repair')
def predict(wav):
    k=wav.stem
    seq=events(k);votes=ballots(k);checks=ballots(k,True);other=ballots('extra'+k,True)
    assert len(seq)==len(votes)
    base,wh,q=get(k)
    with wave.open(str(wav))as f0:pcm=np.frombuffer(f0.readframes(f0.getnframes()),'<i2').astype(float)
    d=len(pcm)//16
    energy=np.mean(pcm[:len(pcm)//160*160].reshape(-1,160)**2,axis=1)
    audit=[]
    words=base.copy()
    for e in reversed(seq):
        i=e['id'];l=e['i'];r=e['j']
        ch,reason=decide(e,votes[i],checks.get(i),other.get(i))
        audit.append(dict(id=i,choice=ch,why=reason))
        if ch==0:continue
        old,new=e['opts'][0],e['opts'][ch]
        if f.key(e['opts'][1])==f.key(new):ch=1;new=e['opts'][1]
        suffix=re.search(r'[.?!…,]+$',old)
        if suffix:new+=suffix.group()
        start,end=e['times'][ch]
        if l<r and (end<=start or abs(start-base[l][0])>1200 or abs(end-base[r-1][1])>1200):
            start,end=base[l][0],base[r-1][1]
        if start>=end or (l>0 and end<base[l-1][0])or (r<len(base)and start>base[r][1]):
            audit[-1].update(choice=0,why='invalid_time');continue
        parts=new.split()
        cuts=[start+round((end-start)*j/len(parts))for j in range(len(parts)+1)]
        words[l:r]=[[cuts[j],cuts[j+1],' '+s,.8]for j,s in enumerate(parts)]
    want=f.flat(base)
    for row in audit:
        e=seq[row['id']]
        if not row['choice']:continue
        l=len(f.flat(base[:e['i']]))
        want=want[:l]+f.key(e['opts'][row['choice']])+want[l+len(f.key(e['opts'][0])):]
    assert want==f.flat(words)
    aligned=f.retime(words,q,d)
    cues=f.group(aligned,energy,d)
    assert f.flat(cues)==want
    print(k,Counter(z['why'] for z in audit))
    return cues,dict(decisions=audit[::-1],words_ms=aligned)
if __name__=='__main__':
    import incremental
    incremental.a.predict=predict
    incremental.run()
