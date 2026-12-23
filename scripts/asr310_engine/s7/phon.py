from repeated import *
def sound(t):
 out=''
 for c in norm(t):
    if '가'<=c<='힣':
        n=ord(c)-44032
        out+='ggnddrmbbss.jjcgdbh'[n//588].strip('.')
        out+=('a','e','ya','ye','o','e','yo','ye','o','wa','we','we','yo','u','wo','we','wi','yu','u','ui','i')[n//28%21]
        out+=['','g','g','gs','n','nj','nh','d','r','g','m','b','rs','d','b','h','m','b','bs','d','d','x','d','d','g','d','b','d'][n%28]
    else:out+=c
 return out
def near(x,y):return max(phone(x,y),sim(sound(x),sound(y)))
def guess(j):
 k,i,s,words=j
 def fn():
    return ask("""查韩流影视和流行文化知识，按前缀完成作品标题。提供的是听写词、与原音头两个音节同音的线索（不是答案）。假设这是剧名、影视或作品而不是普通词，列出5个真实存在的韩文作品名及中文名。尽量从该前缀开始。只返回JSON数组 [[韩文名,中文名]]，不要造标题。""",dict(听写=s,前缀=words),500)
 return cache(f'resolve2/{k}-{i}-{s}.json',fn)
if __name__=='__main__':
 jobs=[]
 for k in meta:
    for s,(i,_) in generate(k).items():
        ws=read(f'repeat2/{k}-{i}-{s}.json')
        pre=sorted(set(norm(w)[:2] for w in ws if type(w)==str and norm(w)!=s and near(s[:2],w[:2])>=.58))
        if pre:jobs.append((k,i,s,pre))
 print(jobs);parallel(guess,jobs)
