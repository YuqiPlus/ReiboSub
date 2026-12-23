"""Post-validation safety experiment. No reference input. Preserve both original releases."""
from core import *
f=read("release.json")
assert all(sha(p)==h for p,h in f['files'].items())
out={}
for k in meta:
    rows=sub(k)
    x=flatten(rows)[0]
    variants={v:read(f'release/{v}/{k}.json')for v in ('ASR36','Wide36')}
    ops=[]
    for e in variants['ASR36']:
        t=e['evidence']
        if e['kind']=='mix'and not t['b']:
            if len({v.upper() for v in t['like']})<2:continue
            if len(t['s'])<=2 and (t['against']or len(t['exact'])<2):continue
        ops.append(e)
    # Restore repeated multi-syllable phrases if the same error and alternative
    # recur in matching left/right context with independent window confirmation.
    groups=defaultdict(list)
    for e in variants['Wide36']:
        t=e['evidence']
        if e['kind']!='mix' or min(len(t['b']),len(t['s']))<2 or t['against'] or len(t['exact'])<3:continue
        ctx=x[max(0,t['l']-4):t['h']+2]
        groups[ctx,t['b'],t['s']].append(e)
    for group in groups.values():
        if len(group)>=2 and any(len(e['evidence']['exact'])==4 for e in group):
            for e in group:
                if all(o['cue']!=e['cue']for o in ops):ops.append(e)
    for e in ops:
        assert rows[e['cue']-1][2]==e['old']
        rows[e['cue']-1][2]=e['new']
    dest=Path('release/Guard36')/(k+'.srt')
    dest.parent.mkdir(exist_ok=True)
    with dest.open('x')as fh:
        for i,(a,b,t)in enumerate(rows,1):
            print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{t}\n',file=fh)
    write(dest.with_suffix('.json'),ops)
    assert rows==[[round(t.start*1000),round(t.end*1000),t.text]for t in read_srt(dest)]
    out[str(dest)]=sha(dest)
write('guard.json',dict(files=out,build=sha("release.json"),guard=sha('guard.py')))
