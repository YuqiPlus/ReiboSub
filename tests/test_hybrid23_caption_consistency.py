from types import SimpleNamespace

import pytest

from video_translate.hybrid23.caption_consistency import coverage, display_rows, neighbours, resolve
from video_translate.hybrid23.content_review import apply_reads
from video_translate.hybrid23.quality_gate import ensure_ready


def sample():
    spans = [dict(id=i, a=a, b=b, t=t, role="C", xy=[222, 333])
             for i, (a,b,t) in enumerate([(0,230,"[여름 악기 교실]"),(230,3100,"[여름 악기 교실]")])]
    spans[0]["t"] = "[여름 악기 고실]"
    rows = [dict(a=s["a"], b=s["b"], t=s["t"], ids=[s["id"]], order=s["id"], role="C")
            for s in spans]
    rows.append(dict(a=100, b=2000, t="안녕하세요", role="D", ids=[2], order=3, source="asr310"))
    p = dict(id=0, before=spans[0]["t"], variants=[["여름악기고실", 4]], flags=["brief"],
             status="uncertain", reads=[dict(text="여름 악기 교실", confidence=99, view=1, role="editorial")],
             context_vote=dict(decision="correct",text="여름 악기 교실",confidence=97,same_line=True))
    return dict(spans=spans,rows=rows),p


def test_short_unstable_label_corrected_only_with_independent_visual_read():
    tr,p = sample()
    resolve(tr,[p])
    assert p["evidence"] == "temporal"
    result = apply_reads(tr,[p],None)
    assert result["rows"][0]["t"] == "[여름 악기 교실]"
    assert result["rows"][0]["a"] == 0 and result["rows"][0]["b"] == 3100
    assert result["rows"][-1] == tr["rows"][-1]
    assert p["status"] == "corrected" and len(tr["rows"]) == 3


@pytest.mark.parametrize("change", ["different_line","changed","no_read","no_context","digit"])
def test_similarity_alone_never_collapses_titles(change):
    tr,p = sample()
    if change == "different_line":
        tr["spans"][0]["xy"][1] -= 36
    if change == "changed":
        p["context_vote"]["same_line"] = False
    if change == "no_read":
        p["reads"] = []
    if change == "no_context":
        p.pop("context_vote")
    if change == "digit":
        tr["spans"][0]["t"] = p["before"] = "[여름 악기 교실 2]"
        assert not neighbours(tr)
    resolve(tr,[p])
    assert p["status"] == "uncertain"


def test_missing_api_work_differs_from_genuine_uncertainty():
    tr,p = sample()
    p["context_vote"] = dict(decision="unknown")
    assert coverage(tr,[p])["complete"]
    assert coverage(tr,[p])["unresolved_ids"] == [0]
    del p["context_vote"]
    assert coverage(tr,[p])["missing_ids"] == [0]
    p["responded"] = [0,1]
    tr["role_audit"] = dict(decisions=[dict(id=9,status="budget")])
    assert coverage(tr,[p])["missing_ids"] == [9]


def test_failed_review_does_not_generate_glossary(monkeypatch):
    from video_translate.hybrid23 import quality_gate
    source = dict(pipeline="hybrid23",review_coverage={"source_quality":{"complete":False}})
    runtime = SimpleNamespace(state=dict(sources={"x":source},selected="x",media="video"),
                              app=SimpleNamespace(_agent_log=lambda *a:None),
                              session=SimpleNamespace(id="s"))
    def stop(code, message):
        raise RuntimeError(code)
    runtime.fail_internal = stop
    monkeypatch.setattr(quality_gate,"resume",lambda *a:None)
    with pytest.raises(RuntimeError,match="caption_review_incomplete"):
        ensure_ready(runtime)


def test_screen_projection_never_modifies_asr_or_evidence():
    tr,_ = sample()
    tr["content_audit"] = dict(decisions=[dict(status="reveal",id=0,continues=1)])
    tr["rows"][1].update(role="D",source="asr310")
    assert display_rows(tr) == tr["rows"]
    tr["rows"][1].pop("source")
    assert display_rows(tr)[0]["a"] == 0 and tr["rows"][1]["a"] == 230
