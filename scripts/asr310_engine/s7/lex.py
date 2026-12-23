from phon import *
def short(a,b):
 while len(a)>1 and len(b)>1 and a[-1]==b[-1]:
    a=a[:-1];b=b[:-1]
 return a,b
def learn(k):
 rows,d,off=get(k)
 x=flatten(rows)[0]
 lex=defaultdict(set)
 def add(a,b,src):
    if not all(isinstance(z,str)for z in (a,b)):return
    a=norm(a);b=norm(b)
    if not a or not b or a==b or a not in x or max(len(a),len(b))>16:return
    if not re.fullmatch('[a-z가-힣0-9]+',b):return
    if a.endswith(('짱','쨩','씨','님'))and not b.endswith(('짱','쨩','씨','님')):b+=a[-1]
    # Match the full surface form before trimming any common syllables.
    if a==b or abs(len(a)-len(b))>3:return
    if min(len(a),len(b))>=2 and near(a,b)<.34 and not b.isascii():return
    lex[a,b].add(src)
 for folder in ('local','entities','clue'):
    for p in sorted(Path(folder).glob(k+'-*.json')):
        for e in read(p):
            if isinstance(e,list) and len(e)>=3:add(e[1],e[2],folder)
 for e in read(f'memory/{k}.json')['terms']:
    for a in e.get('aliases',[]):add(a,e['word'],'lexicon')
 for s,(i,t)in generate(k).items():
    path=Path(f'resolve2/{k}-{i}-{s}.json')
    if path.exists():
        for v in read(path):
            if isinstance(v,list)and len(v)>=1 and near(s,v[0])>=.42 and s not in norm(v[0]):add(s,v[0],'completion')
 # Compare frequent candidate syllables with phonetic neighbours in each episode.
 return lex
def spans(k):
 rows,d,off=get(k);x,loc,ts,bounds=flatten(rows)
 pool=defaultdict(set)
 for (a,b),ss in sorted(learn(k).items()):
    for m in re.finditer(re.escape(a),x):
        i,j=m.span()
        if loc[i][0]!=loc[j-1][0]:continue
        if i not in bounds and j not in bounds and len(a)<3:continue
        if len(a)==1 and len(ss)<2 and not any(p.cut(i,j)==b for p in d.values()):continue
        pool[i,j,b].update(ss)
 return pool
