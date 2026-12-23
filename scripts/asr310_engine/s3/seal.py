from prepare import *
from video_translate.subtitle.srt import read_srt
import fusion as f
for base,manifest in [(A,'v30/sealed.json'),(B,'sealed.json'),(C,'sealed.json'),(C,'protected/sealed.json')]:
 for p,h in read(base/manifest).items():assert sha(base/p)==h
seal=read(old/'sealed.json')
for p,h in seal['files'].items():assert sha(Path(p))==h
assert sha(Path('validation.json'))==seal['validation_sha256']
for k,item in read(Path('validation.json')).items():
 path=Path('predictions/ASR33')/(k+'.srt')
 path.parent.mkdir(exist_ok=True)
 src=C/'protected'/'predictions'/path.name
 if not path.exists():shutil.copyfile(src,path)
 assert sha(src)==sha(path)
 seq=read_srt(path)
 assert f.key(''.join(z.text for z in seq))==f.flat(read(A/'v30'/(k+'.json'))['words_ms'])
 assert all(0<=x.start<x.end<=item['duration_ms']/1000 and x.text.strip() for x in seq)
 assert all(x.end<=y.start for x,y in zip(seq,seq[1:]))
 seal['files'][str(path)]=sha(path)
 seal['checks'][str(path)]=dict(cues=len(seq),under500=sum(z.end-z.start<.4999 for z in seq),overlap_out=0,out_of_bounds=0)
seal['evidence']={str(p):sha(p)for pattern in ['*.py','checks/*.json','votes/*.json','candidates/*.json','overlap/*.npy',str(A/'v30/*.json'),str(B/'sealed.json'),str(C/'protected/sealed.json')]for p in Path('.').glob(pattern)}
assert len(seal['files'])==5
with open('sealed.json','x')as fp:json.dump(seal,fp,indent=1)
print('sealed',len(seal['files']))
