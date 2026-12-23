from dialog import *
rebuild="""对每个独立目标片段重建韩语口语。当前是较可靠的先前转写。短窗为两种新解码(前后多听了0.5秒)，混音为4个全片/滑窗ASR，两路分轨为同一时间内分离的两人，每人四次转写，分轨可能串音幻听。前后句只用于判断，不可再加入。仅修复有独立证据的漏答、抢话、语气词乱补和近音错字；按照发声先后和语义还原完整短句，别拆开同个人的话。不要用书面语代替口语，不要任意删反应、重复、助词。专名留给专门模块。无把握不输出。返回 {"edits":[[原数字编号,"修改后的完整当前韩语，不同人用|分开","missing或order或fix或echo","简短证据"]]}，不改的不列。"""
def process(job):
 k,j,data=job
 out=cache(f'proposals/{k}-{j}.json',lambda:ask(rebuild,data,1300))
 return len(out['edits'])
if __name__=='__main__':
 jobs=[]
 for k in meta:
    p=cache(f'packets/{k}.json',lambda:packets(k))
    print(k,len(p))
    jobs.extend((k,j,p[j:j+7]) for j in range(0,len(p),7))
 print(len(jobs),sum(parallel(process,jobs)))
