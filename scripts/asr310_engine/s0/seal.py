from pathlib import Path
import hashlib,os,json,shutil
from video_translate.subtitle.srt import read_srt
from baseline import make
import fusion
os.umask(0o077)
root=Path.cwd()
out=root/'predictions'
out.mkdir(exist_ok=True)
meta=json.loads((root/'validation.json').read_bytes())
protected=Path("timing32")/'protected'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def verify(base,path):
 for name,value in json.loads((base/path).read_bytes()).items():assert sha(base/name)==value,name
verify(fusion.ROOT,'v30/sealed.json')
verify(Path("segments31"),'sealed.json')
verify(protected.parent,'protected/sealed.json')
files={};checks={}
for k,v in meta.items():
 assert sha(fusion.ROOT/'audio'/(k+'.wav'))==v['sha']
 for engine,code in [('Whisper','wh'),('Qwen','qwen'),('ASR22','v22'),('ASR32','v32')]:
  if code in ['wh','qwen']:
   info=make(code,k)
   src=fusion.ROOT/(code+'_alone')/(k+'.srt')
  else:
   src=fusion.ROOT/'v22'/k/'source.asr2.srt' if code=='v22' else protected/'predictions'/(k+'.srt')
   info={}
  dest=out/engine/(k+'.srt')
  dest.parent.mkdir(exist_ok=True)
  if not dest.exists():shutil.copyfile(src,dest)
  assert sha(dest)==sha(src)
  seq=read_srt(dest)
  assert seq and all(z.end>z.start>=0 and z.text.strip() for z in seq)
  info.update(cues=len(seq),under500=sum(round(1000*(z.end-z.start))<500 for z in seq),overlap_out=sum(x.end>y.start for x,y in zip(seq,seq[1:])),out_of_bounds=sum(round(z.end*1000)>v['duration_ms'] for z in seq))
  name=str(dest.relative_to(root))
  files[name]=sha(dest);checks[name]=info
assert len(files)==4
with open('sealed.json','x')as f:json.dump(dict(files=files,checks=checks,validation_sha256=sha(Path('validation.json'))),f,indent=2)
print('sealed',len(files))
