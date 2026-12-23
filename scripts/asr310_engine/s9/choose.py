from dedup import *
def propose():
 votes=reports()
 for key,n,c,e in jobs():
    s=norm(c);hits,l,h=timestamp(e,n,s)
    if len(hits)<3 or not any(i%2 for i in hits)or not any(not i%2 for i in hits):continue
    if h-l<100 or len(s)>10 or re.search(r'(.{1,4})\1',s):continue
    if not re.fullmatch('[가-힣]+',s)or not context(e,0):continue
    local=norm(''.join(t for i,t in context(e,2600)))
    if simple(s) in simple(local):continue
    k=e['k'];i=locate(e,l,h);rows=baseline(k)
    sign=voiced(e,1-n)
    approval=[r for r in votes if r[0]==key and s in norm(r[4])]
    if not approval:continue
    strong=len(hits)>=4 and e['strength'][n]>.7 and any(j>=4 for j in hits)
    if not strong and not e['distinct']:continue
    if any(s in simple(t)for t in reco(e,1-n)):continue
    reason=None
    out=rows[i][2]
    delta=''
    # Anchor to an already transcribed part of this turn instead of duplicating it.
    for idx,t in context(e,0):
        x,loc,_,_=flatten([[0,0,t]])
        if '\n'in t:continue
        match=SM(None,x,s,autojunk=False).find_longest_match()
        u,v,size=match
        if size<2 or size==len(s)or v+size<len(s) and v==0:continue
        if simple(x[u:u+size]) in ('그거','그런','그냥'):continue
        st=loc[u][1];en=loc[u+size-1][1]+1
        if st and t[st-1].isalnum() or en<len(t)and t[en].isalnum():continue
        if v+size<len(s)and u+size<len(x):continue
        if v and s[:v]in local[max(0,local.find(s[v:v+size])-v-2):local.find(s[v:v+size])]:continue
        delta=s[:v]+s[v+size:]
        if any(delta in t for t in reco(e,1-n)):continue
        if len(delta)==1 and (u==0 or len(hits)<6):continue
        if len(delta)>=2 and delta in local:continue
        i=idx;reason='extend'
        out=t[:st]+c.rstrip('.?!')+t[en:]
        break
    if not reason:
        if not any(r[2]=='add'for r in approval)or guard(s,local) or sign<3:continue
        if '\n' in out or s in ('감사합니다','안녕하세요','구독','시청해주셔서'):continue
        if len(s)>=3 and any(s[z:z+2] in local for z in range(len(s)-1)):continue
        delta=s;reason='add';out=out+'\n- '+c
    if not overlap(l,h,*rows[i][:2]) and reason=='add':continue
    if reason=='extend' and sign<2:continue
    # A free-standing reaction is risky, prefer lexical content or a direct answer.
    reaction=re.fullmatch(r'(진짜로?|맞아(요)?|그래요|좋아요|그렇죠|네네|아니요|아정말요|그쵸|그치)',s)
    ok=strong and (reason=='extend' or not reaction)
    if reason=='extend'and re.fullmatch('[음우와아어오]+',delta):ok=False
    yield dict(k=k,key=key,i=i,method=reason,original=rows[i][2],new=out,delta=delta,stem=n,hits=hits,main=sign,ms=[l,h],safe=ok)
if __name__=='__main__':
 for p in propose():print(p['key'],p['safe'],p['original'],'=>',p['new'])
