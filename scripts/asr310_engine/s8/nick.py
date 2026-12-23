from lab38 import *
def induce(k):
    a,b=[read(f'cast/{k}-{j}.json') for j in (0,1)]
    corpus='\n'.join(s for _,_,s in base(k))
    people={x['name']for x in a}&{x['name']for x in b}
    stable={n for n in people if re.search(r'(?<![가-힣])'+re.escape(n)+r'(입니다|예요|이에요)',corpus)}
    suffixes=Counter(re.findall(r'(?<![가-힣])[가-힣]{2,4}(짱|쨩)',corpus))
    if not stable or sum(suffixes.values())<3:return {}
    adj='쨩' if suffixes['쨩'] else '짱'
    forms={};shorts={}
    for n in sorted(stable):
        if len(n)<3:continue
        for rep in re.findall(r'(?<![가-힣])([가-힣]{2})\1\s*'+re.escape(n),corpus):
            if near(rep,n[-2:])>=.54:
                forms[rep+rep]=n[-2:]*2
                shorts[n]=n[-2:]
    for t in set(re.findall(r'(?<![가-힣])([가-힣]{2,4})(?=[짱쨩])',corpus)):
        choices={v for v in shorts.values() if len(t)==len(v) and near(v,t)>=.55 and (ord(t[-1])-44032)%28==(ord(v[-1])-44032)%28}
        if t in stable:canonical=t
        elif len(choices)==1:canonical=next(iter(choices))
        else:continue
        for suffix in ('짱','쨩','씨'):
            forms[t+suffix]=canonical+(adj if suffix!='씨'else suffix)
        if t!=canonical and re.search(r'(?<![가-힣])'+t+'씨',corpus):forms[t]=canonical
    for x in a:
        for src,tgt in x['pairs']:
            if any(tgt==n+'짱' for n in stable) and any(src in str(y['pairs'])and tgt in str(y['pairs']) for y in b):
                forms[src]=tgt[:-1]+adj
    return {x:y for x,y in forms.items()if x in corpus and x!=y}
def rename(t,m):
    if not m:return t
    return re.sub(r'(?<![가-힣])(?:'+'|'.join(sorted(map(re.escape,m),key=len,reverse=True))+')',lambda x:m[x[0]],t)
if __name__=='__main__':
    for k in meta:print(k,induce(k))
