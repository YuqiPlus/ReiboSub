from common import *
import judge as j
j.prompt="""한국 예능 방송 자막 교정. 각 항목은 음성인식 결과와 현재 문장, 다른 구간의 용례, 대체문을 제공한다. 음성과 의미를 비교하여 의미상 틀린 낱말만 고쳐라. 앞뒤 설명으로 실명/작품명/브랜드 또는 뜻이 명확하고 음도 유사하다면 다른 음성 엔진의 철자가 모두 틀려도 교정할 수 있다. 인명, 호칭, 조사를 지키고 문법을 다듬거나 입말을 문어체로 고치지 말 것. 별명/다른 화자의 단어를 지우지 말 것. 금액, 사실관계나 숫자를 추측하지 말 것. 단순 필러/준말/영어 표기 통일이면 유지. JSON {"votes":[[id,번호,확신도,"영어분류"]]}만 출력. 번호는 0=현재 표현 유지, 1=대체문 적용. 확신도0~100. 분류 name,title,term,word,grammar,noise,style 중 하나."""
def jobs(k):
 cases=read(f'{k}.jobs.json');rows=base(k)
 for i,t in enumerate(cases):
    vote=Path(f'votes/{k}-{i}.json')
    if not vote.exists():continue
    n,c,cat=read(vote)
    if n<=0 or c<80:continue
    ix,l,h=t['idx'],t['l'],t['h']
    op=t['options'][n-1];y=op['y']
    current=rows[ix][2]
    other=[s for m,(_,_,s)in enumerate(rows)if m!=ix and len(t['old'])>=2 and (t['old'] in norm(s) or y and y in norm(s))]
    proposed=current[:l]+'【'+y+'】'+current[h:]
    msg={'현재':t['msg']['前后文'],'다른구간':other[:3],'전사':t['msg']['语音'],'备选':[proposed]}
    yield Path(f'checks/{k}-{i}.json'),msg
if __name__=='__main__':
 Path('checks').mkdir(exist_ok=True)
 seq=[item for k in meta for item in jobs(k)]
 print(len(seq))
 parallel(j.job,[seq[i:i+6]for i in range(0,len(seq),6)])
 print(len(list(Path('checks').glob('*'))))
