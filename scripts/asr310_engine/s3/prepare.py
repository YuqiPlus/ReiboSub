from pathlib import Path
import shutil,os,hashlib,json
os.umask(0o077)
old=Path('../s0')
A,B,C=map(Path,('audio30','segments31','timing32'))
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def cp(p,h=None):
 s=old/p
 if h:assert sha(s)==h
 p.parent.mkdir(parents=True,exist_ok=True)
 if not p.exists():shutil.copyfile(s,p)
 assert sha(s)==sha(p)
if __name__=='__main__':
 seal=read(old/'sealed.json')
 cp(Path('validation.json'),seal['validation_sha256'])
 assert len(read(Path('validation.json')))==1
 for n,h in seal['files'].items():cp(Path(n),h)
 for p in [A,B,C]:
    for x in (old/p).glob('*.py'):cp(p/x.name)
 for n in ['distance.py','edit','edit.cpp','incremental.py']:cp(Path(n))
 Path('edit').chmod(0o700)
 for n,h in read(old/A/'v30/sealed.json').items():
    if not n.startswith('v30/'):cp(A/n,h)
 for k in read(Path('validation.json')):
    cp(C/'speech'/(k+'.json'))
 print('verified audio bundle')
