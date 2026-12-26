from pathlib import Path

from video_translate.hybrid23.evidence import Evidence
from video_translate.subtitle.inplace.finish import assemble, matching_ordinal
from video_translate.subtitle.inplace.inventory import inventory
from video_translate.subtitle.inplace.polish import finalize
from video_translate.subtitle.inplace.review import accepted, tile_pairs
from video_translate.subtitle.inplace.scan import canonical
from video_translate.subtitle.positioned import render


def test_orphan_pair_with_wrong_ocr_and_no_srt():
    samples = [
        (n, [([100, 300, 200, 410], "울", 0.99), ([750, 300, 850, 410], "커", 0.5)])
        for n in range(125, 2000, 250)
    ]
    obs = [["울", 105, 555, 208, 760, "note"], ["컥", 780, 555, 885, 760, "note"]]
    data = {
        "frames": [[375, obs], [1375, obs]],
        "tracks": [{"l": 0, "h": 2000, "x": 150, "y": 355, "t": "울"}],
    }
    (pair,) = tile_pairs(inventory(data, Evidence(samples)))
    assert pair["ko"] == "울컥" and pair["start"] == 0
    pair.update(id=0, verdict=["note", "鼻|酸"])
    rows = list(accepted([pair]))
    assert len(rows) == 2
    assert [r["text"] for r in rows] == ["鼻", "酸"]
    assert rows[0]["box"][2] < rows[1]["box"][0]
    assert all(r["start"] == 0 and r["end"] == 2000 for r in rows)
    text = render(rows, independent_masks=True)
    assert text.count("RS_note") == 2 and "RS_Mask" in text


def test_numbered_transition(monkeypatch):
    samples = [
        (ms, [([100, 200, 200, 240], word, 1)])
        for ms, word in [(125, "1회"), (375, "1회"), (625, "2회"), (875, "2회")]
    ]

    class Review:
        def __init__(self, *a, **kw):
            pass

        def semantic(self, *a):
            return {"zh": ["第一回", "第二回"]}

    monkeypatch.setattr("video_translate.subtitle.inplace.finish.VisualReview", Review)
    row = {"start": 0, "end": 1000, "ko": "1회", "box": [100, 200, 200, 240]}
    first, second = matching_ordinal(
        row, Evidence(samples), None, Path(".")
    )
    assert first["end"] == second["start"] == 500
    assert second["text"] == "第二回"


def test_screen_keeps_two_positions_and_deduplicates_voice(tmp_path):
    raw = [
        {
            "id": i,
            "start": 0,
            "end": 2000,
            "box": box,
            "ko": ko,
            "origin": "both" if box else "audio",
            "role": "note" if box else "speech",
            "confirmed": True,
            "verdict": ["note", text],
        }
        for i, (box, ko, text) in enumerate(
            [
                ([30, 200, 190, 235], "오늘은", "今天"),
                ([460, 200, 680, 235], "괜찮아요", "没事"),
                (None, "오늘은 괜찮아요", "今天没事"),
                (None, "잠시만요", "稍等"),
            ]
        )
    ]
    rows = assemble(raw, tmp_path, None, Evidence([]), {})
    assert [r["text"] for r in rows] == ["今天", "没事", "稍等"]


def test_labels_and_unchanged_print():
    assert canonical(["안녕", "10,20,30,40", "note"]) == [
        "안녕",
        10,
        20,
        30,
        40,
        "note",
    ]
    assert not finalize([{"text": "BESTie", "ko": "Bestie", "box": [0, 0, 60, 20]}])
