from split import *
def admit(j,v,c,broad=False):
    t=j["ops"][v["pick"] if v["pick"]>=0 else c['pick']]
    n=len(t['exact']);u=len(t['like']);s=t['s']
    both=v['pick']>=0 and c['pick']==v['pick']
    if j['type']=='split':
        # Voice distinctness is a small bonus only, never a veto.
        score=n*.8+u*.5+int(t['distinct'])*.25+.01*(c['p']+v['p'])
        if not both:
            if not (c['pick']==0 and n>=3 and len(s)==2 and c['p']>=90 and (broad or n==4)):return 'split_conflict'
        if s.endswith(('제가','저는','내가','나는','같은','그리고','하면')):return 'partial'
        if not any(x in t['exact'] for x in (0,2)):return 'weak'
        if n==1 and (len(s)<6 or u<4 or not both):return 'single'
        if max(cover(s,norm(t0))for t0 in j['msg']['另轨'])>.69:return 'leak'
        if score<4.45:return 'weak'
        return 'use'
    b=t['b']
    if min(v['p'],c['p'])<78 or not both:return 'uncertain'
    if not s:
        if n<4 or len(b)<2 or (not broad and b*2 not in norm(j['msg']['本句'])):return 'uncertain_repeat'
        return 'use'
    if b and len(s)<=len(b)+1:
        if broad and n>=3 and min(v['p'],c['p'])>=85:return 'use'
        return 'preserve'
    if len(s)==1:return 'tiny'
    if not b and u>=3 and (n>=2 or len(s)>=2 and not t['against']):return 'use'
    if not b and n==2 and (broad or len(s)>=3):return 'use'
    if b and u==4 and len(s)-len(b)>=3:return 'use'
    if broad and n>=2 and u>=2:return 'use'
    return 'weak'
