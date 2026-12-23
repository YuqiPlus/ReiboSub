from candidates import *
def changes():
 for e in events():
    k=e['k']
    for j in (0,1):
        w,q=multi(e,j)
        if len(w)<3 or w in context(e):continue
        for i in e['active']:
            a,b,s=original(k)[i]
            x,loc,_,_=flatten([[a,b,s]])
            if len(x)<3:continue
            for tag,l,r,u,v in SM(None,x,w,autojunk=False).get_opcodes():
                if tag!='replace' or not (1<=r-l<=4 and 1<=v-u<=5):continue
                left=0
                while left<l and left<u and x[l-1-left]==w[u-1-left]:left+=1
                right=0
                while r+right<len(x)and v+right<len(w) and x[r+right]==w[v+right]:right+=1
                if max(left,right)<2 or left+right<2:continue
                src=x[l:r];dest=w[u:v]
                if src in w or dest in x or dest not in q:continue
                if (left and not u) or (right and not l):continue
                st=loc[l][1];en=loc[r-1][1]+1
                if not re.fullmatch('[가-힣]+',dest)or ' 'in s[st:en]or '\n'in s[st:en]:continue
                if u==0 and st>0 or v==len(w)and en<len(s)and s[en].isalnum():continue
                if (v==len(w)and r<len(x)) and r-l>1:continue
                support=sum(dest in norm(t)for t in e['old'][j])
                yield e,i,j,s,s[:st]+dest+s[en:],src,dest,left,right,support
if __name__=='__main__':
 for e,i,j,s,t,u,v,l,r,p in changes():print(e['key'],i,u,v,l,r,p,t)
