import sys
from pathlib import Path
old39=Path('../s9')
sys.path.insert(0,str(old39.resolve()))
from lab39 import *
seal39=read(old39/'final-seal.json')
@lru_cache(None)
def original(k):
    p=f'release/Standard39/{k}.srt'
    assert k in meta and sha(old39/p)==seal39['files'][p]
    return [[round(c.start*1000),round(c.end*1000),c.text]for c in read_srt(old39/p)]
def samples():
    return read(run/'zones.json')+read(old39/'extra.json')
def coretext(w,l,h):
    return ''.join(s for a,b,s in w if l-330<=(a+b)/2<=h+330).strip()
