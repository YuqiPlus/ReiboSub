from evidence import *
def duplicate(s,local):
 s=simple(norm(s));local=simple(norm(local))
 if s in local:return True
 if len(s)>=3 and any(s[i:i+3]in local for i in range(len(s)-2)):return True
 if len(s)==2 and s[0]==s[1]:return True
 return False
def guard(s,local):
 return duplicate(s,local) or any(sim(s,local[i:i+h])>=.78 for h in range(max(2,len(s)-1),len(s)+2) for i in range(len(local)-h+1))
def locate(e,l,r):
 return max(context(e,0),key=lambda a:overlap(*baseline(e['k'])[a[0]][:2],l,r))[0]
