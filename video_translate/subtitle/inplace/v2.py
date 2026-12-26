"""Automatic Korean in-place subtitles; never consume a prior translated track."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from video_translate.hybrid23.context import SceneReview
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.vision import VisualReview

from .__main__ import export
from .finish import assemble
from .inventory import inventory
from .proof import proof
from .review import glossary, resolve, tile_pairs
from .scan import scan
from .tiles import refine_tiles


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=1)


def read(path):
    return json.loads(path.read_bytes())


def scene_map(video, root, ev, rows, voices):
    def ask(name, prompt, payload):
        return VisualReview(video, 4, checkpoint=root / "visual").semantic(
            prompt, payload
        )

    events = sorted(
        [(r["start"], "D" if r["role"] == "dialogue" else "C", r["ko"]) for r in rows]
        + [(r["l"], "A", r["t"]) for r in voices]
    )
    review = SceneReview(ev, {}, video.stem, ask)
    overview = review._outline(events)
    if not overview.get("summary"):
        raise ValueError("Missing scene context")
    return overview


def prepare(video, root, raw, tracks, terms, workers, detections=None, *, checkpoint=None, binding=None):
    root.mkdir(parents=True, exist_ok=False)
    if checkpoint and checkpoint.is_dir():
        checkpoint.rename(root / "visual")
    else:
        (root / "visual").mkdir()
    if not detections:
        scan(video, raw, root, workers)
        detections = root / "inventory.json"
    ev = Evidence.load(raw)
    if binding is None:
        rows = tile_pairs(inventory(read(detections), ev))
    else:
        rows = read(root.parent / "korean/evidence.json")["rows"]
        for i, row in enumerate(rows):
            role = row["role_check"][0]
            if role in ("note", "dialogue"):
                row["role"] = role
            edit = binding["changes"]["screen"].get(str(i))
            if edit:
                row["ko"] = edit["corrected"].strip("[]")
    voices = read(tracks)["voice"]
    overview = scene_map(video, root, ev, rows, voices)
    save(
        root / "context.json",
        {
            "overview": overview,
            "terms": terms,
            "review_sha256": binding["digest"] if binding else None,
            "corrections": binding["changes"] if binding else {},
            "video": video.resolve().as_posix(),
            "raw": str(raw.resolve()),
            "tracks": str(tracks.resolve()),
            "inventory": str(detections.resolve()),
        },
    )
    resolve(video, root, rows, terms, workers, scenes=overview, voices=voices)
    refine_tiles(rows, root, video, independent=True)
    proof(video, root, rows, ev, terms, workers, voices=voices)
    if binding:
        for row in rows:
            role = row["role_check"][0]
            verdict = row["verdict"]
            if verdict[0] != "drop" and role in ("dialogue", "note"):
                verdict[0] = role
            edit = binding["changes"]["screen"].get(str(row["id"]))
            if edit and verdict[0] != "drop":
                row["verdict"] = [verdict[0], verdict[1], edit["corrected"].strip("[]")]
    save(root / "screen-checks.json", rows)
    for r in rows:
        verdict = r["verdict"]
        if (
            len(verdict) > 2
            and isinstance(verdict[2], str)
            and verdict[2].strip()
            and verdict[0] != "drop"
        ):
            r["ko"] = verdict[2].strip()
    # Never pass a speech row through the legacy screen assembler.
    screen = assemble(rows, root, video, ev, {})
    for idx, r in enumerate(screen, 1):
        r["sid"] = idx
    from .panels import review

    save(root / "unfiltered-screen.json", screen)
    screen = review(video, root, screen, workers)
    save(root / "screen.json", screen)
    print("located", len(screen), flush=True)


def voice_master(video, hybrid, root, supplied):
    if supplied is not None:
        return supplied.resolve(strict=True)
    for cache in (hybrid, root):
        source = cache / "asr310/source.asr310.srt"
        if source.is_file():
            return source
    subprocess.run(
        [
            sys.executable,
            "-m",
            "video_translate.asr310",
            str(video),
            "--output-dir",
            str(root / "asr310"),
        ],
        check=True,
        env={**os.environ, "REIBOSUB_LOCAL_ASR_JOB": "1"},
    )
    return root / "asr310/source.asr310.srt"


def validate(rows, log):
    bottom = {row["cues"][0]: row for row in rows if not row["box"]}
    expected = [v for v in log["utterances"] if v["action"] == "bottom"]
    if len(bottom) != len(expected) or len(bottom) != sum(not r["box"] for r in rows):
        raise ValueError("Unexpected voice count")
    screen = {r["sid"]: r for r in rows if r.get("sid")}
    for entry in log["utterances"]:
        p = entry["item"]
        split = entry.get("partition")
        echo = entry.get("display_echo")
        hit = bottom.get(p["id"])
        if split:
            from video_translate.hybrid23.evidence import norm

            a, b = split["ms"]
            cut = norm(split["cut"])
            source = norm(split["source"])
            remaining = norm(split["remainder"])
            if not (
                p["ms"][0] <= a < b <= p["ms"][1]
                and (not cut or split["refs"] and source.count(cut) == 1)
                and source.replace(cut, "", 1) == remaining
                and all(
                    k in screen
                    and screen[k]["role"] == "dialogue"
                    and screen[k]["start"] < p["ms"][1]
                    and screen[k]["end"] > p["ms"][0]
                    for k in split["refs"]
                )
                and bool(remaining) == (entry["action"] == "bottom" or bool(echo))
                and (
                    not remaining
                    or (echo and echo["original"] == split["zh"]
                        and entry["action"] == "covered")
                    or hit
                    and hit["text"] == split["zh"]
                    and norm(hit["ko"]) == remaining
                )
            ):
                raise ValueError(f"Unverified speech split: {p['id']}")
        handoff = entry.get("screen_handoff")
        expected_ms = (split or p)["ms"]
        if echo:
            from .residual import key

            target = screen.get(echo["sid"])
            audit = log.get("display_echoes", {}).get(str(p["id"]), {})
            a, b = expected_ms
            if (not target or handoff or p.get("human") or echo["ms"] != expected_ms
                    or target.get("original_print_partner") or target.get("status") == "original_print"
                    or target["role"] not in ("note", "dialogue")
                    or audit.get("target") != echo["sid"] or audit.get("review", [None,None])[1] != "pass"
                    or audit["proposal"][1] != "same"
                    or key(target["text"]) != key(echo["original"])
                    or min(b,target["end"])-max(a,target["start"]) < 200):
                raise ValueError(f"Invalid visual echo: {p['id']}")
            if audit["outcome"] == "handoff":
                if (not hit or target["start"] - a < 700 or target["end"] < b - 250
                        or hit["text"] != echo["original"]):
                    raise ValueError(f"Missing voice before print: {p['id']}")
                expected_ms = [a, target["start"]]
            elif (audit["outcome"] != "covered" or entry["action"] != "covered"
                    or min(b,target["end"])-max(a,target["start"]) < .65*(b-a)):
                raise ValueError(f"Incomplete visual echo: {p['id']}")
        if handoff:
            target = screen.get(handoff["sid"])
            if (
                not target
                or target["role"] != "dialogue"
                or handoff["original_ms"] != expected_ms
                or target["start"] >= expected_ms[1]
                or target["end"] < expected_ms[1] - 250
            ):
                raise ValueError(f"Invalid screen handoff: {p['id']}")
            expected_ms = [expected_ms[0], target["start"]]
            if (expected_ms[1] - expected_ms[0] >= 700) != (
                entry["action"] == "bottom"
            ):
                raise ValueError(f"Missing early voice: {p['id']}")
        if entry["action"] != "bottom":
            continue
        if not hit or [hit["start"], hit["end"]] != expected_ms:
            raise ValueError(f"Voice lost or retimed: {p['id']}")
    for r in rows:
        if not r["text"].strip() or any(ch in r["text"] for ch in "[]【】［］"):
            raise ValueError("Invalid replacement")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("hybrid", type=Path)
    parser.add_argument("glossary", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--updated-glossary", type=Path)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--typography", choices=("classic","fit","accent"), default="classic")
    parser.add_argument("--asr310", type=Path)
    parser.add_argument(
        "--edition", type=Path, help="Write an additional edition to a fresh directory"
    )
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=4)
    parser.add_argument("--review", action="store_true", required=True)
    parser.add_argument("--stage", choices=("screen", "speech", "all"), default="all")
    a = parser.parse_args()
    root = a.destination
    terms = glossary(a.glossary)
    if a.updated_glossary:
        terms.update(
            {k: v for k, v in glossary(a.updated_glossary).items() if k in terms}
        )
    if a.stage != "speech":
        prepare(
            a.video,
            root,
            a.hybrid / "raw.jsonl",
            a.hybrid / "draft/result/tracks.json",
            terms,
            a.workers,
            a.inventory,
        )
    if a.stage != "screen":
        from .fusion import combine

        ctx = read(root / "context.json")
        if (
            ctx["video"] != str(a.video.resolve())
            or ctx["terms"] != terms
            or ctx["raw"] != str((a.hybrid / "raw.jsonl").resolve())
        ):
            raise ValueError("Screen input mismatch")
        out = a.edition or root
        if out != root:
            out.mkdir(parents=True, exist_ok=False)
        rows, log = combine(
            a.video,
            root,
            a.hybrid,
            voice_master(a.video, a.hybrid, root, a.asr310),
            a.workers,
        )
        from .speech_guard import apply
        from .residual import review

        validate(rows, log)
        rows = apply(a.video, out, a.hybrid, ctx, rows, log, a.workers)
        validate(rows, log)
        rows = review(a.video, out, a.hybrid, ctx, rows, log, a.workers)
        validate(rows, log)
        save(out / "coverage.json", log)
        export(a.video, out, rows, typography=a.typography)


if __name__ == "__main__":
    main()
