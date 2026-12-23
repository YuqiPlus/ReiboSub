from pathlib import Path

import pytest

from video_translate.agent.review_status import describe


@pytest.mark.parametrize('data,info,expected',[
    ({'status':'running','phase':'autonomous_ocr'},None,'not_generated'),
    ({'status':'running','phase':'generate_glossary'},None,'generating'),
    ({'status':'running','phase':'prepare_glossary_candidates','result':{'glossary_path':'a'}},{'exists':True,'summary':{'total':3}},'generating'),
    ({'status':'waiting','phase':'review_glossary','result':{'glossary_path':'a'}},{'exists':True,'summary':{'total':0}},'empty'),
    ({'status':'waiting','phase':'review_glossary','result':{'glossary_path':'a'}},{'exists':True,'summary':{'total':3}},'ready'),
    ({'status':'waiting','phase':'review_glossary','result':{'glossary_path':'a'}},{'exists':False},'missing'),
    ({'status':'failed','phase':'autonomous_captions'},None,'failed'),
    ({'current_stage':'autonomous_failed','stages':{}},None,'failed'),
    ({'current_stage':'autonomous_checkpoint','stages':{}},None,'not_generated'),
    ({'status':'failed','result':{'autonomous_internal_error':{'code':'tool_budget_exhausted'}}},None,'not_generated'),
    ({'current_stage':'glossary_review','stages':{'glossary':{'glossary_path':'a'}}},{'summary':{'total':0}},'empty'),
    ({'status':'done','result':{'requires_translation':False}},None,'not_required'),
    ({'status':'done'},None,'not_required'),
    ({'status':'failed','phase':'autonomous_decide','result':{'glossary_path':'g','translation_use_glossary':True,
      'glossary_digest':'digest','translation_glossary_path':'frozen.yaml'}},None,'approved'),
    ({'current_stage':'autonomous_failed','stages':{'glossary':{'status':'reviewed','glossary_path':'g'}}},None,'approved'),
    ({'status':'waiting','phase':'review_glossary','result':{'glossary_path':'g'}},{'summary':{'total':1,'reviewed':1}},'ready'),
    ({'status':'done','phase':'done','result':{'glossary_path':'a'}},{'exists':True,'summary':{'total':0}},'approved'),
    ({'status':'cancelled'},None,'not_generated'),
])
def test_review_states_are_distinct_without_auto_approving(data,info,expected):
    before=repr(data)
    report=describe(data,info)
    assert report['state']==expected and report['message'] and report['label']
    assert repr(data)==before


def test_public_status_distinguishes_missing_invalid_and_empty_files(tmp_path,monkeypatch):
    from video_translate import web_agent as web
    monkeypatch.setattr(web,'ROOT',tmp_path)
    monkeypatch.setattr(web,'_ensure_web_readable',lambda _:None)
    path=tmp_path/'glossary.yaml'
    data={'status':'waiting','phase':'review_glossary','result':{'glossary_path':str(path)}}
    assert web._with_glossary_status(data)['glossary_review_status']['state']=='missing'
    path.write_text('characters: []\nterms: []\n')
    assert web._with_glossary_status(data)['glossary_review_status']['state']=='empty'
    path.write_text('characters:\n- source: 혜연\n  zh: ""\n  reviewed: false\n')
    report=web._with_glossary_status(data)['glossary_review_status']
    assert report['state']=='ready' and report['total']==1 and report['reviewed']==0
    path.write_text('characters: [\n')
    assert web._with_glossary_status(data)['glossary_review_status']['state']=='missing'
