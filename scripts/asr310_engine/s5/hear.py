from lab import *
from video_translate.subtitle.srt import read_srt
from video_translate.utils.timecode import format_srt_time
import fusion as f, re
from collections import Counter
from difflib import SequenceMatcher
def base(k,version='ASR34'):
 return [[s.index,round(s.start*1000),round(s.end*1000),s.text] for s in read_srt(Path('predictions')/version/f'{k}.srt')]
def nearby(t,a,b):return [r for r in t if r[1]<b and r[2]>a]
def window(key,z):
 a,b=z['a'],z['b']
 track=[]
 for j,i in enumerate(z['pair']):
    ev=[]
    for mode,ix,off in [('decode',j,z['l']),('wide-dec',i,z['wide'])]:
        for eng in ('wh','q'):
            w=read(f'{mode}/{eng}/{key}.json')[ix]
            sel=[[l+off,h+off,s,p]for l,h,s,p in w if a-410<=(l+h)/2+off<=b+410]
            ev.append(sel)
    track.append(ev)
 return track
def txt(ws):return ''.join(x[2]for x in ws).strip()
def canonical(t):return f.key(t)
def core(k):return read(f'profiles/{k}.json')['zones']
