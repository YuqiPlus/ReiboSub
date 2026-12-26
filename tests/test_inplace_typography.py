from copy import deepcopy
import re

from video_translate.subtitle.inplace import typography
from video_translate.subtitle.positioned import render, _touches


def label(top, bottom, text="新的出发点"):
    return dict(
        box=[170, top, 790, bottom],
        start=200,
        end=3000,
        role="note",
        text=text,
        cues=[1],
        sid=1,
    )


def draw(rows, mode):
    return render(rows, independent_masks=True, outline_only=True, typography=mode)


def test_grow_to_fit_and_leave_unplaced_speech_alone():
    rows = [
        label(255, 385),
        dict(role="speech", box=None, text="好啊", start=800, end=3300, cues=[3]),
    ]
    baseline = deepcopy(rows)
    original = draw(baseline, "classic")
    result = draw(rows, "fit")
    assert rows[0]["size"] > baseline[0]["size"]
    assert r"\fscx" not in result and r"\fscy" not in result
    assert rows[1] == baseline[1]
    assert "RS_Mask" not in result and r"\blur" not in result
    assert r"\3c&H000000&" in result and r"\1c&HFFFFFF&" in result
    assert draw(rows, "classic") == original


def test_scale_after_fitting_neighbours_without_resizing_speech(monkeypatch):
    for mode in ("fit", "accent"):
        rows = [
            label(316, 410),
            dict(label(370, 498, "解除误会了"), sid=2, start=1400),
            dict(text="好啊", box=None, role="speech", start=1900, end=3600, cues=[3]),
        ]
        full = deepcopy(rows)
        with monkeypatch.context() as patch:
            patch.setattr(typography, "DISPLAY_SCALE", 1.0)
            draw(full, mode)
        draw(rows, mode)
        assert rows[-1] == full[-1]
        for fitted, scaled in zip(full[:2], rows[:2]):
            assert scaled["size"] == round(fitted["size"] * 0.8)
            assert scaled["outline_width"] == round(fitted["outline_width"] * 0.8)
            assert (scaled["x"], scaled["y"]) == (fitted["x"], fitted["y"])


def test_short_captions_follow_height_not_width_and_keep_their_center():
    for mode in ("fit", "accent"):
        sizes = []
        for width in (400, 800):
            row = dict(
                label(310, 400, "好"),
                box=[480 - width // 2, 310, 480 + width // 2, 400],
                scale_x=150,
            )
            ass = draw([row], mode)
            assert "scale_x" not in row and r"\fsc" not in ass
            assert (row["x"], row["y"]) == (960, 710)
            sizes.append(row["size"])
        assert sizes[0] == sizes[1]
        small = label(340, 370, "好")
        draw([small], mode)
        assert small["size"] < sizes[0]


def test_staggered_lines_reserve_space_across_their_entire_display():
    top = label(316, 410)
    bottom = dict(label(370, 498, "解除误会了"), sid=2, start=1400)
    voice = dict(
        text="真的吗？", box=None, role="speech", start=1900, end=3600, cues=[3]
    )
    rows = [top, bottom, voice]
    draw(rows, "fit")
    assert not _touches(top["ink"], bottom["ink"])
    assert not _touches(bottom["ink"], voice["rect"])
    assert voice["y"] >= 900
    assert top["start"] == 200 and top["end"] == 3000


def test_require_stable_colour_and_revert_to_white():
    pink = (180, 100, 249)
    seen = [pink, pink, None, None]
    assert not typography.stable_colors([seen, [], []])
    colors = typography.stable_colors([seen, [], seen])
    text = typography.paint("今天 BGM 很好听", colors)
    assert re.sub(r"\{[^}]*\}", "", text) == "今天 BGM 很好听"
    assert "BGM" in text and text.startswith(r"{\1c&H")
    assert r"{\1c&HFFFFFF&}" in text


def test_solid_banner_is_not_a_foreground_colour():
    import numpy as np

    crop = np.full((72, 420, 3), (20, 250, 250), dtype=np.uint8)
    crop[15:55, 50:400:8] = 0
    assert not typography.swatches(crop)


def test_transparent_handover_keeps_both_lines_without_a_mask():
    rows = [
        dict(label(448, 519, "这里是新旧两段字幕交接的位置"), end=2250),
        dict(label(378, 464, "下一段"), start=2000, sid=2, box=[31, 378, 263, 464]),
        dict(label(449, 527, "配字第二行也要留在画面里"), start=2000, sid=3,
             box=[38, 449, 501, 527], plate=[1, 2, 3, 4]),
        dict(text="你说呢", role="speech", box=None, start=2100, end=2900, cues=[4]),
    ]
    before = [(r["text"], r["start"], r["end"]) for r in rows]
    result = draw(rows, "fit")
    assert result.count("Dialogue: ") == 4 and "RS_Mask" not in result
    assert before == [(r["text"], r["start"], r["end"]) for r in rows]
    assert all("plate" not in r and not r["mask"] for r in rows)
    for i, row in enumerate(rows):
        for other in rows[i + 1:]:
            assert not _touches(row.get("ink", row["rect"]), other.get("ink", other["rect"]))


def test_only_a_safe_layout_index_can_be_selected():
    from video_translate.subtitle.inplace.outline_layout import place
    from video_translate.agent.stable_lanes import DEFAULT_FONT_SIZE
    neighbours = [{"rect": [500, 470, 1400, 600]}, {"rect": [1500, 470, 1600, 600]}]
    for choice in (1, 99, -1, True, {"x": -1}):
        row = label(230, 310)
        place(row, row["text"], 60, neighbours, lambda s: DEFAULT_FONT_SIZE * len(s),
              chooser=lambda *args: choice)
        assert ("layout_choice" in row) == (type(choice) is int and choice == 1)
        assert not any(_touches(row["ink"], p["rect"]) for p in neighbours)


def test_impossible_density_marks_conflict_instead_of_dropping_event():
    from video_translate.subtitle.inplace.outline_layout import place
    row = label(200, 250)
    place(row, row["text"], 68, [{"rect": [0, 0, 1920, 1080]}], lambda s: 300)
    assert row["layout_warning"] == "crowded"
    assert row["display"] == row["text"]
    assert 0 <= row["ink"][0] < row["ink"][2] <= 1920
