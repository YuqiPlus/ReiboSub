from fusion import *
rule="""당신은 보수적인 한국어 구어체 감수자다. 当前 원문과 提议 후보를 비교해 원문에 명백한 오류가 있을 때만 수정한다. 둘 다 자연스러운 표현, 간투사/조사/축약/어미 차이, 표현 취향, 의미가 달라지는 추측, 이웃 발화의 중복, 이름 추측은 전부 제외한다. 원문이 명백히 깨진 구문, 동음이의어, 겹쳐 말한 다른 사람의 실종된 질문/응답, 어절 중간에 잘못 삽입된 중복만 고친다. 앞뒤 내용과 발음 근거를 필히 확인하라. 다른 부분까지 바꾸는 경우 거절. 결과 {"fix":[[번호,"명확한 오류의 이유"]]} 수정이 꼭 필요한 경우만."""
def audit(z):
 k,j,d=z
 return cache(f'need/{k}-{j}.json',lambda:ask(rule,d,900))
if __name__=='__main__':
 jobs=[]
 for k in meta:
    d=dict(edits(k));pairs=[(i,d[i])for i,t,h in proposals(k)]
    jobs.extend((k,j,pairs[j:j+6])for j in range(0,len(pairs),6))
 print(len(jobs),sum(len(a['fix'])for a in parallel(audit,jobs)))
