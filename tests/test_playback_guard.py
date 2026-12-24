import json
from dataclasses import replace
from pathlib import Path

import pytest

from video_translate.agent import playback_guard as guard
from video_translate.agent.stable_lanes import stable_ass, stable_srt, verify_rendered
from video_translate.models import SubtitleCue
from video_translate.subtitle.delivery import export_playback
from video_translate.subtitle.srt import read_srt


def example(duration=250):
    voice = {"t": "많이 쉬워졌어요", "order": 1, "role": "D", "source": "asr"}
    screen = {"t": "한결 편해졌다", "order": 2, "role": "D"}
    end = 1000 + duration
    timeline = [
        (0, 1000, [voice]),
        (1000, end, [voice, screen]),
        (end, end + 1000, [voice]),
    ]
    original = [
        SubtitleCue(i + 1, a / 1000, b / 1000, "\n".join(r["t"] for r in live))
        for i, (a, b, live) in enumerate(timeline)
    ]
    target = [
        replace(c, text="难度小多了" + ("\n轻松不少" if c.index == 2 else ""))
        for c in original
    ]
    [p] = guard.collect(target, timeline, {}, set(), [], original=original)
    p["vote"] = {
        "lines": [
            {"id": i, "side": "C", "role": "say", "confidence": 95, "duplicate": 0}
            for i in [1, 2]
        ]
    }
    p["semantic"] = {"action": "echo", "ref": 2, "confidence": 95}
    p["arbiter"] = dict(p["semantic"])
    return target, timeline, p


@pytest.mark.parametrize("duration", [250, 2600])
def test_semantic_echo_with_no_shared_characters(duration):
    target, timeline, p = example(duration)
    assert "cross_track" in p["reasons"]
    assert ("short" in p["reasons"]) == (duration == 250)
    result = guard.apply(target, [p])
    assert all(c.text == "难度小多了" for c in result)
    assert guard.stitch_points(result, timeline, [p], set()) == [1000, 1000 + duration]
    assert guard.stitch_points(result, timeline, [p], {2}) == []
    assert stable_ass(result).count("难度小多了") == 1
    assert "轻松不少" in target[1].text


@pytest.mark.parametrize(
    "risk",
    [
        "other",
        "note",
        "locked",
        "voice",
        "missing",
        "disagree",
        "adjacent",
        "speaker",
        "invalid",
    ],
)
def test_no_automatic_deletion_on_duration_alone(risk):
    target, _, p = example()
    if risk == "other":
        p["vote"]["lines"][0]["side"] = "R"
    if risk == "note":
        p["vote"]["lines"][0]["role"] = "note"
    if risk == "voice":
        p["rows"][0][1] = "mic"
    if risk == "missing":
        p["vote"] = {}
    if risk == "disagree":
        p["arbiter"]["action"] = "keep"
    if risk == "adjacent":
        p["common"] = []
    if risk == "speaker":
        p["states"][0][-1] = ["a", "b"]
    if risk == "invalid":
        p["arbiter"]["ref"] = True
    assert guard.apply(target, [p], {2} if risk == "locked" else set()) == target


def test_independent_note_survives_on_its_own_line():
    target, _, p = example()
    p["semantic"]["action"] = p["arbiter"]["action"] = "note"
    p["vote"]["lines"][0]["role"] = "note"
    assert guard.apply(target, [p])[1].text == "难度小多了\n[轻松不少]"
    p["partial_track"] = True
    assert guard.apply(target, [p]) == target


def test_prepare_to_export_never_refreshes_a_verified_echo(tmp_path, monkeypatch):
    from video_translate.agent import scene_layout, sentence_overlap

    target, timeline, p = example()
    original = [
        replace(c, text="\n".join(r["t"] for r in live))
        for c, (_, _, live) in zip(target, timeline)
    ]
    src, dst, trace = (tmp_path / name for name in ("ko.srt", "zh.srt", "trace.json"))
    src.write_text(stable_srt(original))
    dst.write_text(stable_srt(target))
    rows = [
        dict(timeline[0][2][0], a=0, b=2250, ids=[1]),
        dict(timeline[1][2][1], a=1000, b=1250, ids=[2]),
    ]
    trace.write_text(json.dumps({"rows": rows, "spans": []}))

    def pictures(groups, video, root):
        for group in groups:
            group["vote"] = p["vote"]

    def semantics(groups, root, **options):
        for group in groups:
            group["vote"] = p["semantic"]

    monkeypatch.setattr(scene_layout, "inspect", pictures)
    monkeypatch.setattr(scene_layout, "direct", lambda *args: None)
    monkeypatch.setattr(scene_layout.col, "reviewer", lambda root: None)
    monkeypatch.setattr(sentence_overlap, "inspect", semantics)
    source = {
        "path": src,
        "trace": trace,
        "speech_timing": trace,
        "media": tmp_path / "sample.mp4",
    }
    layout = scene_layout.prepare(source, dst, tmp_path, set())
    assert layout["echoes_removed"] == 1
    result = export_playback(dst, tmp_path / "final.srt", layout=layout, version="1")
    assert read_srt(Path(result["translated_sidecar"])) == [
        SubtitleCue(1, 0, 2.25, "难度小多了")
    ]
    assert read_srt(dst) == target


def test_long_unchanged_line_not_flagged_for_short_slices():
    cues = [SubtitleCue(i + 1, i / 4, (i + 1) / 4, "一直在") for i in range(6)]
    assert len(guard.lifetimes(cues)) == 1
    assert not guard.collect(
        cues,
        [(i * 250, (i + 1) * 250, []) for i in range(6)],
        {},
        set(),
        [],
        original=cues,
    )


@pytest.mark.parametrize("ext,renderer", [("srt", stable_srt), ("ass", stable_ass)])
def test_rendered_output_is_checked(tmp_path, ext, renderer):
    target, _, p = example()
    result = guard.apply(target, [p])
    path = tmp_path / f"final.{ext}"
    path.write_text(renderer(result))
    verify_rendered(result, path)
    path.write_text(renderer(target))
    with pytest.raises(ValueError):
        verify_rendered(result, path)
