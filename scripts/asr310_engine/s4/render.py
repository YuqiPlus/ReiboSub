from policy import *
from video_translate.utils.timecode import format_srt_time
def resolve(k,sep):
    original=base(k);rows=[r.copy()for r in original]
    q=cells(rows);other=base(k,'ASR32');oc=cells(other);m=mapping(q,oc)
    amend=[]
    for e in actions(k,sep):
        i,x,y,dest=place(rows,q,m,(other,oc),e)
        amend.append((i,x,y,dest,e))
    used=[]
    for i,x,y,s,e in sorted(amend,key=lambda a:a[:3],reverse=True):
        row=rows[i]
        assert f.key(row[2][x:y])==f.key(e['opts'][0])
        new=row[2][:x]+s+row[2][y:]
        if not f.key(new):continue
        row[2]=new
        used.append(dict(kind='assisted'if e['via']else 'dual',id=e['id'],cue=i+1,before=e['opts'][0],after=s))
    for row in rows:row[2]=' '.join(row[2].split())
    if sep:
        for i,e in enumerate(read(f'turn/{k}.json')):
            z=read(f'binary/{k}-{i:02}.json')
            if z['decision']!='new'or z['confidence']<80:continue
            p=e['part']
            if not e['whole'] or e['conf']<.36 or e['t1']-e['t0']<150:continue
            if p in f.key(context(rows,e['start']-1700,e['end']+1700)):continue
            if e['t1']<e['start']-80 or e['t0']>e['end']+80:continue
            wh=read(f"decode/wh/{e['key']}.json")[e['sp']]
            options=[''.join(w[2]for w in wh[x:y]).strip() for x in range(len(wh))for y in range(x+1,len(wh)+1)]
            opt=next((s for s in options if f.key(s)==p),None)
            if not opt:continue
            def span(z):return max(0,min(e['t1'],z[1])-max(e['t0'],z[0]))
            j=max(range(len(rows)),key=lambda j:span(rows[j]))
            row=rows[j]
            if span(row)<.4*(e['t1']-e['t0']) or '\n'in row[2] or row[1]-row[0]>4400:continue
            row[2]+='\n- '+opt
            used.append(dict(kind='second',id=i,cue=j+1,before='',after=opt,stem=e['key'],ms=[e['t0'],e['t1']]))
    return rows,used
if __name__=='__main__':
 for k in read('validation.json'):
    for sep,v in [(False,'Dual'),(True,'ASR34')]:
        rows,used=resolve(k,sep)
        print(k,v,len(used))
        for u in used:
            if v=='ASR34':print(u['kind'],u['cue'],rows[u['cue']-1][2][:65])
