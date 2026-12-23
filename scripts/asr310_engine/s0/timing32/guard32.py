"""Global safeguard for ambiguous isolated speech particles, with locked cue membership."""
from retime32 import *
from align32 import load
from video_translate.utils.timecode import format_srt_time
from pathlib import Path
import re

OUT=ROOT/'protected'
# Hangul interjections, backchannels and hesitation sounds. Never discard or
# shorten a line; just do not extend its time based on this token alone.
PARTICLES={'아','어','오','네','예','응','음','앗','와','아니','어어','아아','으음','흠','헉','악','아하','아휴','아유','자','에','야','뭐','그','저','그냥','진짜','아우','아이고'}
def ambiguous(s):
    parts=s.split()
    if len(parts)<2:return False
    word=re.sub(r'[^\w]','',parts[-1])
    if word in PARTICLES:return True
    return bool(re.fullmatch(r'([아어음에오으])\1+',word))

def guard(rows):
    out=[dict(r,why=list(r['why'])) for r in rows]
    for i,r in enumerate(out):
        if r['b']<=r['old_b'] or not ambiguous(r['text']):continue
        if not {'joint_boundary','tail_recover'}&set(r['why']):continue
        if i+1<len(out) and out[i+1]['old_a']==r['old_b'] and out[i+1]['a']==r['b']:
            nxt=out[i+1]
            nxt['a']=nxt['old_a']
            nxt['why'].append('protect_turn_start')
        r['b']=r['old_b']
        r['why'].append('protect_particle')
        if r['b']-r['a']<500:r['a']=r['old_a']
    return out

def revised(k):
    return guard(rebuild(k))

def run_protected():
    for name,h in load(ROOT/'sealed.json').items():assert sha(ROOT/name)==h
    target=OUT/'predictions'
    target.mkdir(parents=True)
    files=[Path(__file__)]
    for p in sorted((ROOT/'predictions').glob('*.json')):
        k=p.stem
        rows=revised(k)
        assert rows==guard(load(p))
        orig=read_srt(P/f'predictions/{k}.v31.srt')
        assert [r['text'] for r in rows]==[z.text for z in orig]
        # The previous four-file benchmark happened to have no sub-500ms source cues.
        # Keep the actual algorithm output, including brief questions. Audit instead of padding.
        assert all(r['b']>r['a'] for r in rows)
        print(k,'under500ms',sum(r['b']-r['a']<500 for r in rows))
        assert all(l['b']<=r['a'] for l,r in zip(rows,rows[1:]))
        save(target/p.name,rows)
        path=target/(k+'.srt')
        with path.open('x') as f:
            for n,r in enumerate(rows,1):
                print(f"{n}\n{format_srt_time(r['a']/1000)} --> {format_srt_time(r['b']/1000)}\n{r['text']}\n",file=f)
        assert [(round(c.start*1000),round(c.end*1000),c.text) for c in read_srt(path)]==[(r['a'],r['b'],r['text']) for r in rows]
        files.extend([path,target/p.name])
        print(k,sum('protect_particle' in r['why'] for r in rows))
    save(OUT/'sealed.json',{str(p.relative_to(ROOT)):sha(p) for p in files})

if __name__=='__main__':run_protected()
