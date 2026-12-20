from video_translate.hybrid23.denoise import denoise
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import flatten
from video_translate.hybrid23.playback import baseline


def corner_menu():
    menu = {"l": 0, "h": 80000, "x": 802, "y": 99, "t": "만두"}
    boxes = [([780, 90, 824, 108], "만두", 0.98), ([780, 110, 824, 128], "라면", 0.97)]
    evidence = Evidence([(t, boxes) for t in range(0, 80000, 250)], {"caps": [menu]})
    tr = baseline(
        [(0, 80000, "[만두] [참 맛있다]\n만두"), (81000, 83000, "[만두]")], evidence
    )
    return tr, evidence


def test_panel_disagreement_requires_two_multiframe_votes():
    tr, evidence = corner_menu()

    def review(name, kind, item, i):
        return {
            "role": "menu" if i or kind == "sequence" else "editorial",
            "confidence": 92,
        }

    result = denoise(tr, evidence, review)
    assert len(result["reviews"]) == 5
    assert flatten(result["rows"]) == [
        (0, 80000, "만두\n[참 맛있다]"),
        (81000, 83000, "[만두]"),
    ]
    assert len(tr["spans"]) == 4
    assert result["filtered"][0]["category"] == "menu"


def test_uncertainty_keeps_every_row():
    tr, evidence = corner_menu()
    for answer in (
        None,
        {"role": "menu", "confidence": 89},
        {"role": "menu", "confidence": "99"},
        {"role": "unknown", "confidence": 100},
    ):
        result = denoise(tr, evidence, lambda *args, v=answer: v)
        assert result["rows"] == tr["rows"]
        assert not result["filtered"]


def test_poster_does_not_hide_foreground_caption():
    card = {
        "text": "상영",
        "x": 100,
        "y": 135,
        "l": 0,
        "h": 2000,
        "box": [80, 125, 120, 145],
        "surfaces": [["object", "墙面海报", 1]],
    }
    evidence = Evidence([(500, [(card["box"], card["text"], 0.99)])], audit={"p": card})
    tr = baseline([(0, 2000, "[상영] [우와]")], evidence)
    result = denoise(tr, evidence, lambda *_: {"role": "poster", "confidence": 95})
    assert flatten(result["rows"]) == [(0, 2000, "[우와]")]
    result = denoise(
        tr,
        evidence,
        lambda name, kind, item, i: {
            "role": "editorial" if i else "poster",
            "confidence": 95,
        },
    )
    assert result["rows"] == tr["rows"]
