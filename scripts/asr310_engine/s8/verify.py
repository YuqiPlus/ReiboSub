from dialog import *
from difflib import SequenceMatcher
def edits(k):
    data=read(f'packets/{k}.json')
    for j in range(0,len(data),7):
        p=Path(f'proposals/{k}-{j}.json')
        if not p.exists():continue
        d=dict(data[j:j+7]);seen=set()
        for r in read(p)['edits']:
            if len(r)<2 or not str(r[0]).isdigit():continue
            i=int(r[0]);t=r[1]
            if i not in d or i in seen or not isinstance(t,str):continue
            seen.add(i)
            x=d[i];s=x['当前']
            if not norm(t) or norm(s)==norm(t)or sim(norm(s),norm(t))<.48:continue
            yield i,dict(**x,提议=t)
rule="""你是韩语母语听写验收员。已定稿的当前韩语对比提议。保护口语原貌，尤其助词、感叹和重复，不可书面化。只在提议明显更好且得到不同模型/分轨相互印证、不属于前后句、不是窗口截断和幻听时投赞成。忽略标点。检查具体字词和上下文逻辑，语义不通的和串音不要采纳。不要改人名。逐项返回{"votes":[[数字编号,1或0,"核心理由15字内"]]}，1是明确更好，0表示不确定或更差。"""
def review(z):
    k,b,data=z
    return cache(f'votes/{k}-{b}.json',lambda:ask(rule,data,1500))
if __name__=='__main__':
    for k in meta:
        n=len(read(f'packets/{k}.json'))
        assert not (len(list(Path('proposals').glob(k+'-*')))<(n+6)//7), "upstream evidence missing"
        data=list(edits(k))
        print(k,len(data))
        parallel(review,[(k,b,data[b:b+8])for b in range(0,len(data),8)])
