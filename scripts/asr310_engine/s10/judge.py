from fix import *
rules=["""한국어 구어체 자막 검수. 각 건은 문맥과 두 음원의 새/구 분리 전사, 현재, 후보를 담는다. 명백히 누락된 독립된 화자의 응답, 확실한 어휘 오류, 두 사람이 겹쳐 끊긴 구문이 정확하게 복원되었을 때만 승인. 이름, 추측, 말투, 조사 교체 및 불필요한 덧붙임은 불허. 현재가 의미상 자연스러우면 교체하지 말 것. """,
"""你审核韩语听写。原句很可靠，但两人同时说话时短问答可能会丢、词尾可能被另一人截断。只有当新分轨两路证据和前后文都支持，原稿明显错或有独立第二声部未收录，才批准。不得用现有短语异写或串音给字幕增加第二人。单纯风格、助词调整一律拒绝。"""]
def vote(z):
 n,j,d=z
 return cache(f'confirm/{n}-{j}.json',lambda:ask(rules[n]+' JSON {"votes":[[id, 0 or 1, "简短理由"]]} 1=accept.',d,900))
if __name__=='__main__':
 d=[]
 for ix,(tag,e,i,s,t) in enumerate(candidates()):
    rows=original(e['k'])
    d.append(dict(id=ix,context=[r[2]for r in rows[max(0,i-3):i+4]],new=e['new'],old=e['old'],current=s,proposal=t))
 parallel(vote,[(n,j,d[j:j+4])for j in range(0,len(d),4)for n in (0,1)])
