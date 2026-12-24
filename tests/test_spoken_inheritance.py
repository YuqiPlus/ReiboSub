from dataclasses import replace

from video_translate.agent import scene_layout as layout
from video_translate.hybrid23 import editorial, pair, role_ledger
from video_translate.models import SubtitleCue


def example():
    screen = {
        "rows": [
            {
                "order": 93,
                "ids": [9],
                "role": "D",
                "a": 0,
                "b": 4000,
                "t": "잘 먹었어요",
            }
        ],
        "spans": [{"id": 9, "role": "D", "t": "잘 먹었어요", "a": 0, "b": 4000}],
    }
    trace = pair.fuse(screen, [(0, 2000, "잘먹었어요."), (2000, 4000, "다음은요?")])
    source = [
        SubtitleCue(1, 0, 2, "잘 먹었어요"),
        SubtitleCue(2, 2, 4, "잘 먹었어요\n다음은요?"),
    ]
    target = [
        replace(source[0], text="吃得很好"),
        replace(source[1], text="吃得很好\n接下来呢？"),
    ]
    return trace, source, target


def test_hold_over_later_speaker_never_becomes_a_note():
    trace, source, target = example()
    check = trace["dialogue_audit"]["checks"][0]
    assert check["spoken_tracks"] == [[9]]
    assert check["witnesses"] == [93]
    assert role_ledger.bindings(trace) == {0: 1}
    timeline, blocks = editorial.blocks(trace, {})
    assert blocks[0]["spoken_for"] == [1]
    wrong = {"role": "caption", "confidence": 100}
    assert (
        editorial.verdict({**blocks[0], "semantic": wrong, "picture": wrong})
        == "spoken"
    )
    groups = layout.collect(target, source, trace, {})
    g = groups[0]
    assert g["rows"][0][1] == "spoken"
    g["vote"] = {
        "lines": [
            {"id": 1, "role": "note", "confidence": 99},
            {"id": 2, "role": "say", "confidence": 99},
        ]
    }
    g["director"] = {"notes": [1], "confidence": 99}
    assert layout.arrange(target, source, trace, {}, groups)[0] == target
    # Replaying an already formatted subtitle must also repair the solo slice.
    old = [replace(c, text=c.text.replace("吃得很好", "[吃得很好]")) for c in target]
    result, repairs = layout.enforce_spoken(
        target, old, source, timeline, {0: 1}, set()
    )
    assert result == target and repairs == [1, 2]
    assert layout.enforce_spoken(old, old, source, timeline, {0: 1}, {1, 2}) == (
        old,
        [],
    )


def test_legacy_matching_never_guesses_from_recycled_ids():
    trace, _, _ = example()
    check = trace["dialogue_audit"]["checks"][0]
    del check["spoken_tracks"]
    assert role_ledger.bindings(trace) == {0: 1}
    twin = dict(trace["rows"][0], ids=[93], order=93)
    trace["rows"].append(twin)
    assert not role_ledger.bindings(trace)
    twin.update(a=5000, b=9000)
    assert role_ledger.bindings(trace) == {0: 1}
    check["status"] = "kept"
    assert not role_ledger.bindings(trace)


def test_joint_caption_is_split_without_losing_the_note():
    trace, _, _ = example()
    a, b = trace["rows"]
    note = dict(a, order=2, ids=[15], t="손님")
    timeline = [(2000, 4000, [note, a, b])]
    original = [SubtitleCue(1, 2, 4, "손님\n잘 먹었어요\n다음은요?")]
    clean = [replace(original[0], text="客人\n吃得很好\n接下来呢？")]
    old = [replace(original[0], text="[客人吃得很好]\n接下来呢？")]
    result, changed = layout.enforce_spoken(
        clean, old, original, timeline, {0: 1}, set()
    )
    assert changed == [1]
    assert result[0].text == "[客人]\n吃得很好\n接下来呢？"
