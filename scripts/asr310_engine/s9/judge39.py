from lab39 import *
prompt="""韩语多人谈话逐字听写，审查漏掉的第二人话语。每条为[窗口编号,[[字幕序号,当前正文]...],两条人声，每条六个转写，依次为短分轨whisper/qwen、宽窗w/q、重新分轨w/q]。分轨可能漏字、串音、换人，遇到主讲者的一部分不能当另一个人的插话；近音异写视为已有。只在两个不同转写明确听到另一个人完整的问答、承接词或独立反应，且和邻句不重复时允许补入；不要补嗯、啊、笑声等噪声。若插话已经混在主稿里但错听，用原片段替换修正。绝不可改无关字、创造没听见的新词。返回{"items":[["窗口编号",目标字幕序号,第二人轨号0或1,"要替换的原稿连续片段或空串","对应的第二人韩语原话","before或after或replace","中文简短依据"]]}。before/after相对目标字幕整句。只给有把握的改动，每窗口至多一项，跳过其余。"""
def worth(e):
 local=norm(''.join(s for i,s in context(e)))
 for tr in e['tracks']:
    opts=[norm(clean(w))for w in tr]
    for i,s in enumerate(opts):
        for j in range(len(s)-1):
            t=s[j:j+2]
            if t not in local and re.search('[가-힣]',t) and not re.fullmatch('[어음아으오응하네와]+',t)and sum(t in w for w in opts)>=2:return True
 return False
def process(job):
 k,j,data=job
 return cache(f'judge/{k}-{j}.json',lambda:ask(prompt,data,1600))
if __name__=='__main__':
 for k in meta:
    assert not (len(list(Path('decode/wh').glob(k+'-*')))<2*len(list(Path('condition').glob(k+'*.npy')))), "upstream evidence missing"
    bank=cache(f'bank/{k}.json',lambda:list(align(k)))
    data=[brief(e) for e in bank if worth(e)]
    print(k,len(bank),len(data))
    res=parallel(process,[(k,j,data[j:j+6])for j in range(0,len(data),6)])
    print('proposed',sum(len(z.get('items',[]))for z in res))
