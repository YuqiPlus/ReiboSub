from local import *
special="""당신은 한국어 예능 방송 자막을 전문으로 하는 한국인 편집자다. 한글 자동 전사에서 '말은 되지만 대화 주제상 엉뚱한 말'로 인식된 고유명사, 제목, 별명, 브랜드, 외래어, 전문어를 소리와 문맥으로 복원하라. 작품을 맞히는 대화라면 앞뒤에서 말한 줄거리와 비슷한 발음의 실제 작품명을 찾아라. 인물은 호칭과 반복된 별명으로 추적하라. 제목의 일부가 일상적인 조사나 동사처럼 들릴 수 있다. 분야 약자는 알파벳으로, 존칭/애칭의 접미사와 조사는 그대로 살려라. 줄임말을 풀거나 말을 새로 만들지 마라. 비슷한 소리가 없는 지식 추측, 이미 정상인 표현, 문어체 교정은 금지. 대화의 주제와 발음이 모두 일치해야 한다. 출력은 오직 {"edits":[[번호,"해당 행에 있는 짧은 원문","바른 표기","name/title/term","판단 근거 (간단히)"]]} 형식. 같은 오류는 한 번만, 최대 12개."""
def one(task):
 k,n=task
 r=read(k+'.voices.json')
 def fn():
    ans=ask(special,[[i,t]for i,t,*_ in r[max(0,n-9):n+56]],1400)
    return ans if isinstance(ans,list) else ans['edits']
 return cache(f'entities/{k}-{n}.json',fn)
if __name__=='__main__':
 todo=[(k,n)for k in meta for n in range(0,len(base(k)),48)]
 print(len(todo))
 parallel(one,todo)
