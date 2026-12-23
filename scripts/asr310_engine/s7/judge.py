from common import *
prompt="""韩语母语音频校对。只校正【】里的词，不错不改。输入是前后文、四次语音识别局部（可能只到半个词）和备选。综合本集主题、韩语发音、作品剧情、固定词和语法核查。疑似人名要保留爱称后缀和助词；如果题材、读音都吻合，即使语音都错也可修复知名的专名。口语与书面语、不同缩略、同义改写、语气词不要动。只要底稿合理就优先保留。不要根据序号偏好某项。返回JSON {"votes":[[编号,选择,把握分,"类型"]]} 每个输入一个，选择=0保留、1开始的正整数对应备选编号，分数0~100；类型限定 name/title/term/word/grammar/noise/style。"""
def job(batch):
 todo=[(p,d)for p,d in batch if not p.exists()]
 for it in range(2):
    if not todo:return
    try:
        z=ask(prompt,[dict(id=i,**d)for i,(p,d)in enumerate(todo)],850)
        for row in (z if isinstance(z,list)else z['votes']):
            if not isinstance(row,list)or len(row)<4:continue
            i,n,c,cat=row[:4]
            if type(i)!=int or not 0<=i<len(todo) or type(n)!=int or type(c)!=int:continue
            p,d=todo[i]
            if not p.exists()and 0<=n<=len(d['备选'])and 0<=c<=100:write(p,[n,c,cat])
    except Exception as e:
        if 'QuotaExceeded' in str(e):raise RuntimeError('quota')from None
    todo=[(p,d)for p,d in todo if not p.exists()]
 if len(batch)>1:
    for part in todo:job([part])
 elif todo:print('unresolved',todo[0][0])
if __name__=='__main__':
 Path('votes').mkdir(exist_ok=True)
 seq=[(Path(f'votes/{k}-{i}.json'),t['msg'])for k in meta for i,t in enumerate(read(k+'.jobs.json'))]
 parallel(job,[seq[i:i+9]for i in range(0,len(seq),9)])
 print(len(list(Path('votes').glob('*'))))
