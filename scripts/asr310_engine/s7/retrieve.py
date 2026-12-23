from local import *
clues=re.compile('제목|주인공|웹툰|드라마|작품|소설|작가|장르|영화|시즌|노래|가수|앨범|브랜드|아이돌|멤버|MBTI|엠비티아이|이름|신곡|별명|이라[고는]|소개할',re.I)
def windows(rows):
 spans=[]
 for i,(_,s,*_)in enumerate(rows):
    if not clues.search(s):continue
    if spans and i-spans[-1][0]<22:spans[-1][1]=i
    else:spans.append([i,i])
 return [(max(0,l-7),min(len(rows),h+16))for l,h in spans]
def go(task):
 k,l,h=task
 t=read(k+'.voices.json')[l:h]
 def fn():
    ans=ask("""先把下面对话当谜题来解。它在说哪个具体作品、人物或缩写？若有多个，逐个从剧情、背景及发音同时推断。再看这些名称是否真的以近音伪装成了毫不相干的普通词或人名，尤其重复出现的词。不要将一句描述换成作品名，只能换音近的实体本身。已正确的名字不改，不够像、不确定宁可留空。列出最可信的最多4个，给出精确行号和原字。回答 JSON {"evidence":"对话中要找的实体与具体线索","edits":[[行号,"韩语原词","正确的韩语原词","title/name/term","读音与上下文依据"]]}。""",[[i,s]for i,s,*_ in t],850)
    return ans if isinstance(ans,list)else ans['edits']
 return cache(f'clue/{k}-{l}.json',fn)
if __name__=='__main__':
 jobs=[(k,l,h)for k in meta for l,h in windows(read(k+'.voices.json'))]
 print(len(jobs))
 parallel(go,jobs)
