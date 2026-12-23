"""Offline Hybrid 1.0 experiment. Does not read a reference subtitle or project manifest."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from video_translate.ocr4.evidence import save
from video_translate.ocr4.export import layout
from video_translate.ocr4.lines import tracks
from video_translate.ocr4.review import PROMPT, packets, parse, review
from video_translate.ocr4.runner import stages
from video_translate.utils.timecode import format_srt_time

from .fusion import combine, segments, voice_turn
from .visual import playback


def read(path):
    return json.loads(path.read_bytes())


def output(data, duration, dest):
    dest.mkdir()
    save(dest / "tracks.json", data)
    counts = {}
    for name, rows in [
        ("voice", layout(data["voice"], [])),
        ("dialogue", layout(data["track"], [])),
        ("caption", layout([], data["caps"])),
        ("combined", layout(data["track"], data["caps"])),
        ("play", playback(data)),
    ]:
        counts[name] = len(rows)
        with (dest / f"{name}.ko.srt").open("x", encoding="utf8") as out:
            last = 0
            for i, r in enumerate(rows, 1):
                if not last <= r["l"] < r["h"] <= duration or not r["t"].strip():
                    raise ValueError(f"invalid {name} interval {i}")
                a, b = [format_srt_time(r[k] / 1000) for k in ("l", "h")]
                out.write(f"{i}\n{a} --> {b}\n{r['t']}\n\n")
                last = r["h"]
    stats = dict(
        counts=counts,
        decisions=Counter(r["status"] for r in data["arbitration"]),
        duplicates=len(data["duplicates"]),
        reviewed=data.get("reviewed", 0),
        sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.iterdir() if p.is_file()},
    )
    save(dest / "sealed.json", stats)
    print(dest, counts, stats["decisions"], stats["duplicates"], flush=True)


def replay(path, dest, base=None, *, screen_only=False, allow_empty_screen=False):
    speech = read(path / "speech.json")
    props = path / "proposals.json"
    roles = path / "voice_roles.json"
    data = combine(
        read(path / "screen.json")["lines"],
        speech,
        read(path / "decisions.json"),
        base=base,
        roles=read(roles) if roles.exists() else {},
        proposals=read(props) if props.exists() else None,
        screen_only=screen_only,
    )
    if screen_only:
        # Keep the voice evidence for auditing, never as a displayed cue.
        for lane in ("track", "caps"):
            data[lane] = [r for r in data[lane] if r["source"] == "screen"]
        if not allow_empty_screen and not data["track"] and not data["caps"]:
            raise ValueError("未检出可保留的内嵌字幕；仅内嵌模式不会用语音替代。")
    output(data, speech["duration"], dest)


INSTRUCTION = (
    PROMPT
    + """
附加的 voice 是整片独立打轴后的语音段 [编号,起,止,听写]，与画面不是一一对应。
逐个判断其作用，最后另输出一行 V 编号 类别：A=值得单独保留的发言，D=已有同义画面对白覆盖，
M=歌词、配乐、起哄、笑声、听写幻觉或噪声，U=不确定。每个编号各一行，不能自行改编号。
口语没完全写上屏时用A；简短感叹配字不代表整句，不可用D替代。
逐句核对开头、后半句及再次发言，前半句有字幕不能判整段D。画面概述或吐槽不算同义对白。
"""
)


def parse_review(text, packet):
    import re

    votes, adds = parse(text, packet)
    allowed = {row[0] for row in packet["voice"]}
    roles = {int(i): v for i, v in re.findall(r"(?m)^V\s*(\d+)\s+([ADMU])\s*$", text) if int(i) in allowed}
    return votes, (adds, roles)


def prepare(prefix, folder, llm):
    folder.mkdir()
    q, wh = [read(Path(str(prefix) + s)) for s in (".q.json", ".wh.json")]
    duration = q["duration"]
    if duration != wh["duration"]:
        raise ValueError("两路音频长度不一致")
    lines, logos = tracks(Path(str(prefix) + ".jsonl"), duration, 4)
    turns, stems = [read(Path(str(prefix) + s)) for s in (".turns.json", ".sep.json")]
    speech = dict(q=q["words"], wh=wh["words"], turns=turns, stems=stems, duration=duration)
    save(folder / "speech.json", speech)
    save(folder / "screen.json", dict(lines=lines, removed=logos))
    voice = [voice_turn(run, speech) for run in segments(speech)]
    tasks = list(packets(lines, q["words"], wh["words"], turns, stems, duration))
    for task in tasks:
        a, b = task["core"]
        task["voice"] = [[i, v["l"], v["h"], v["t"]] for i, v in enumerate(voice) if a <= v["l"] < b]
    save(folder / "packets.json", tasks)
    decisions = []
    roles = {}
    print(
        f"{len(lines)} OCR tracks, {len(voice)} speech turns; {len(tasks) if llm else 0} review batches",
        flush=True,
    )
    if llm:
        for votes, extra in review(tasks, folder / "review", prompt=INSTRUCTION, parser=parse_review):
            additions, choices = extra or ([], {})
            decisions.append([votes, additions])
            roles.update(choices)
    save(folder / "voice_roles.json", roles)
    save(folder / "decisions.json", decisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--video", type=Path)
    src.add_argument("--raw", type=Path, help="OCR4 raw file prefix")
    src.add_argument("--evidence", type=Path, help="read-only evidence folder")
    parser.add_argument(
        "--review", action="store_true", help="send text-only OCR/ASR batches to configured OCR model"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--screen-only", action="store_true")
    parser.add_argument("--allow-empty-screen", action="store_true",
                        help="Allow an empty screen lane when paired with an independent ASR file")
    args = parser.parse_args()
    if args.evidence and args.review:
        parser.error("--evidence reuses existing reviews")
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    folder = args.evidence
    if args.video or args.raw:
        prefix = args.raw or root / "raw"
        if args.video:
            env = dict(
                os.environ,
                HF_HUB_OFFLINE="1",
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
                PATH=str(Path(sys.executable).parent) + os.pathsep + os.getenv("PATH", ""),
            )
            for label, cmd in stages(args.video.resolve(strict=True), root, review=False):
                if "video_translate.ocr4.evidence" in cmd:
                    break
                print(label, flush=True)
                subprocess.run(cmd, env=env, check=True)
        folder = root / "evidence"
        prepare(prefix, folder, args.review)
    replay(folder, root / "result", screen_only=args.screen_only, allow_empty_screen=args.allow_empty_screen)


if __name__ == "__main__":
    main()
