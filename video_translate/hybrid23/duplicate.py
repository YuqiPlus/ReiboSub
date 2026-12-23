"""Independent coverage decisions, separate from choosing the best transcript."""
from __future__ import annotations

from collections import Counter
import re

from .evidence import norm, sim


COVERAGE = """独立核对韩语节目同屏两条记录的归属。screen 是持续显示的一行画面字，
audio 是当前完整发言。前后发言、Qwen(q)、Whisper(wh)、声纹仅供参考。
问题不是哪条更准，而是若只留本条 audio，是否完整保留 screen 所说的话？
same：同一次发言，信息相同（允许敬语、改写、小幅近音错字）。
part：screen 是本条 audio 表达过的片段，无额外信息。
extra：画面另有信息、跨邻句、强调概括、配字，或人名/否定/数量等冲突。
distinct：两个人、不同发言、重复说了两次。uncertain：不能确定。
举例：‘나도 왔어’和‘저도 왔습니다’在同一次发言可判same；若两人各说一次选distinct。
‘드디어 우승’与‘우승했어요’画面多了终于，不能仅因词相似删画面。
对每项返回 {"decisions":[{"id":整数,"action":"same|part|extra|distinct|uncertain",
"confidence":0到100整数,"reason":"简述依据"}]}，不要改写原文。"""


def review_pairs(checks, rows, speech, ask):
    by_order = {r['order']: r for r in rows}
    pending = []
    for c in checks:
        if (c.get('vote') != 'prefer_audio' or not c.get('same_line')
                or len(c['witnesses']) != 1 or c['status'] != 'kept'):
            continue
        r = by_order[c['witnesses'][0]]
        a, b = c['a'], c['b']
        speakers = sorted({s for l, h, s, *_ in speech.get('turns', [])
                           if min(b, h) - max(a, l) >= 150})
        item = dict(id=c['id'], audio=c['t'], screen=r['t'], context=c['context'],
                    audio_ms=[a,b], screen_ms=[r['a'],r['b']], speakers=speakers,
                    captions=c.get('captions', []))
        for k in ('wh', 'q'):
            item[k] = ' '.join(t.strip() for l,h,t,*_ in speech.get(k, [])
                               if a-150 <= (l+h)/2 <= b+150)[:250]
        c['speaker_count'] = len(speakers)
        pending.append((c,item))
    calls = 0
    for i in range(0, len(pending), 10):
        batch = pending[i:i+10]
        calls += 1
        try:
            response = ask(f'coverage-{i}', COVERAGE, {'items': [x for _,x in batch]})
        except (RuntimeError, OSError, ValueError, ImportError, TypeError, KeyError):
            break
        votes = response.get('decisions') if isinstance(response, dict) else None
        if (not isinstance(votes, list) or not all(isinstance(v, dict)
                and type(v.get('id')) is int for v in votes)
                or Counter(v['id'] for v in votes) != Counter(c['id'] for c,_ in batch)):
            continue
        by_id = {v['id']: v for v in votes}
        for c, _ in batch:
            v = by_id[c['id']]
            score = v.get('confidence')
            if (v.get('action') in ('same', 'part', 'extra', 'distinct', 'uncertain')
                    and type(score) is int and 0 <= score <= 100):
                c['coverage_vote'] = dict(action=v['action'], confidence=score,
                                          reason=str(v.get('reason', ''))[:180])
    return calls


def protected(text):
    return bool(re.search(r'[\n\[\]【】♪♫]|^\s*[-–—▶]|^.{1,15}[:：]', text))


def compatible(a, b):
    def facts(t):
        return re.findall(r'\d+|못|않|없|아니|말고|안(?=\s|돼|되|해)', t)
    return not protected(a) and not protected(b) and facts(a) == facts(b)


def confirmed_copy(c, row):
    """Never infer semantic equivalence from same_line (only OCR persistence)."""
    vote = c.get('coverage_vote', {})
    if (c.get('vote') != 'prefer_audio' or not c.get('same_line')
            or c.get('multiple') or c.get('speaker_count') != 1
            or vote.get('confidence', 0) < 90 or row['role'] != 'D'
            or row.get('source') or len(row['ids']) != 1
            or not compatible(c['t'], row['t'])):
        return False
    a, b = norm(c['t']), norm(row['t'])
    shared = min(c['b'], row['b']) - max(c['a'], row['a'])
    if (min(len(a),len(b)) < 5 or shared < .65 * min(c['b']-c['a'],row['b']-row['a'])
            or c['overlap'] < .32):
        return False
    if vote['action'] == 'same':
        return sim(a, b) >= .69 and len(b) <= 1.2 * len(a)
    if vote['action'] != 'part' or len(a) <= len(b):
        return False
    return (b in a or any(sim(a[i:i+len(b)], b) >= .86
                          for i in range(len(a)-len(b)+1)))
