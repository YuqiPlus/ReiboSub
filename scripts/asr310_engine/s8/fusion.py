from verify import *
from nick import induce,rename
def support(x):
 s,t=norm(x['当前']),norm(x['提议'])
 pre,post=norm(x['前']),norm(x['后'])
 raw=list(map(norm,x['短窗']+x['混音']))
 sep=[list(map(norm,tr))for bank in x['两路分轨']for tr in bank]
 def proof(term):
    return [int(term in v)for v in raw] if term else [0]*6
 strength=2
 if '\n'in x['当前'] and not re.search(r'\||\n',x['提议']):return 0
 if re.search(r'[^가-힣a-z0-9]',t) or sim(s,t)<.67:return 0
 for op,i,j,l,r in SequenceMatcher(None,s,t,autojunk=False).get_opcodes():
    if op=='equal':continue
    add=t[l:r];rm=s[i:j]
    if (rm,add) in [('거','것'),('그치','그렇지'),('그쵸','그렇죠')]:return 0
    src=s[max(i-1,0):j+1];dst=t[max(l-1,0):r+1]
    if not rm:
        if (i==0 and pre.endswith(add))or (j==len(s)and post.startswith(add))or s[:i].endswith(add)or s[j:].startswith(add):return 0
        if len(add)==1 and (i==0 or j==len(s)):return 0
    if not add and (s[:i].endswith(rm)or s[j:].startswith(rm)):return 0
    if len(dst)<2:return 0
    a=proof(dst);b=proof(src)
    linked=any(sum(dst in v for v in tr)>=2 for tr in sep)
    if sum(a)<2 and not linked:strength=min(strength,1)
    if not ((sum(a)>=3 and sum(a)>sum(b) and any(a[:2]) and any(a[::2])and any(a[1::2]))
      or (linked and sum(a)>=2 and sum(a)>=sum(b))
      or (not rm and len(add)>=3 and sum(a)>=3 and sum(a[:2]) and any(sum(add[-2:] in w for w in tr)>=3 for tr in sep))):
        strength=min(strength,1)
    if not add and sum(a)<3:return 0
    if add and not rm and (sum(a)<2 or not any(a[:2])):return 0
    if rm and add and not any(a)and not linked and len(t)==len(s):return 0
 return strength
def proposals(k):
    votes={int(i):j for f in Path('votes').glob(k+'-*')for i,j,*_ in read(f)['votes']}
    for i,x in edits(k):
        if votes.get(i) not in (1,'1'):continue
        t=re.sub(r'\s*\|\s*','\n- ',x['提议']).strip()
        yield i,t,support(x)
if __name__=='__main__':
 for k in meta:
    for i,t,h in proposals(k):
        if h:print(k,i,h,base(k)[i][2].replace('\n',' '),'=>',t)
