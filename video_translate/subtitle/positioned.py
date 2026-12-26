"""Sidecar-only localized overlays. Input is the reconciled bilingual master, not raw detections."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from statistics import median

from video_translate.hybrid23.content_review import line_at
from video_translate.hybrid23.evidence import Evidence, nearby, norm, sim, split
from video_translate.hybrid23.layout import header, stamp
from video_translate.subtitle.srt import read_srt


def _parts(trace, original, translated):
    from video_translate.agent.track_continuity import parts

    paired = trace.get("dialogue_audit", {}).get("engine") == "asr310"
    slots = parts(trace, original, translated) if paired else []
    for i, (src, dst) in enumerate(zip(original, translated, strict=True)):
        a, b = round(src.start * 1000), round(src.end * 1000)
        if (src.start, src.end) != (dst.start, dst.end) or b <= a or stamp(a) == stamp(b):
            raise ValueError(f"第 {src.index} 条中外文时间轴不匹配或无有效时长")
        if slots and slots[i]:
            for (_, ids, role, text), zh in slots[i].items():
                left, right = split(text), split(zh)
                if len(left) == len(right) == len(ids) > 1:
                    for sid, ko, translation in zip(ids, left, right):
                        yield src.index, a, b, ko, translation, (sid,)
                else:
                    yield src.index, a, b, text, zh, ids
        else:
            left, right = split(src.text), split(dst.text)
            if len(left) == 1:
                right = [dst.text]
            if len(left) != len(right):
                # Never redistribute a combined translation among guessed speakers.
                yield src.index, a, b, src.text, dst.text, None
                continue
            for ko, translation in zip(left, right):
                yield src.index, a, b, ko, translation, ()


def _anchor(spans, ids, text, a, b):
    if ids is None or not text.strip():
        return None
    matches = []
    for s in spans:
        overlap = min(b, s["b"]) - max(a, s["a"])
        if overlap <= 0 or (ids and s["id"] not in ids):
            continue
        score = sim(text, s["t"]) if norm(text) else int(text.strip() == s["t"].strip())
        if score < (.81 if len(norm(text)) >= 5 else 1):
            continue
        matches.append((score, overlap, s))
    matches.sort(key=lambda z: z[:2], reverse=True)
    if not matches or len(matches) > 1 and matches[0][:2] == matches[1][:2]:
        return None
    return matches[0][2]


def _region(evidence, text, a, b, point):
    hits = []
    for ms, boxes in nearby(evidence, a, b):
        candidates = list(boxes)
        if point and (line := line_at(boxes, point)):
            candidates.append(line)
        best = None
        for box, raw, confidence in candidates:
            l, t, r, d = box
            if not (0 <= l < r <= 960 and 0 <= t < d <= 540 and confidence >= .45):
                continue
            if point and not (l-32 <= point[0] <= r+32 and t-20 <= point[1] <= d+20):
                continue
            score = sim(raw, text) if norm(text) else int(raw.strip() == text.strip("[] "))
            if score < (1 if len(norm(text)) < 4 else .74 if point else .92):
                continue
            if not best or score > best[0]:
                best = score, box
        if best:
            hits.append((ms, best[1]))
    if not hits:
        return None, "weak"
    box = [round(median(v)) for v in zip(*(x[1] for x in hits))]
    l, t, r, d = box
    if d-t > 145 or (r-l)*(d-t) > 960*540*.15:
        return box, "oversize"
    if len(hits) < 2:
        return box, "weak"
    stable = [rect for _, rect in hits if max(abs(x-y) for x, y in zip(rect, box)) <= max(10, .48*(d-t))]
    if len(stable) < max(2, .75*len(hits)):
        return box, "moving"
    return [max(0, min(x[0] for x in stable)-3), max(0, min(x[1] for x in stable)-2),
            min(960, max(x[2] for x in stable)+3), min(540, max(x[3] for x in stable)+2)], "located"


def compose(trace, evidence, original, translated):
    """Recover stable line lifetimes before estimating rectangles, not per SRT state."""
    from video_translate.ocr4.lines import fixed_regions, match, key

    logos = fixed_regions(evidence.samples)
    if logos:
        def fixed(rect, text):
            l, t, r, b = rect
            return any(abs((l+r)/2-x*32) < 38 and abs((t+b)/2-y*24) < 25
                       and abs(r-l-width*48) < 54 and match(key(text), logo) >= .49
                       for (x, y, width), logo in logos.items())

        # Exclude persistent graphics before joining OCR boxes into a line.
        evidence = Evidence([(ms, [q for q in boxes if not fixed(q[0], q[1])])
                             for ms, boxes in evidence.samples])
    runs, last = [], {}
    for cue, a, b, ko, zh, ids in _parts(trace, original, translated):
        s = _anchor(trace["spans"], ids, ko, a, b)
        point = s.get("xy") if s else None
        voice = bool(s and (s.get("source") == "asr310" or not point and s["role"] == "D"))
        role = "speech" if voice else "note" if ko.startswith("[") or s and s["role"] == "C" else "dialogue"
        sid = s["id"] if s else None
        k = sid, role, ko, zh
        prev = last.get(k)
        if sid is not None and prev and prev["end"] == a:
            prev["end"] = b
            prev["cues"].append(cue)
            continue
        row = dict(start=a, end=b, ko=ko, text=zh, span=sid, role=role, anchor=point, cues=[cue])
        runs.append(row)
        last[k] = row

    for row in runs:
        if row["role"] == "speech":
            row.update(box=None, status="audio")
        elif row["span"] is None and (trace.get("spans") or "\n" in row["ko"]):
            row.update(box=None, status="unmapped")
        else:
            box, status = _region(evidence, row["ko"], row["start"], row["end"], row["anchor"])
            row.update(box=box, status=status)
        if not row["box"] and row["anchor"] and row["role"] != "speech":
            x, y = row["anchor"]
            row.update(box=[x-12, y-12, x+12, y+12], status="anchor")
    return runs


def _touches(rect, other):
    return min(rect[2], other[2]) > max(rect[0], other[0]) and min(rect[3], other[3]) > max(rect[1], other[1])


def _place(rows, *, bound=False, transparent=False, layout_chooser=None, fixed_screen=False):
    """Localized dialogue first, then off-screen voices in a free bottom lane."""
    from video_translate.agent.viewing_layout import _default_measure
    from video_translate.agent.stable_lanes import DEFAULT_FONT_SIZE
    from video_translate.hybrid23.layout import wrap
    from .inplace.bound_layout import anchored, fit
    from .inplace.outline_layout import place

    measure = _default_measure()
    placed = []
    previous_speech = None
    for row in sorted(rows, key=lambda z: (not z["box"], z["start"])):
        if fixed_screen and row["box"]:
            placed.append(row)
            continue
        concurrent = [p for p in placed if p["end"] > row["start"] and p["start"] < row["end"]]
        occupied = [p["rect"] for p in concurrent]
        text = row["text"].translate(str.maketrans("", "", "[]【】［］")).strip()
        if not text:
            raise ValueError("字幕仅含分类符号")
        if row["box"]:
            l, t, r, d = [2*v for v in row["box"]]
            tile = row.get("tile") is not None
            solid = row.get("status", "located") in ("located", "moving", "recovered")
            fs = min(185 if tile else 84, max(44, round((d-t)*1.08)))
            flat = text.replace("\n", "")
            fs = min(fs, max(38, int((r-l+(-26 if tile else 50))*DEFAULT_FONT_SIZE/max(measure(flat), 1))))
            if transparent:
                place(row, flat, fs, concurrent, measure, chooser=layout_chooser)
                placed.append(row)
                continue
            if bound and anchored(row):
                fit(row, [p.get("ink", p["rect"]) for p in concurrent], flat, fs, measure)
                placed.append(row)
                continue
            width = max(r-l if solid else 0, round(measure(flat)*fs/DEFAULT_FONT_SIZE)+20)
            height = max(d-t if solid else 0, fs+2)
            x = max(width//2, min(1920-width//2, (l+r)//2))
            y = max(height//2, min(1080-height//2, (t+d)//2))
            rect = [x-width//2, y-height//2, x+width//2, y+height//2]
            # Opaque plates share layer 0. Slightly overlapping plate margins
            # are safe if the two actual text areas (layer 1) stay separate.
            inner = [rect[0]+5, rect[1]+6, rect[2]-5, rect[3]-6]
            if width <= 1920 and not any(
                _touches(inner, [p[0]+5, p[1]+6, p[2]-5, p[3]-6]) for p in occupied
            ):
                row.update(rect=rect, x=x, y=y, size=fs, display=flat, mask=solid)
                placed.append(row)
                continue
            # Try the nearest baseline at the same x before giving up on
            # positioning. Do not cover another track to make space.
            for dy in range(8, 153, 8):
                for yy in (y-dy, y+dy):
                    bounds = [x-width//2, yy-fs//2-2, x+width//2, yy+fs//2+2]
                    if (bounds[0] >= 0 and bounds[2] <= 1920 and bounds[1] >= 0 and bounds[3] <= 1080
                            and not any(_touches(bounds, other) for other in occupied)):
                        row.update(rect=bounds, x=x, y=yy, size=fs, display=flat, mask=False, status="nearby")
                        break
                if row.get("status") == "nearby":
                    break
            if row.get("status") == "nearby":
                placed.append(row)
                continue
            row["status"] = "collision"
        if not row["box"] and (transparent or (bound and row["role"] == "speech")):
            from .inplace.bound_layout import lower_lane
            if transparent:
                row.pop("ink", None)
            near = previous_speech and 0 <= row["start"] - previous_speech["end"] <= 700
            previous_x = previous_speech["x"] if near else 960
            if not lower_lane(row, text, concurrent, measure, optional=transparent, previous_x=previous_x):
                place(row, text, 60, concurrent, measure)
            previous_speech = row
            placed.append(row)
            continue
        lines = [s for line in text.splitlines() for s in wrap(line, 24)]
        height = 68*len(lines)+6
        half = min(945, round(max(map(measure, lines))*68/DEFAULT_FONT_SIZE/2)+20)
        for bottom in range(1040, height-1, -10):
            rect = [960-half, bottom-height, 960+half, bottom]
            if not any(_touches(rect, other) for other in occupied):
                row.update(rect=rect, x=960, y=bottom-height//2, size=68, display="\n".join(lines), mask=False)
                placed.append(row)
                break
        else:
            raise ValueError(f"第 {row['cues']} 条没有安全的摆放空间，未删减任何文字")


def render(rows, video=None, *, independent_masks=False, outline_only=False, typography="classic",
           layout_chooser=None):
    if typography not in ("classic", "fit", "accent"):
        raise ValueError("Unknown in-place typography")
    if typography != "classic" and not (outline_only and independent_masks):
        raise ValueError("Automatic sizing requires positioned outline subtitles")
    for row in rows:
        for field in ("accent", "scale_x", "outline_width", "layout_warning", "layout_choice"):
            row.pop(field, None)
    if independent_masks:
        from .inplace.bound_layout import anchored
        from .inplace.boundaries import verify

        if video:
            verify([r for r in rows if anchored(r)], video)
    _place(rows, bound=independent_masks, transparent=outline_only, layout_chooser=layout_chooser)
    if typography != "classic":
        from .inplace.typography import fit_tracks, sample_colors
        fit_tracks(rows)
        if typography == "accent" and video:
            sample_colors(rows, video)
    for row in rows:
        if outline_only:
            row.update(mask=False, outline_only=True)
            row.pop("palette", None)
        else:
            row.pop("outline_only", None)
    if typography != "classic" and rows:
        # The first pass reserves space for speech while fitting the print.
        # Settle its final position against the actual scaled ink, as on replay.
        return reflow_speech(rows)
    return _serialize(rows, video, independent_masks, outline_only, typography)


def reflow_speech(rows):
    """Reposition only the voice lane of a previously fitted outline edition."""
    if not rows or not all(r.get("outline_only") and not r.get("mask") for r in rows):
        raise ValueError("人声重排需要已有的透明原位字幕")
    for row in rows:
        if not row["box"]:
            row.pop("layout_warning", None)
    _place(rows, bound=True, transparent=True, fixed_screen=True)
    return _serialize(rows, None, True, True, "accent" if any(r.get("accent") for r in rows) else "fit")


def _serialize(rows, video, independent_masks, outline_only, typography):
    from .inplace.bound_layout import validate
    from .inplace.typography import paint
    from .soft_plates import plate, sample

    if independent_masks:
        validate(rows)
    if video and not outline_only:
        sample(rows, video)
    lines = [header(1920, 1080).replace("[Script Info]", "[Script Info]\n; ReiboSub-Positioned: 1")
             .replace("Noto Sans CJK KR", "Noto Sans CJK SC")]
    partners = {p["sid"]:p for p in rows if p.get("sid")}
    for row in rows:
        if independent_masks and row.get("original_print_partner"):
            other = partners.get(row["original_print_partner"])
            if other and (row["start"], row["end"]) == (other["start"], other["end"]):
                row.update(mask=False,display=row["ko"],status="original_print")
                continue
        # Never round a verified edge past the first frame at its new timestamp.
        a, b = (stamp(row[k] - (row[k] % 10 if k in row.get("edge_check", {}) else 0))
                for k in ("start", "end"))
        if row["mask"]:
            lines.append(plate(dict(row,rect=row['plate']) if independent_masks and 'plate' in row else row, a, b))
        text = row["display"].replace("{", "｛").replace("}", "｝").replace("\\", "＼").replace("\n", r"\N")
        style = r"\b1\bord4\1c&HDCFAFF&\3c&H102C54&" if row.get("tile") else r"\bord3\blur0.7"
        if outline_only:
            border = max(4, min(9, round(row["size"] * (0.09 if row["box"] else 0.065))))
            border = row.get("outline_width", border)
            style = rf"\b1\shad0\bord{border}\1c&HFFFFFF&\3c&H000000&"
            if typography == "accent" and row.get("accent"):
                text = paint(text, row["accent"])
        lines.append(f"Dialogue: 1,{a},{b},Base,RS_{row['role']},0,0,0,,"
                     f"{{\\an5\\pos({row['x']},{row['y']})\\fs{row['size']}{style}}}{text}\n")
    return "".join(lines)


def to_bcc(source, destination):
    """Experimental keypad zones, not an exact pixel conversion or burned-in mask."""
    from collections import defaultdict
    from video_translate.models import SubtitleCue
    from .convert import _parse_ass_time, _strip_ass_text, _write_bcc

    groups = defaultdict(list)
    for line in source.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        fields = line.split(",", 9)
        if len(fields) != 10:
            raise ValueError("原位 ASS 事件不完整")
        if fields[4] == "RS_Mask":
            continue
        match = re.search(r"\\pos\((\d+),(\d+)\)", fields[9])
        if not match:
            raise ValueError("原位 ASS 缺少坐标")
        x, y = map(int, match.groups())
        text = _strip_ass_text(fields[9])
        if fields[4] == "RS_note" and not text.startswith(("[", "【")):
            text = f"[{text}]"
        start, end = map(_parse_ass_time, fields[1:3])
        if not (0 <= start < end < float("inf")) or not text or x > 1920 or y > 1080:
            raise ValueError("空字幕或无效时长")
        groups[start, end, fields[4]].append((y, x, text))

    events = defaultdict(list)
    for (start, end, role), block in groups.items():
        # Do not split a two-line sentence across the horizontal midline.
        anchor = None
        for y, x, text in sorted(block):
            if not anchor or abs(anchor[0]-y) > 140 or abs(anchor[1]-x) > 320:
                anchor = y, x
            location = (7 if anchor[0] < 540 else 1) + min(2, anchor[1] // 640)
            events[location].append((start, end, y, x, text))

    # Only combine simultaneous lines in the same region. Never export paths as dialogue.
    output = []
    for location, rows in events.items():
        changes = defaultdict(list)
        for i, (a, b, *_) in enumerate(rows):
            changes[a].append((i, True))
            changes[b].append((i, False))
        active = set()
        last = None
        for at in sorted(changes):
            if active:
                if len(active) > 24:
                    raise ValueError("同区域重叠字幕过多，无法安全转换")
                texts = [rows[i][4] for i in sorted(active, key=lambda i: rows[i][2:4])]
                output.append((last, at, location, "\n".join(texts)))
            for i, enter in changes[at]:
                (active.add if enter else active.remove)(i)
            last = at
    cues, locations = [], {}
    for i, (a, b, loc, text) in enumerate(sorted(output), 1):
        cues.append(SubtitleCue(i, a, b, text))
        locations[i] = loc
    destination.parent.mkdir(parents=True, exist_ok=True)
    _write_bcc(cues, destination, locations=locations)



def export(source, translation, raw, destination, trace=None, *, video=None, review_splits=False):
    from .convert import convert_subtitle_file

    original, translated = read_srt(source), read_srt(translation)
    if not original or len(original) != len(translated):
        raise ValueError("必须提供条数和时间均对应的原文与未排版译稿")
    data = json.loads(trace.read_bytes()) if trace else {"spans": []}
    evidence = Evidence.load(raw)
    rows = compose(data, evidence, original, translated)
    destination.mkdir(parents=True, exist_ok=False)
    reviews = []
    if review_splits:
        from scripts.asr_review_agent import llm_json
        from .split_tiles import review

        def ask(prompt, items):
            return llm_json(destination, "tile-words", "ocr_source_refinement", prompt, {"items": items})

        reviews = review(rows, evidence, ask)
    text = render(rows, video)
    ass = destination / "positioned.zh.ass"
    ass.write_text(text, encoding="utf-8-sig")
    (destination / "positions.json").write_text(json.dumps(
        dict(ocr_canvas=[960, 540], canvas=[1920, 1080], rows=rows, split_reviews=reviews),
        ensure_ascii=False, indent=2), encoding="utf-8")
    convert_subtitle_file(ass, output_format="bcc")
    return rows


if __name__ == "__main__":
    from collections import Counter

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, help="Sample colors locally for feathered masks")
    parser.add_argument("--review-splits", action="store_true", help="Review split words with the configured text model")
    for name in ("source", "translation", "raw", "trace", "destination"):
        parser.add_argument("--"+name, type=Path, required=name != "trace")
    print(Counter(r["status"] for r in export(**vars(parser.parse_args()))))
