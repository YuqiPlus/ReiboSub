from lab38 import *
prompts=[
"""从自动听写中找出在场人物的自我介绍、互相称呼、被提到的人物。特别注意同一人全名、末两音节的小名，朋友间的爱称，日韩称呼，以及名字紧接助词时的连读。在音频里有些昵称连叫两次甚至被写成其他人名。不要增加姓名中本来没说出的音节。只为有充分上下文证据的人物输出对应关系，别猜身份。对每位人物提取原话中的多个错误称呼及应写的正确口语形式；保留全称和简称区别。""",
"""한국어 예능 자막 자동 인식에서 잘못 들린 호칭을 추론하세요. 등장 인물이 자기소개에 사용하는 이름, 친구가 부르는 별명이나 짧은 이름, 뒤에 붙는 일본식 애칭과 한국어 경칭을 구분하세요. 실제 발음 길이를 유지하세요. 비슷한 발음으로 여러 번 나오는 경우와 붙여 쓴 호칭에 유의하세요. 내용으로 확인 안 되는 이름, 작품 속 등장인물 추정, 문체 교정은 하지 마세요."""]
fmt="""只返回 JSON {"people":[{"name":"韩文主称呼","short":["昵称"],"proof":[字幕编号],"pairs":[["转录实际出现的错称呼","替换后的韩语称呼"]]}]}。承载格助词不写进pairs。只写有依据的韩语名，不要职业身分解释，最多8人。"""
def infer(job):
 k,i=job
 text='\n'.join(f'{n}: {t}'for n,(_,_,t)in enumerate(base(k)))
 def fn():
    data=ask(prompts[i]+fmt,text,1800)
    return data if type(data)==list else data['people']
 return cache(f'cast/{k}-{i}.json',fn)
if __name__=='__main__':
 parallel(infer,[(k,i)for k in meta for i in range(len(prompts))])
