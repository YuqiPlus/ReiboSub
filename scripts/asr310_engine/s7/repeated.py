from retrieve import *
def generate(k):
 rows=read(k+'.voices.json')
 out={}
 for l,h in windows(rows):
    for i,t,*_ in rows[l:h]:
        for s in re.findall(r'([가-힣]{3,8})\1',norm(t)):
            if s in out:continue
            text=' '.join(v for _,v,*_ in rows[max(0,i-13):i+4])
            text=re.sub(r'\s*'.join(s),' [MASK] ',text)
            out[s]=[i,text]
 return out
def one(task):
 k,s,i,text=task
 def fn():
    z=ask("""한국어 음성 퀴즈입니다. [MASK]가 반복되는 이유를 추론하세요. 반복된 말은 제목을 알아맞히고 외치는 장면일 수 있습니다. 바로 앞에서 묘사한 줄거리나 뜻에 맞고, 첫 음절부터 읽는 소리가 유사한 한국어 작품명, 고유명사 등을 최대 6개 제시하세요. 단순 맞장구라면 빈 목록. 원음은 잘못된 음성 표기이므로 띄어쓰기나 철자 대신 연음, 받침과 발음의 유사성을 고려하세요. 답변은 {"words":["한국어 단어"]}""",dict(대화=text,발음=s),350)
    return z if isinstance(z,list)else z['words']
 return cache(f'repeat2/{k}-{i}-{s}.json',fn)
if __name__=='__main__':
 jobs=[(k,s,i,t)for k in meta for s,(i,t)in generate(k).items()]
 print(len(jobs));parallel(one,jobs)
