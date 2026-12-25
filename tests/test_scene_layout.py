import json
from pathlib import Path

from video_translate.agent import scene_layout as sl
from video_translate.agent.stable_lanes import stable_srt
from video_translate.models import SubtitleCue
from video_translate.subtitle.delivery import export_playback
from video_translate.subtitle.srt import read_srt


def group():
    return dict(
        indices=[0, 1],
        rows=[
            [1, "mic", "", "从这里开始"],
            [2, "screen", "", "第一轮"],
            [3, "unknown", "", "- 来吧"],
            [4, "mic", "", "可以"],
        ],
        states=[[0, 1000, [1, 2], []], [1000, 2500, [2, 3, 4], []]],
        vote=dict(
            shared_view=True,
            lines=[
                dict(id=1, role="say", side="?", confidence=99),
                dict(id=2, role="note", side="?", confidence=99),
                dict(id=3, role="say", side="R", confidence=98),
                dict(id=4, role="say", side="L", confidence=98),
            ],
        ),
        director=dict(
            notes=["第一轮", "可以", "虚构说明"],
            speakers=[[3, "R"], [4, "L"]],
            confidence=95,
        ),
    )


def test_partial_scene_keeps_note_and_positions_even_if_first_turn_is_unknown():
    lines, sides = sl._pack(group(), [(1000, 2000, "left"), (1600, 2500, "right")])
    assert lines[0] == ["[第一轮]", "从这里开始"]
    a, b = lines[1]
    assert (
        a == "[第一轮]" and b.startswith("\u2060") and b.index("可以") < b.index("来吧")
    )
    assert sides == ["L", "R"]


def test_no_guessed_positions_or_hallucinated_notes():
    g = group()
    g["vote"]["shared_view"] = False
    g["director"]["notes"] = [1, 3, "4", "不存在"]
    assert sl._pack(g) == (
        {0: ["从这里开始", "第一轮"], 1: ["第一轮", "- 来吧", "可以"]},
        [],
    )
    g["vote"]["lines"].pop()
    assert sl._pack(g) == ({}, [])


def test_long_or_conflicting_speakers_stay_on_separate_lines():
    g = group()
    g["vote"]["lines"][3]["side"] = "R"
    assert not sl._pack(g)[1]
    g = group()
    g["rows"][3][-1] = "太长了" * 15
    assert not sl._pack(g)[1]


def test_both_notes_and_three_speakers_in_one_row():
    g = group()
    g["vote"]["lines"][0]["side"] = "C"
    g["director"]["speakers"].append([1, "C"])
    g["states"][1][2].append(1)
    lines, sides = sl._pack(g, [(1000, 2000, name) for name in ("a", "b", "c")])
    assert sides == ["L", "C", "R"]
    row = lines[1][1]
    assert row.index("可以") < row.index("从这里开始") < row.index("来吧")


def test_columns_require_concurrent_people_and_shared_camera_evidence():
    for turns in ([], [(1000, 2000, "a"), (2000, 2500, "b")],
                  [(1000, 2400, "a"), (1600, 2500, "a")],
                  [(1000, 2020, "a"), (2000, 2500, "b")]):
        assert not sl._pack(group(), turns)[1]
    g = group()
    g["vote"]["shared_view"] = False
    assert not sl._pack(g, [(1000, 2400, "a"), (1600, 2500, "b")])[1]


def test_classic_panel_positions_alone_do_not_authorize_columns():
    panels = dict(panels=[dict(a=1000, b=2200, text="可以", speaker="a"),
                          dict(a=1500, b=2500, text="- 来吧", speaker="b")])
    turns = [(1000, 2000, "a"), (1600, 2500, "b")]
    assert not sl.confirmed_panels(panels, [], turns)
    assert sl.confirmed_panels(panels, [group()], turns)
    assert not sl.confirmed_panels(panels, [group()], [(0, 2000, "a"), (2000, 2500, "b")])


def test_join_notes_does_not_glue_unrelated_text_or_repeat_overlap():
    assert (
        sl._compose_notes("主持人问", "准备好了吗", "colon") == "主持人问：准备好了吗"
    )
    assert sl._compose_notes("距离决赛只剩", "只剩一天", "join") == "距离决赛只剩一天"
    assert sl._compose_notes("昨天下雨", "有人迟到", "join") is None


def test_renumber_after_review_never_restores_excluded_lines():
    a = SubtitleCue(1, 0, 1, "去掉")
    b = SubtitleCue(2, 1, 2, "配字")
    before = [a, b]
    output = [a, SubtitleCue(2, 1, 2, "[配字]")]
    delivery = [SubtitleCue(1, 1, 2, "配字")]
    assert sl._delivery_changes(before, output, delivery, {1}) == {"1": "[配字]"}


def test_delivery_uses_matching_layout_only(tmp_path, monkeypatch):
    src = tmp_path / "ko.srt"
    dst = tmp_path / "zh.srt"
    video = tmp_path / "source.mp4"
    rows = [
        dict(a=0, b=2000, order=1, t="첫 경기", role="D", ids=[1]),
        dict(a=1000, b=2000, order=2, t="갑시다", role="D", ids=[2], source="asr310"),
    ]
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"rows": rows, "spans": []}))

    def cues(label, speech):
        return [
            SubtitleCue(1, 0, 1, label),
            SubtitleCue(2, 1, 2, label + "\n" + speech),
        ]

    src.write_text(stable_srt(cues("첫 경기", "갑시다")))
    dst.write_text(stable_srt(cues("第一轮", "上吧")))
    clean = dst.read_bytes()

    def inspect(scenes, video, root):
        for s in scenes:
            s["vote"] = dict(
                lines=[
                    dict(
                        id=k,
                        confidence=99,
                        role="note" if source == "screen" else "say",
                    )
                    for k, source, _, _ in s["rows"]
                ]
            )

    def direct(scenes, root):
        for s in scenes:
            s["director"] = dict(notes=["第一轮"], confidence=99)

    monkeypatch.setattr(sl, "inspect", inspect)
    monkeypatch.setattr(sl, "direct", direct)
    monkeypatch.setattr(sl.col, "reviewer", lambda root: None)
    source = dict(path=src, trace=trace, speech_timing=trace, media=video)
    plan = sl.prepare(source, dst, tmp_path, set())
    delivery = export_playback(dst, tmp_path / "play.srt", version="1", layout=plan)
    actual = read_srt(Path(delivery["translated_sidecar"]))
    assert [c.text for c in actual] == ["[第一轮]", "[第一轮]\n上吧"]
    assert "[第一轮]" in Path(delivery["playback_ass"]).read_text()
    assert dst.read_bytes() == clean
    assert not sl.prepare(source, dst, tmp_path, {2})
    dst.write_text(stable_srt(cues("第二轮", "上吧")))
    stale = export_playback(dst, tmp_path / "second.srt", version="2", layout=plan)
    assert stale["playback_warning"]
    assert read_srt(Path(stale["translated_sidecar"]))[0].text == "第二轮"
