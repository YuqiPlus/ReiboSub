from core import *
f=read('freeze.json')
assert all(sha(p)==h for p,h in f['pipeline'].items())
out={}
for k in meta:
 for name in ['ASR36','Wide36']:
    p=Path(f'predictions/{name}/{k}.srt')
    dest=Path('release')/name/p.name
    dest.parent.mkdir(exist_ok=True,parents=True)
    rows=sub(k);changes=[]
    for e in read(p.with_suffix('.json')):
        s=e['evidence']['s']
        if re.search('[^가-힣a-z0-9]',s)and len(e['evidence']['exact'])<2:
            print('hold mixed script',name,k,e['cue']);continue
        rows[e['cue']-1][2]=e['new']
        changes.append(e)
    with dest.open('x')as fh:
        for i,(a,b,t)in enumerate(rows,1):
            print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{t}\n',file=fh)
    write(dest.with_suffix('.json'),changes)
    assert rows==[[round(t.start*1000),round(t.end*1000),t.text]for t in read_srt(dest)]
    out[str(dest)]=sha(dest)
write('release.json',dict(files=out,build=sha("freeze.json"),guard=sha('seal.py')))
