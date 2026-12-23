from copy import deepcopy

import pytest

from video_translate.hybrid23.caption_review import apply, audit, mentioned, role_budget
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import pack


def line(i, text, a=1000, b=3000, role="C", xy=(310, 200)):
    return dict(id=i, t=text, role=role, xy=xy, idx=i, a=a, b=b)


def fixture():
    spans = [line(1, "[732-0000]"), line(2, "[깜짝!]"), line(3, "아!", role="D")]
    trace = dict(spans=spans, rows=pack(spans), filtered=[
        dict(id=0, a=200, b=450, box=[280,180,320,202], t="[732-0000]", category="sign")])
    ev = Evidence([(1500, [([290,190,330,210], "732-0800", .91)])])
    return trace, ev


class Votes:
    def __init__(self, *roles, limit=12, ids=()):
        self.roles = iter(roles)
        self.calls = 0
        self.limit = limit
        self.ids = ids

    def semantic(self, prompt, payload):
        self.calls += 1
        return {"suspects": [{"id": i} for i in self.ids]}

    def __call__(self, name, mode, item, index):
        self.calls += 1
        assert self.calls <= self.limit
        role = next(self.roles)
        return dict(role=role, confidence=97) if role else None


class AdaptiveVotes(Votes):
    adaptive = True

    def allocate(self, stage, count):
        self.limit = self.calls + count


def test_dynamic_review_covers_a_dense_scene_and_scales_with_duration():
    spans = [line(i, "[CODE]", i*1000, (i+1)*1000) for i in range(54)]
    ev = Evidence([(s["a"]+100, [([290,190,330,210], "CODE", .98)]) for s in spans])
    trace = dict(spans=spans, rows=pack(spans))
    reviewer = AdaptiveVotes(*(["editorial"]*54))
    result = audit(trace, ev, None, reviewer)
    assert result["role_audit"]["counts"] == {"keep": 54}
    assert reviewer.calls == 55
    plans = [dict(status="pending") for _ in spans]
    assert role_budget(plans, 60000) < role_budget(plans, 900000)
    assert role_budget([], 900000) == 0


def test_resume_only_missing_view_without_rescanning_or_touching_other_decisions():
    tr, ev = fixture()
    result = audit(tr, ev, None, Votes("sign", limit=1))
    plan = result["role_audit"]["decisions"][0]
    assert plan["status"] == "budget" and len(plan["votes"]) == 1
    saved = deepcopy(result)
    reviewer = AdaptiveVotes("sign")
    fixed = audit(result, ev, None, reviewer, resume=True)
    assert result == saved and reviewer.calls == 1
    assert fixed["role_audit"]["resumed"] == {"ids": [1], "counts": {"removed": 1}}
    assert audit(fixed, ev, None, AdaptiveVotes(), resume=True)["role_audit"]["calls"] == 0
    plan["t"] = "[wrong]"
    with pytest.raises(ValueError, match="does not match"):
        audit(result, ev, None, AdaptiveVotes(), resume=True)


@pytest.mark.parametrize("score, expected", [(95, "removed"), (90, "keep")])
def test_shape_error_needs_two_distinct_frames_and_strong_votes(score, expected):
    tr, ev = fixture()
    tr["spans"][0]["b"] = tr["rows"][0]["b"] = 1800
    ev = Evidence([ev.samples[0], (1700, ev.samples[0][1])])

    class ObjectVotes(AdaptiveVotes):
        def __call__(self, name, mode, item, index):
            self.calls += 1
            if mode == "object":
                return dict(role="object", confidence=score if index else 99, reason="physical shape")
            return dict(role="unknown")

    result = audit(tr, ev, None, ObjectVotes(ids=[1]))
    assert result["role_audit"]["counts"] == {expected: 1}
    single = audit(tr, Evidence(ev.samples[:1]), None, ObjectVotes(ids=[1]))
    assert single["rows"] == tr["rows"]


def test_fuzzy_memory_requires_visual_confirmation_and_preserves_siblings():
    tr, ev = fixture()
    before = deepcopy(tr)
    result = audit(tr, ev, None, Votes("sign", "sign", ids=[3, 999]))
    item, = result["role_audit"]["decisions"]
    assert item["peer"] == 0 and item["status"] == "removed"
    assert [z["t"] for z in result["rows"]] == ["[깜짝!]", "아!"]
    assert tr == before
    assert tr["rows"][-1] == result["rows"][-1]


@pytest.mark.parametrize("roles", [("editorial",), ("sign", "story"), ("sign", None),
                                   ("sign", "poster"), ("sign", "editorial", "unknown")])
def test_weak_or_conflicting_evidence_is_not_removed(roles):
    tr, ev = fixture()
    assert audit(tr, ev, None, Votes(*roles))["rows"] == tr["rows"]


def test_corroborating_object_comparison_requires_a_prior_hit():
    tr, ev = fixture()
    votes = Votes("sign", "editorial", "sign")
    assert audit(tr, ev, None, votes)["role_audit"]["counts"] == {"removed": 1}
    plain = audit(dict(tr, filtered=[]), ev, None, Votes("sign", "editorial"))
    assert plain["role_audit"]["counts"] == {"keep": 1}


def test_track_matching_and_caption_budget_do_not_override_audio():
    tr, ev = fixture()
    result = audit(tr, ev, {"wh": [[1500,2100,"7320000",.90]]}, Votes())
    assert result["role_audit"]["counts"] == {"spoken": 1}
    v = Votes("sign", limit=1)
    assert audit(tr, ev, None, v)["rows"] == tr["rows"] and v.calls <= 1
    assert not audit(tr, Evidence(), None, Votes(ids=[1]))["role_audit"]["counts"].get("removed")


def test_missing_syllable_in_referenced_show_is_protected():
    s = line(1, "[하늘여행]")
    tr = dict(rows=pack([s, line(2,"[<하늘로 여행>에 출연한 배우]")]))
    assert mentioned(tr, s, None)


def test_fused_caption_without_one_to_one_ids_cannot_be_edited():
    tr, ev = fixture()
    tr["rows"][0]["t"] = "[한 문장]"
    assert audit(tr, ev, None, Votes("sign","sign"))["rows"] == tr["rows"]
    assert apply(tr, [dict(id=3,status="confirmed")])["rows"] == tr["rows"]


def test_corner_variants_get_cross_shot_comparisons_not_a_text_blacklist():
    spans = [line(i, f"[abcd{i}]", t, t+1000, xy=(70,45))
             for i,t in enumerate([1000, 21000, 41000])]
    spans.append(line(4, "대화", role="D"))
    tr = dict(rows=pack(spans), spans=spans)
    ev = Evidence([(s["a"]+100, [([40,30,100,60], s["t"], .99)]) for s in spans[:3]])
    result = audit(tr, ev, None, Votes("logo","logo","editorial","logo","unknown"))
    checks = result["role_audit"]["decisions"]
    assert all(len(x["witnesses"]) == 3 for x in checks)
    assert [x["id"] for x in result["spans"]] == [1, 2, 4]


def test_recheck_cli_is_opt_in_and_never_overwrites(tmp_path, monkeypatch):
    import json
    pytest.importorskip("av")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import vision
    from video_translate.hybrid23.__main__ import main
    from video_translate.hybrid23.runner import stages

    # Check the review CLI flags without requiring installed GPU model bundles.
    monkeypatch.setattr("video_translate.hybrid23.runner.raw_stages", lambda *_: [])
    assert "--review-roles" in stages(tmp_path/"movie.mp4", tmp_path, True)[-1][1]
    tr, ev = fixture()
    path, raw, out = tmp_path/"trace.json", tmp_path/"raw.jsonl", tmp_path/"new"
    path.write_text(json.dumps(tr))
    raw.write_text(json.dumps(ev.samples[0]))
    before = path.read_bytes()
    args = ["--recheck-trace", str(path), "--raw", str(raw), "--video", "movie.mp4",
            "--out", str(out), "--max-calls", "3"]
    with pytest.raises(SystemExit):
        main(args)
    votes = Votes("sign", "sign", limit=3)
    votes.skipped = votes.errors = 0
    monkeypatch.setattr(vision, "VisualReview", lambda *args, **kwargs: votes)
    args.extend(["--review", "--review-roles"])
    main(args)
    assert (out/"stable.ko.ass").is_file() and path.read_bytes() == before
    assert "732-0000" not in (out/"play.ko.srt").read_text()
    with pytest.raises(SystemExit):
        main(args)
