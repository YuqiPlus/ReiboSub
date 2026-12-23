from gaps import *
blind={s[0]:s[1:] for p in sorted(Path('blind').glob('*.json'))for s in read(p)['r']if len(s)==3}
def jobs():
 for e in bank():
    key=e['key']
    local=norm(''.join(t for i,t in context(e)))
    for n,c in enumerate(blind.get(key,[])):
        s=norm(c or '')
        if not 2<=len(s)<=16 or s in local or re.fullmatch('[아어네오와으응하음]+',s):continue
        if sum(s in t for t in reco(e,n))<2:continue
        if any(s in t for t in reco(e,1-n)):continue
        yield key,n,c,e
def packets():
 for key,n,c,e in jobs():
    yield [key,n,c,context(e),context(e,0),brief(e)[2]]
prompt="""复原韩语两人的重叠语音。每条为[编号,待查人声轨号,独立解码的短语,上下文,与声音重叠的原文行,两个声道的六次转写]。判断该短语是否为漏掉的第二人回应、被识别错的插话或者原有半句话的缺字，禁止重复近义、主讲者和前后句。若原行中有一部分，必须替换而不是追加。排除纯噪音，敬语差异、嗯啊等单字不修改。禁止顺手修正其他细节。逐条返回{"r":[["编号",与声音重叠的行号,"add/replace/skip","被替换的原文连续短语，add时空串","仅需补入的韩语短语，须有声轨原词","中文理由"]]}。add表示加在原行后，replace表示原位补全或纠错。证据不够则skip。"""
def job(z):
 i,b=z
 return cache(f'affirm/{i}.json',lambda:ask(prompt,b,1400))
if __name__=='__main__':
 d=list(packets());print(len(d))
 parallel(job,[(i,d[i:i+5])for i in range(0,len(d),5)])
