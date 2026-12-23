from release35 import *
s=read(old/'sealed.json')
s.pop('evidence')
for k in read('validation.json'):
    for mode in ('NoVoice','ASR35'):
        rows,audit=build(k,mode=='ASR35')
        save(f'choices/{mode}/{k}.json',audit)
        path=Path(f'predictions/{mode}/{k}.srt');path.parent.mkdir(exist_ok=True)
        if not path.exists():
            with path.open('x')as h:
                for i,a,b,t in rows:print(f'{i}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{t}\n',file=h)
        assert base(k,mode)==rows
        assert [r[:3]for r in rows]==[r[:3]for r in base(k)]
        assert all(canonical(r[3])for r in rows)
        s['files'][str(path)]=sha(path)
for p,h in s['files'].items():assert sha(p)==h
assert len(s['files'])==9
for key,*_ in read('zones.json'):
    if read(f'wide/{key}.json')['usable']:
        for name in ('q','wh'):assert len(read(f'wide-dec/{name}/{key}.json'))==2
s['run35']={str(p):sha(p) for glob in ('*.py','eligible.json','verdict/*.json','profiles/*.json','diar/*.json','choices/*/*.json','wide-dec/*/*.json','proposals/*.json','backup/*.json','vectors/*')for p in Path('.').glob(glob)}
save('sealed.json',s)
print('sealed',len(s['files']))
