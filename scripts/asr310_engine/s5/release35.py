from hear import *
def choose(e,voice):
    v=read(f"verdict/{e['key']}.json")
    if v['decision']!='accept' or v['confidence']<85:return 'insufficient_context'
    s=e['s'];a=canonical(s.get('before')or'');b=canonical(s['after']);x=e['voice']
    if e['ms'][1]-e['ms'][0]<100:return 'very_short'
    if not e['hits'][0] and not e['hits'][2]:return 'single_engine'
    if e['conf']<.18:return 'weak_asr'
    if s['op']=='add':
        if voice and not e['distinct']:return 'no_independent_speaker'
        if '\n'in e['original'] or len(b)<2:return 'short_or_busy'
        if len(b)>6 and sum(e['hits'])<3:return 'weak_long'
        if not (sum(e['hits'])>=3 or e['conf']>.55):return 'weak_new'
    else:
        if a in b and b in canonical(e['original']):return 'echo'
        if len(a)>len(b)+1 or len(b)>len(a)+4:return 'large_edit'
        if sum(e['hits'])<3 and v['confidence']<90 and e['conf']<.80:return 'weak_fix'
        if voice:
            stable=x['ok'] and (e['distinct']or len(e['turns'])>=1)
            if not stable and not (all(e['hits'])and x['conf']>=.35 and v['confidence']>=94):
                return 'speaker_unstable'
    return 'use'
def build(k,voice):
    rows=base(k);audit=[]
    for e in read('eligible.json'):
        if not e['key'].startswith(k+'-'):continue
        s=e['s'];idx=e['cue']-1
        why=choose(e,voice)
        if rows[idx][3]!=e['original']:why='occupied'
        if why=='use':
            if s['op']=='add':rows[idx][3]+='\n- '+s['after'].strip()
            else:rows[idx][3]=rows[idx][3].replace(s['before'].strip(),s['after'].strip(),1)
        audit.append(dict(key=e['key'],cue=idx+1,why=why,op=s['op']))
        if why=='use':print(k,voice,idx+1,s['after'])
    return rows,audit
if __name__=='__main__':
 for k in read('validation.json'):
    for voice in (False,True):build(k,voice)
