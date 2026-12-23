from render import *
s=read(old/'sealed.json')
for k in read('validation.json'):
    orig=base(k)
    for sep,v in [(False,'Dual'),(True,'ASR34')]:
        pred,actions34=resolve(k,sep)
        assert [q[:2] for q in orig]==[q[:2]for q in pred]
        assert all(f.key(q[-1]) for q in pred)
        dest=Path('predictions')/v/f'{k}.srt'
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            with dest.open('x')as h:
                for n,(a,b,t)in enumerate(pred,1):
                    print(f'{n}\n{format_srt_time(a/1000)} --> {format_srt_time(b/1000)}\n{t}\n',file=h)
        assert base(k,v)==pred
        save(Path('choices')/v/f'{k}.json',actions34)
        s['files'][str(dest)]=sha(dest)
assert len(s['files'])==7
assert all(sha(p)==h for p,h in s['files'].items())
assert sha('validation.json')==s['validation_sha256']
s['evidence']={str(p):sha(p)for pat in ['*.py','zones.json','choices/*/*.json','overlap/*.npy','stems/*.json','judgments/*.json','binary/*.json','decode/*/*.json','turn/*.json','dual/*.json','assist/*.json']for p in Path('.').glob(pat)}
for key,k,*_ in read('zones.json'):
    if not read(f'stems/{key}.json')['usable']:continue
    for m in ['q','wh']:assert len(read(f'decode/{m}/{key}.json'))==2
save('sealed.json',s)
print('sealed',len(s['files']),len(s['evidence']))
