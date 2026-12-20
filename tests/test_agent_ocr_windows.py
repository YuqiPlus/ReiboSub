import json
from pathlib import Path

import pytest

from video_translate.agent import ocr_candidates as candidates, ocr_finalize, ocr_windows as windows
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt
from video_translate.pipeline import CueTimingConfig


def cue(a, b, text):
    return SubtitleCue(1, a, b, text)


def test_dense_window_splits_without_dropping_instantaneous_or_crossing_tracks():
    rows = [{'start': x, 'end': x} for x in (0, 2, 5, 7, 10)]
    plan = windows.plan(rows + [{'start': 0, 'end': 10}], 10_000, limit=4)
    assert [(w['lo_ms'], w['hi_ms']) for w in plan] == [(0, 5000), (5000, 10000)]
    assert all(w['tracks_with_context'] == 4 for w in plan)
    with pytest.raises(ValueError, match='过密'):
        windows.plan([{'start': 2, 'end': 2}]*5, 10_000, limit=4)


def test_seam_only_dedup_never_joins_a_repetition_after_a_pause(tmp_path):
    a, b = tmp_path/'a.srt', tmp_path/'b.srt'
    write_srt([cue(0, 1, '첫말'), cue(1, 2.5, '겹치는 말'), cue(2.5, 3, '右侧上下文')], a)
    write_srt([cue(.4, 1.5, '左侧上下文'), cue(1.5, 2.5, '겹치는 말'), cue(2.6, 3, '겹치는 말'),
               cue(3.1, 4.2, '끝')], b)
    plan = [{'lo_ms': 0, 'hi_ms': 2000}, {'lo_ms': 2000, 'hi_ms': 4000}]
    result = windows.stitch(plan, [a,b])
    assert [(x.index,x.start,x.end,x.text) for x in result] == [
        (1,0,1,'첫말'),(2,1,2.5,'겹치는 말'),(3,2.6,3,'겹치는 말'),(4,3.1,4,'끝')]
    with pytest.raises(ValueError, match='尚未全部完成'):
        windows.stitch(plan, [a])
    write_srt([cue(1,2,'네')],a);write_srt([cue(2,2.5,'네')],b)
    assert len(windows.stitch(plan,[a,b]))==2


def test_per_window_receipts_resume_only_matching_complete_inputs(tmp_path):
    root = tmp_path/'candidate'; root.mkdir()
    cues = [cue(298,301,'两边都有的真字幕'), cue(302,304,'新对白')]
    windows.write_inputs(root,[{'start':298,'end':301}],[],cues,'raw',305)
    plan = windows.load_plan(root)
    calls = []
    def refine(inputs,out):
        calls.append(inputs.name)
        if inputs.name == 'window-001' and calls.count(inputs.name) == 1:
            (out/'source.v3.refined.srt').write_text('interrupted')
            raise RuntimeError('provider unavailable')
        for name in ocr_finalize.ARTIFACTS[:2]:
            write_srt(read_srt(inputs/'source.machine.srt'), out/name)
        (out/'ocr_v3_layers.json').write_text('{}')
    paths = [tmp_path/v for v in ('failed','retry','changed')]; [p.mkdir() for p in paths]
    with pytest.raises(RuntimeError,match='unavailable'):
        ocr_finalize.refine_windows(root,paths[0],plan,refine,'policy')
    assert not list(paths[0].glob('*.srt'))
    ocr_finalize.refine_windows(root,paths[1],plan,refine,'policy')
    assert calls.count('window-000') == 1 and calls.count('window-001') == 2
    assert [(c.start,c.end,c.text) for c in read_srt(paths[1]/ocr_finalize.ARTIFACTS[1])] == [
        (298,301,'两边都有的真字幕'),(302,304,'新对白')]
    assert windows.check_final(root,paths[1],'raw')['cue_count']==2
    with pytest.raises(ValueError, match='不属于'):
        windows.check_final(root,paths[1],'unrelated')
    write_srt([cue(10,11,'无依据的改动')],paths[1]/ocr_finalize.ARTIFACTS[1])
    with pytest.raises(ValueError, match='证据不一致'):
        windows.check_final(root,paths[1],'raw')
    first = next((root/'window-results/window-000').glob('*/complete.json'))
    (first.parent/ocr_finalize.ARTIFACTS[1]).write_text('unexpected edit')
    ocr_finalize.refine_windows(root,paths[2],plan,refine,'policy')
    assert calls.count('window-000') == 2 and calls.count('window-001') == 2
    assert (first.parent/ocr_finalize.ARTIFACTS[1]).read_text() == 'unexpected edit'
    (root/'window-001/ocr_boxes.json').write_text('[{}]')
    with pytest.raises(ValueError,match='发生变化'):
        windows.load_plan(root)


def test_legacy_whole_film_failure_reuses_validated_noise_audit(tmp_path,monkeypatch):
    from test_agent_ocr_candidates import fixture
    raw=tmp_path/'raw'; raw.mkdir(); tracks=fixture()
    tracks[-1]['start']+=302; tracks[-1]['end']+=302
    for box in tracks[-1]['boxes']:box['time']+=302
    (raw/'tracks.json').write_text(json.dumps(tracks))
    (raw/'run.yaml').write_text('ocr: {}')
    args=dict(language='korean',width=100,height=100,vision={},progress=lambda *a:None,cue_timing=CueTimingConfig(),duration=305)
    history=tmp_path/'ocr_candidates_a'
    candidates.prepare(raw,history,llm_json=lambda *args:{'groups':[]},**args)
    prior=candidates.completed_review(tmp_path,windows.digest(raw/'tracks.json'))
    saved=prior.read_bytes()
    monkeypatch.setattr(windows,'TRACK_LIMIT',4)
    report=candidates.prepare(raw,tmp_path/'new',completed_report=prior,
        llm_json=lambda *a:pytest.fail('should not repeat an audited request'),**args)
    assert prior.read_bytes()==saved and candidates.completed_review(tmp_path,'other') is None
    assert report['window_count']==2 and report['kept_tracks']==5
    assert json.loads(Path(report['report']).read_text())['reused_from']==str(prior)
    tampered=json.loads(saved); tampered['quarantined_ids']=[1]
    bad=tmp_path/'tampered.json'; bad.write_text(json.dumps(tampered))
    calls=[]
    candidates.prepare(raw,tmp_path/'check',completed_report=bad,
        llm_json=lambda *a:calls.append(1) or {'groups':[]},**args)
    assert calls and not json.loads((tmp_path/'check/candidate-review.json').read_text())['quarantined_ids']


def test_glossary_handoff_binds_only_a_verified_screen_source_and_never_translates(tmp_path):
    from copy import deepcopy
    from video_translate.agent import autonomous
    raw=tmp_path/'raw'; raw.mkdir(); (raw/'tracks.json').write_text('[]')
    sha=windows.digest(raw/'tracks.json')
    root=tmp_path/'checked'; root.mkdir(); out=tmp_path/'new';out.mkdir()
    windows.write_inputs(root,[],[],[cue(2,3,'원문')],sha,305)
    (root/'candidate-review.json').write_text(json.dumps({'raw_tracks':str(raw/'tracks.json'),'raw_sha256':sha}))
    def refine(inputs,dest):
        for name in ocr_finalize.ARTIFACTS[:2]:write_srt(read_srt(inputs/'source.machine.srt'),dest/name)
        (dest/'ocr_v3_layers.json').write_text('{}')
    ocr_finalize.refine_windows(root,out,windows.load_plan(root),refine,'test')
    old={'internal_error':{'code':'old'},'ocr_raw':{'directory':str(raw),'tracks_sha256':sha},
         'language':'korean','events':[{'tool':'ocr','status':'done'}],'sources':{},'counts':{},'user_clues':[]}
    before=deepcopy(old); candidate={'debug_dir':str(root)}
    recovered=windows.glossary_checkpoint(old,candidate,out)
    assert old==before and recovered['events'][0]==old['events'][0]
    assert recovered['sources'][recovered['selected']]['ocr_windows']['cue_count']==1
    assert recovered['execution_policy']['source_sha256']==windows.digest(out/'source.v3.layered.srt')
    assert recovered['execution_policy']['stop_at_glossary'] and 'glossary_review' not in recovered
    assert 'translate' not in {t.name for t in autonomous.ready(recovered)}
    with pytest.raises(ValueError,match='未选定原文'):
        windows.glossary_checkpoint({**old,'translated':'existing.srt'},candidate,out)
