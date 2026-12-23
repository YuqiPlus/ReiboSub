"""Reflow Chinese dialogue inside one cue. A reviewer can select, never write, text."""
from collections import Counter
import json
from pathlib import Path
import re
from unicodedata import east_asian_width

from video_translate.subtitle.srt import read_srt


PROMPT = """只判定中文字幕的换行，不翻译、不改写，也不跨条移动文字。
根据 source、zh 和相邻语境判断：仅当同一人说的同一句被画面排版拆开，且两行直接连接后自然通顺时选 join。
两人对话、问答、两句独立的话、说话人标签、画面说明、歌词分行、逐行出现或消失、无法确定都选 keep。
语音检测只作辅助，不表示已确认说话人。只返回 {"decisions":[{"id":整数,"action":"join或keep","confidence":0到100整数}]}，每个候选一次。"""

_MARKED = re.compile(r'[\[\]［］【】<>♪♫]|^\s*(?:[-–—•▶]|.{1,16}[:：)）]|[「『“])', re.M)
_END = re.compile(r'[。.!?？！…～~]$')
_BREAK = re.compile(r'(?=但是|不过|所以|因为|然后|而且|如果|其实|可是|還是|還有|还是|还有|其實|不過|因為|然後)')
MAX_WIDTH = 40  # Half-width cells: approximately 20 full-width characters.
_GROUP = r'(?:\[[^\[\]\n]+\]|［[^［］\n]+］|【[^【】\n]+】)'
_CAPTION = re.compile(rf'{_GROUP}(?:[ \t]*{_GROUP})*')
_TRAILING = re.compile(rf'(?P<gap>[ \t]*)(?P<caption>{_CAPTION.pattern})$')


def is_caption(line):
    """Only whole caption lines, not '[speaker] dialogue' or inline asides."""
    return bool(_CAPTION.fullmatch(line.strip()))


def continuous_captions(original, target, changes, audit):
    """Lock a visible overlay across SRT slices, not across separate scenes.

    Pair complete bracket-only lines in display order. Inline speaker tags,
    duplicate labels, ambiguous translations and dialogue are never rewritten.
    """
    runs, active = [], {}
    for n, (src, dst) in enumerate(zip(original, target)):
        if n and abs(original[n-1].end - src.start) > .0011:
            active = {}
        lines = changes.get(dst.index, dst.text).splitlines()
        keys = [s.strip() for s in src.text.splitlines() if is_caption(s)]
        slots = [i for i, s in enumerate(lines) if is_caption(s)]
        if len(keys) != len(slots) or len(set(keys)) != len(keys):
            active = {}
            continue
        current = {}
        for key, slot in zip(keys, slots):
            if key not in active:
                runs.append([])
                active[key] = runs[-1]
            run = current[key] = active[key]
            run.append((dst, slot, lines[slot]))
        active = current
    for run in runs:
        if len({text for _, _, text in run}) < 2:
            continue
        # Use total exposure, not the number of slices caused by other lines.
        # Ties keep the first rendering. Never invent a new translation.
        durations = Counter()
        for cue, _, text in run:
            durations[text] += round(1000 * (cue.end - cue.start))
        winner = durations.most_common(1)[0][0]
        for cue, slot, text in run:
            if text == winner:
                continue
            lines = changes.get(cue.index, cue.text).splitlines()
            lines[slot] = winner
            changes[cue.index] = '\n'.join(lines)
            audit.setdefault('caption_consistency', []).append(
                dict(id=cue.index, before=text, after=winner, run=[q.index for q, _, _ in run]))


def captions_first(original, translated):
    """Keep short inline captions inline, and stack whole captions before speech."""
    if not any(_TRAILING.search(s.strip()) or _CAPTION.match(s.lstrip()) for s in original.splitlines()):
        return translated
    captions, dialogue = [], []
    for line in translated.splitlines():
        if is_caption(line):
            captions.append(line)
            continue
        suffix = _TRAILING.search(line)
        if suffix:
            text = line[:suffix.start()]
            if '\n' not in translated:
                return suffix['caption'] + suffix['gap'] + text
            captions.append(suffix['caption'])
            line = text
        dialogue.append(line)
    return '\n'.join(captions + dialogue)


def fixed_lanes_ass(cues):
    """Use the same lane planner and font as standard library exports."""
    from dataclasses import replace
    from .stable_lanes import stable_ass

    return stable_ass(replace(c, text=captions_first(c.text, c.text)) for c in cues)


def width(text):
    return sum(2 if east_asian_width(c) in 'FWA' else 1 for c in text)


def wrap(text):
    """Only break at a clear clause boundary; don't hard-cut names or words."""
    if not MAX_WIDTH < width(text) <= 2 * MAX_WIDTH:
        return text
    points = [m.start() for m in _BREAK.finditer(text) if m.start() and text[m.start()-1] not in '，,。']
    choices = [(text[:i], text[i:]) for i in points]
    valid = [(a, b) for a, b in choices if max(width(a), width(b)) <= MAX_WIDTH
             and min(width(a), width(b)) >= 10]
    if not valid:
        return text
    return '\n'.join(min(valid, key=lambda pair: abs(width(pair[0])-width(pair[1]))))


def _evidence(source):
    if source.get('pipeline') != 'hybrid23':
        return [], []
    trace = json.loads(Path(source['trace']).read_bytes())
    turns = []
    if source.get('speech_timing'):
        turns = json.loads(Path(source['speech_timing']).read_bytes())['turns']
    return trace['spans'], turns


def _continuity(cue, spans, turns):
    a, b = round(cue.start * 1000), round(cue.end * 1000)
    names = {name for lo, hi, name in turns if name and min(hi, b)-max(lo, a) >= 100}
    if len(names) > 1:
        return False
    if spans:
        active = [s for s in spans if s['a'] < b and a < s['b']]
        if not active or any(s['role'] != 'D' or (s['a'], s['b']) != (a, b) for s in active):
            return False
    return True


def _join(lines):
    # Don't glue two English words or split a number at a Chinese line break.
    left, right = lines
    if left[-1].isascii() and left[-1].isalnum() and right[0].isascii() and right[0].isalnum():
        return left + ' ' + right
    return left + right


def _approved(response, batch):
    decisions = response.get('decisions') if isinstance(response, dict) else None
    if not isinstance(decisions, list) or not all(isinstance(q, dict) for q in decisions):
        return set()
    ids = [q.get('id') for q in decisions]
    if not all(type(i) is int for i in ids) or Counter(ids) != Counter(c['id'] for c in batch):
        return set()
    return {q['id'] for q in decisions if set(q) == {'id', 'action', 'confidence'}
            and q['action'] == 'join' and type(q['confidence']) is int and 90 <= q['confidence'] <= 100}


def reflow(source, target, review, audit):
    from .dialogue_overlap import review_overlap
    original = read_srt(Path(source['path']))
    if len(original) != len(target) or any((x.index, x.start, x.end) != (y.index, y.start, y.end)
                                          for x, y in zip(original, target)):
        return {}  # Existing structural verification handles mismatched files.
    changes = review_overlap(source, original, target, review, audit)
    adjusted = []
    for raw, cue in zip(original, target):
        current = changes.get(cue.index, cue.text)
        ordered = captions_first(raw.text, current)
        if ordered != current:
            changes[cue.index] = ordered
            adjusted.append(cue.index)
    if adjusted:
        audit['captions_first'] = adjusted
    continuous_captions(original, target, changes, audit)
    try:
        spans, turns = _evidence(source)
    except (OSError, KeyError, ValueError, TypeError):
        return changes
    candidates, joins, wrapped_ids = [], {}, []
    captions = set(source.get('mixed_provenance', {}).get('screen_cue_ids', []))
    for n, (raw, cue) in enumerate(zip(original, target)):
        if cue.index in changes or cue.index in source.get('protected_ids', ()):
            continue
        text = cue.text
        if cue.index in captions or not re.search(r'[一-鿿]', text) or _MARKED.search(text) or _MARKED.search(raw.text):
            continue
        if '\n' not in text and width(text) <= MAX_WIDTH:
            continue
        lines = text.splitlines()
        if (len(lines) > 2 or len(raw.text.splitlines()) > 2
                or any(_END.search(line) for line in lines[:-1] + raw.text.splitlines()[:-1])
                or not _continuity(raw, spans, turns)):
            continue
        # The same line continuing across an adjacent cue may be an independent
        # overlay. Keep its baseline stable even when its companion changes.
        neighbors = [i for i in (n-1, n+1) if 0 <= i < len(target)]
        if any(set(raw.text.splitlines()) & set(original[i].text.splitlines())
               or set(lines) & set(target[i].text.splitlines()) for i in neighbors):
            continue
        if len(lines) == 1:
            wrapped = wrap(text)
            if text != wrapped:
                changes[cue.index] = wrapped
                wrapped_ids.append(cue.index)
            continue
        if (any(not line.strip() for line in lines) or lines[0] == lines[1]
                or width(_join(lines)) > MAX_WIDTH):
            continue
        joins[cue.index] = _join(lines)
        candidates.append(dict(id=cue.index, source=raw.text, zh=text,
                               before=target[n-1].text[:150] if n else '',
                               after=target[n+1].text[:150] if n+1 < len(target) else ''))
    audit.update(candidates=list(joins), wrapped=wrapped_ids, joined=[])
    if review is None:
        return changes
    for offset in range(0, len(candidates), 20):
        batch = candidates[offset:offset+20]
        try:
            accepted = _approved(review(PROMPT, batch), batch)
        except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError) as exc:
            audit['skipped'] = type(exc).__name__
            break
        for i in sorted(accepted):
            changes[i] = joins[i]
            audit['joined'].append(i)
    return changes
