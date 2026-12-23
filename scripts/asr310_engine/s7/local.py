from common import *
from functools import lru_cache
def jamo(t):
    return unicodedata.normalize("NFD",norm(t))
def phone(a,b):return sim(jamo(a),jamo(b))
def clean(t):return re.sub(r'(.{1,4})\1{3,}',r'\1\1',t)[:65]
@lru_cache(None)
def get(k):
    rows=base(k);d=sources(k)
    offs=[0]
    for a,b,t in rows:offs.append(offs[-1]+len(norm(t)))
    return rows,d,offs
def view(k,i):
    rows,d,x=get(k)
    alts=[]
    for m,p in d.items():
        a,b=p.interval(x[i],x[i+1])
        t=clean(p.y[a:b])
        if t and t!=norm(rows[i][2])and t not in alts and p.times[a][0]<=rows[i][1]+850 and p.times[b-1][1]>=rows[i][0]-850:alts.append(t)
    return [i,rows[i][2],*alts]
def glossary_terms(k):
    rows,d,x=get(k);g=norm(''.join(t for a,b,t in rows))
    words=[]
    for item in read(f'memory/{k}.json').get('terms',[]):
        word=item.get('word','')
        if not word or len(word)>24:continue
        if any(norm(word)in s for s in [g]+[p.y for p in d.values()])or any(norm(a)in g and phone(word,a)>=.47 for a in item.get('aliases',[])if a):
            words.append(word)
    return words
prompt="""你是韩国综艺音频字幕的韩语母语纠错员。只查具体的词，不改句序。输入[行号,底稿,可选的其它音频解码...]。特别注意：普通词在此处若不合语义，可能是近音的韩国人名、组合成员昵称、电视剧、电影、书名、节目、品牌、专业词；用前后话题和常识还原，即使几个识别都犯同一个近音错。留意日语称呼、外来词和字母的韩文读法，保留昵称后缀和助词。查找因连读、错别字或音近造成的语病。提示词只是猜测，不能强行套用。还要查底稿相较语音有无明显多字、漏词，尤其不合理的重复。不要随意加字、润色、改人称敬语、缩略口语、真实重复或统一文风。不能翻译。返回 {"edits":[[行号,"底稿中确实出现的最小连续原词","纠正后的词","name/title/term/word/extra","简短中文语境依据"]]}。同一词重复可只提一次。无错返回空数组。不输出整句。仅限范围内，最多16处。"""
def scan(job):
    k,a,b,terms,views=job
    def fn():
        z=ask(prompt,dict(候选专词=terms,范围=[a,b-1],转写=views[max(0,a-5):b+5]),1700)
        return z if isinstance(z,list)else z['edits']
    return cache(f'local/{k}-{a}.json',fn)
if __name__=='__main__':
 jobs=[]
 for k in meta:
    v=[view(k,i)for i in range(len(base(k)))]
    write(f'{k}.voices.json',v)
    terms=glossary_terms(k)
    jobs.extend((k,a,min(a+32,len(v)),terms,v)for a in range(0,len(v),32))
 print(len(jobs));parallel(scan,jobs);print('complete')
