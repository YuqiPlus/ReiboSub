from gaps import *
prompt="""한국어 2인 대화의 분리된 음성 두 개를 각각 독립적으로 복원한다. 자료는 [키, [채널0의 여섯 번 인식, 채널1의 여섯 번 인식]]이다. 채널 번호는 매번 바뀐다. 인식 순서대로 기본/넓은/새로운 분리 각 Whisper,Qwen. 각 채널에서 두 번 이상 공통으로 들린 명확한 **완전한 발화 또는 짧은 맞장구**만 적어라. 질문/평서 구별. 추측, 환각, 웃음과 단독 감탄사, 번역 및 음성 바깥 내용 추가 금지. 같은 사람이 누설된 채널은 비워라. JSON {"r":[["키","0번 한국어","1번 한국어"]]} 전부 출력."""
def call(job):
 i,b=job
 return cache(f'blind/{i}.json',lambda:ask(prompt,b,1150))
if __name__=='__main__':
 data=[[e['key'],brief(e)[2]] for e in bank()if all(sum(bool(clean(w))for w in t)>=2 for t in e['tracks'])]
 print(len(data))
 parallel(call,[(i,data[i:i+9])for i in range(0,len(data),9)])
