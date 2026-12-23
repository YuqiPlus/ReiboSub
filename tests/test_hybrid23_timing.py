import pytest

from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import flatten
from video_translate.hybrid23.playback import baseline, load_srt, render, save


def handoff_case():
    seq = [
        (100, 1300, "[回想]\n그때 갔었어"),
        (1300, 1800, "그때 갔었어\n지금은\n어떻게 할래?"),
        (1800, 3300, "지금은\n어떻게 할래?"),
        (3600, 3950, "네"),
    ]
    tracks = [
        dict(l=100, h=1800, t="그때 갔었어", source="audio", speaker="s1"),
        dict(l=1300, h=3300, t="지금은", source="screen", x=250, y=350, n=6),
        dict(l=1300, h=3300, t="어떻게 할래?", source="screen", x=420, y=450, n=6),
    ]
    voice = dict(l=1200, h=3200, t="지금은 어떻게 할래", speaker="s1", review="D")
    return seq, Evidence(tracks={"track": tracks, "voice": [voice]})


def test_audio_tail_yields_to_new_screen_dialogue_without_moving_gap_or_caption():
    seq, evidence = handoff_case()
    tr = baseline(seq, evidence)
    assert flatten(tr["rows"]) == [seq[0], (1300, 3300, seq[2][2]), seq[-1]]
    assert tr["edits"][0]["kind"] == "dialogue_handoff"
    assert tr["edits"][0]["was"] == 1800 and tr["edits"][0]["now"] == 1300
    assert evidence.tracks["track"][0]["h"] == 1800
    assert render(tr)["play.ko.srt"].count("그때 갔었어") == 1
    assert render(tr)["stable.ko.ass"].count("그때 갔었어") == 1


@pytest.mark.parametrize("condition", ["speaker", "overlap", "unknown", "different", "short", "visible", "extra"])
def test_do_not_trim_unproven_handoffs(condition):
    seq, evidence = handoff_case()
    turns = evidence.tracks["voice"]
    if condition == "speaker":
        turns[0]["speaker"] = "s2"
    elif condition == "overlap":
        turns.append(dict(turns[0], speaker="s2", t="저기요"))
    elif condition == "unknown":
        turns.clear()
    elif condition == "different":
        turns[0]["t"] = "계속 얘기하자"
    elif condition == "short":
        seq[0] = (950, 1300, seq[0][2])
        evidence.tracks["track"][0]["l"] = 950
    elif condition == "visible":
        evidence.tracks["track"][0].update(source="screen", x=260, y=310, n=6)
    elif condition == "extra":
        turns[0]["review"] = "A"
    result = baseline(seq, evidence)
    assert not result["edits"]
    assert [(a, b) for a, b, _ in flatten(result["rows"])] == [(a, b) for a, b, _ in seq]
    assert next(z for z in result["rows"] if z["t"] == "그때 갔었어")["b"] == 1800


def test_later_caption_does_not_displace_dialogue(tmp_path):
    seq = [(0, 1500, "안녕"), (1500, 3000, "[웃음]\n안녕"), (3300, 4100, "네")]
    tr = baseline(seq, Evidence())
    assert flatten(tr["rows"]) == [
        (0, 1500, "안녕"),
        (1500, 3000, "안녕\n[웃음]"),
        (3300, 4100, "네"),
    ]
    assert render(tr)["stable.ko.ass"].count("안녕") == 1
    dest = tmp_path / "result"
    save(dest, tr)
    assert load_srt(dest / "play.ko.srt") == flatten(tr["rows"])
    with pytest.raises(FileExistsError):
        save(dest, tr)


def test_protect_short_speech_and_gap():
    seq = [
        (0, 600, "먼저"),
        (600, 770, "먼저\n네"),
        (770, 1400, "먼저"),
        (1417, 2000, "다음"),
    ]
    assert flatten(baseline(seq, Evidence())["rows"]) == seq


def test_same_glyph_run_resolves_spelling_only_with_evidence():
    seq = [(0, 1350, "[하나둘]"), (1350, 1600, "[하나들]")]
    assert len(baseline(seq, Evidence())["spans"]) == 2
    boxes = [([10, 10, 80, 30], "하나둘", 0.96)]
    tr = baseline(seq, Evidence([(1200, boxes), (1400, boxes)]))
    assert flatten(tr["rows"]) == [(0, 1600, "[하나둘]")]
    assert tr["edits"][0]["kind"] == "tail"


def test_flash_rejected_before_writing(tmp_path):
    with pytest.raises(ValueError, match="100 ms"):
        save(tmp_path / "out", baseline([(0, 20, "아")], Evidence()))
    assert not (tmp_path / "out").exists()


def disputed_voice():
    seq = [
        (1000, 1250, "가 반가워!"),
        (1250, 1550, "가 반가워!\n[기쁨]"),
        (1550, 3400, "[기쁨]"),
    ]
    track = dict(l=1000, h=1550, t="가 반가워!", source="voice", speaker="s")
    speech = {
        "duration": 4000,
        "wh": [[1000, 1250, "가", .9], [1250, 1550, "반가워!", .7]],
        "q": [[1240, 1550, "아", .8], [1550, 2350, "반가워", .8]],
        "turns": [[1220, 2350, "s"]],
    }
    return seq, Evidence(tracks={"track": [track]}), speech


def test_cross_check_extends_voice_only_and_snaps_to_overlay():
    seq, ev, speech = disputed_voice()
    tr = baseline(seq, ev, speech=speech, activity=lambda l, h: [(1200, 2370)])
    assert [(z["role"], z["a"], z["b"]) for z in tr["rows"]] == [
        ("C", 1250, 3400), ("D", 1250, 2350)
    ]
    edit, = tr["edits"]
    assert edit["kind"] == "speech_timing" and edit["was"] == [1000, 1550]
    assert edit["now"] == [1250, 2350] and edit["qwen"] == (1240, 2350)
    assert ev.tracks["track"][0]["h"] == 1550
    assert render(tr)["play.ko.srt"].count("가 반가워!") == 1


def test_whisper_can_win_start_without_moving_end():
    seq, ev, speech = disputed_voice()
    speech["q"] = speech["wh"]
    speech["wh"] = [[550, 1100, "가", .9], [1100, 1550, "반가워", .8]]
    speech["turns"] = [[560, 1800, "s"]]
    tr = baseline(seq, ev, speech=speech, activity=lambda l, h: [(555, 1800)])
    assert tr["edits"][0]["now"] == [550, 1550]


def test_sync_does_not_create_a_short_caption_only_flash():
    seq, ev, speech = disputed_voice()
    seq = [(1000, 1550, seq[1][2]), seq[2]]
    speech["wh"][0][0] = 820
    speech["q"][0][0] = 1130
    speech["turns"][0][0] = 1130
    tr = baseline(seq, ev, speech=speech, activity=lambda l, h: [(1100, 2370)])
    assert tr["edits"][0]["now"] == [1000, 2350]
    assert len(flatten(tr["rows"])) == 2


@pytest.mark.parametrize("case", [
    "other", "missing", "screen", "silent", "cut", "neighbor", "conflict",
    "zero", "repeated", "unavailable", "different", "weak",
])
def test_uncertain_voice_keeps_original_timing(case):
    seq, ev, speech = disputed_voice()
    if case == "other":
        speech["turns"].append([1600, 2000, "other"])
    elif case == "missing":
        speech.pop("q")
    elif case == "screen":
        ev.tracks["track"][0]["source"] = "screen"
    elif case == "neighbor":
        seq[-1] = (1550, 3400, "[기쁨]\n다음 말")
    elif case == "conflict":
        speech["turns"] = [[0, 3800, "s"]]
    elif case == "zero":
        speech["q"][-1][1] = 1550
    elif case == "repeated":
        speech["q"].insert(0, [800, 1210, "가 반가워!", .95])
    elif case == "different":
        speech["q"][-1][2] = "고마워"
    elif case == "weak":
        speech["q"].insert(1, [1550, 1550, "더", .1])

    def activity(l, h):
        if case == "unavailable":
            raise OSError("audio unavailable")
        if case == "silent":
            return []
        return [(1200, 1650 if case == "cut" else 2370)]

    assert baseline(seq, ev, speech=speech, activity=activity) == baseline(seq, ev)
