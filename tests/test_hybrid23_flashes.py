import pytest

from video_translate.hybrid23.denoise import denoise
from video_translate.hybrid23.discover import flashes
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import flatten
from video_translate.hybrid23.playback import baseline
from video_translate.ocr4.overlays import anchors, learn_masks, masked_frame


def test_fixed_strokes_must_still_be_present_before_painting():
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    box = [664, 60, 780, 85]
    frame = np.zeros((540, 960, 3), dtype=np.uint8)
    frame[64:80, 680:764:4] = 255
    frame[230:260] = 255
    probes = [(i * 4000, [(box, "예능채널", .95)]) for i in range(16)]
    assert not anchors([(t, [(box, f"다른글{i}", .99)]) for i, (t, _) in enumerate(probes)])
    assert not anchors(probes[:8])
    masks = learn_masks(probes, [frame]*len(probes))
    assert len(masks) == 1
    masked = masked_frame(frame, masks)
    assert not masked[60:85, 664:780].any() and frame[60:85, 664:780].any()
    assert np.array_equal(masked[90:], frame[90:])
    scene = frame.copy()
    scene[60:85] = 0
    scene[66:81:4, 670:775] = 255
    assert np.array_equal(masked_frame(scene, masks), scene)


def flash_fixture():
    seq = [(0, 1000, "[조용히]"), (1000, 1250, "[조용히]\n[채널]\n네"),
           (1250, 3000, "[조용히]")]
    box = [800, 130, 850, 150]
    ev = Evidence([(1100, [(box, "채널", .98)])], {
        "caps": [dict(l=1000, h=1250, x=825, y=140, t="채널")],
    })
    return baseline(seq, ev), ev


def test_short_reply_is_not_an_overlay_and_short_caption_needs_confirmation():
    tr, ev = flash_fixture()
    candidate, = flashes(ev, tr)
    assert candidate["t"] == "[채널]" and candidate["reason"] == "insertion"
    result = denoise(tr, ev, lambda *args: {"role": "sign", "confidence": 99})
    assert len(result["reviews"]) == 2
    assert flatten(result["rows"])[1] == (1000, 1250, "[조용히]\n네")
    for answer in (None, {"role": "editorial", "confidence": 99},
                   {"role": "logo", "confidence": 89}):
        keep = denoise(tr, ev, lambda *args: answer)
        assert keep["rows"] == tr["rows"]


def test_conflicting_logo_fragment_requires_independent_confirmation():
    seq, samples, caps = [], [], []
    box = [750, 100, 840, 120]
    for a in (1000, 5000, 9000):
        seq.append((a, a+250, "[채널]"))
        samples.append((a+100, [(box, "채널", .98)]))
        caps.append(dict(l=a, h=a+250, x=795, y=110, t="채널"))
    seq.append((11000, 13000, "채널"))
    ev = Evidence(samples, {"caps": caps}, overlays=[dict(text="예능채널", box=box)])
    tr = baseline(seq, ev)
    for verdict in ("fixed_only", "foreground", "unknown"):
        def review(name, kind, item, index):
            role = "editorial" if item["a"] == 5000 else "logo"
            if "compare" in item:
                assert item["compare"] == [1100, 5100, 9100]
                role = verdict
            return {"role": role, "confidence": 95}

        result = denoise(tr, ev, review)
        expected = [seq[-1]] if verdict == "fixed_only" else [seq[1], seq[-1]]
        assert flatten(result["rows"]) == expected


def test_ambiguous_consecutive_members_never_drop_the_whole_line():
    tr, ev = flash_fixture()
    z, = flashes(ev, tr)
    row = next(r for r in tr["rows"] if z["id"] in r["ids"])
    row["ids"].append(100)
    result = denoise(tr, ev, lambda *args: {"role": "sign", "confidence": 95})
    assert not result["filtered"] and result["rows"] == tr["rows"]


@pytest.mark.parametrize("last,removed", [("sign", True), ("unknown", False), ("editorial", False)])
def test_failed_second_view_requires_real_confirmation(last, removed):
    tr, ev = flash_fixture()
    def review(name, kind, item, index):
        assert item["when"] == 1100
        return {"role": ["sign", "unknown", last][index], "confidence": 99}
    result = denoise(tr, ev, review)
    assert len(result["reviews"]) == 3
    assert bool(result["filtered"]) == removed
    assert result["caption_audit"][0]["filtered"] == removed
    assert any(s["t"] == "네" for s in result["spans"])


def test_packed_moving_labels_are_reviewed_individually():
    samples = [(400, [([60, 40, 120, 80], "문", .99), ([60, 90, 120, 110], "OPEN", .98)]),
               (1400, [([10, 40, 70, 80], "문", .99), ([60, 90, 120, 110], "진짜!", .98)])]
    ev = Evidence(samples, {"caps": []})
    tr = dict(rows=[dict(a=0,b=1550,t="[문]",ids=[0,2],role="C",order=0),
                    dict(a=0,b=1300,t="[OPEN]",ids=[1],role="C",order=1),
                    dict(a=1300,b=3000,t="[진짜!]",ids=[3],role="C",order=2)],
              spans=[dict(a=a,b=b,t=t,xy=xy,id=i,role="C") for i,(a,b,t,xy) in enumerate([
                  (0,1300,"[문]",[90,60]),(0,1300,"[OPEN]",[90,100]),
                  (1300,1550,"[문]",[40,60]),(1300,3000,"[진짜!]",[90,100])])])
    def review(name, kind, item, index):
        return {"role": "editorial" if item["id"]==3 else "sign", "confidence": 98}
    assert flatten(denoise(tr, ev, review)["rows"]) == [(1300, 3000, "[진짜!]")]


def test_unreadable_gap_needs_every_frame_and_each_part(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import continuity
    tr = dict(rows=[], spans=[], edits=[])
    for i, (a,b,t) in enumerate([(0,1000,"[기억력이]"),(1600,2300,"[기억력이.]")]):
        tr["rows"].append(dict(a=a,b=b,t=t,role="C",ids=[i],order=i))
        tr["spans"].append(dict(a=a,b=b,t=t,role="C",id=i,xy=[80,45]))
    ev = Evidence([(850,[([20,20,140,70],"기억력이",.95)])])
    real = np.random.default_rng(2).integers(0,256,(100,180),dtype=np.uint8)
    middle = real.copy()
    monkeypatch.setattr(continuity, "_frames", lambda *args: iter([real,middle,real]))
    assert len(continuity.stabilize(tr,ev,None)["rows"]) == 1
    middle[:,100:] = 0
    assert continuity.stabilize(tr,ev,None)["rows"] == tr["rows"]


def test_fade_requires_all_original_words_not_just_a_surviving_prefix(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import continuity
    seq = [(0, 1400, "[촬영중]"), (1400, 1650, "[촬영]")]
    ev = Evidence([(1300, [([20,20,140,70],"촬영중",.97)])], {
        "caps": [dict(l=1400,h=1650,x=60,y=45,t="촬영")]})
    tr = baseline(seq,ev)
    real = np.random.default_rng(4).integers(0,256,(100,180),dtype=np.uint8)
    faded = real // 2
    monkeypatch.setattr(continuity, "_frames", lambda *args: iter([real,real,faded]))
    assert flatten(continuity.stabilize(tr,ev,None)["rows"]) == [(0,1650,"[촬영중]")]
    faded[:,100:] = 0
    assert flatten(continuity.stabilize(tr,ev,None)["rows"]) == seq
