from pairs import *
prompt="""韩语母语逐字听写。每项为[窗口key, 当前字幕列表[行号,文字],允许修改行号,两个人声轨道，每个轨道有[新分离两种识别，旧分离多种识别]]。基于两轨独立发言检查字幕：优先补掉的短问答；其次修复A的句末被B承接时吞掉的词或尾音、说话内容明显错认。主讲者的话不能算成新的第二人，近音异写、前后字幕已有、纯附和、笑声、问候幻觉、冗余语气词、单纯敬语转换不采纳。两个新识别一致最可靠。不得添加证据外的人名和内容。不改正确部分。返回{"edits":[["key",行号,证据轨道0或1,"被替换的精确原文子串，整条独立补充则空串","仅需填入的韩语词或短语","before/after/fix","简短理由"]]}。fix为局部替换，before/after为另一人独立发言放在当前行前或后。不确定整项略去。"""
def task(z):
 k,i,b=z
 return cache(f'votes/{k}-{i}.json',lambda:ask(prompt,b,1200))
if __name__=='__main__':
 for k in meta:
    p=Path(k+'-pairs.json')
    assert not (not p.exists()), "upstream evidence missing"
    data=[show(e) for e in read(p)if select(e)]
    res=parallel(task,[(k,i,data[i:i+6])for i in range(0,len(data),6)])
    print(k,len(res),sum(len(r['edits'])for r in res))
