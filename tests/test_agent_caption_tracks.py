import pytest

from video_translate.agent import autonomous as agent,caption_tracks as tracks


def state():
    return {'language':'korean','captions':[{'lang':str(i),'kind':'auto'} for i in range(70)]+[
        {'lang':'ko','kind':'auto'},{'lang':'ko-orig','kind':'auto'},
        {'lang':'en','kind':'manual'},{'lang':'zh-Hans','kind':'manual'},
        {'lang':'ky','kind':'auto'},{'lang':'la','kind':'auto'}]}


def test_catalog_gives_exact_ids_and_excludes_unrelated_machine_translations():
    s=state()
    assert {c['track_id'] for c in tracks.catalog(s)}=={'auto:ko','auto:ko-orig','manual:en','manual:zh-Hans'}
    assert tracks.resolve(s,{'track_id':'auto:ko-orig'})[0]==71
    s['captions'].reverse()
    assert tracks.resolve(s,{'track_id':'auto:ko-orig'})[1]['lang']=='ko-orig'
    assert set(agent.SPEC['captions'].arguments)=={'track_id'}


@pytest.mark.parametrize('args',[{'index':75},{'track_id':'auto:la'},{'index':74},
                                 {'track_id':'auto:ko-orig','index':75},{'track_id':'ko-orig'}])
def test_wrong_language_or_ambiguous_identity_is_rejected_before_download(args):
    with pytest.raises(ValueError):tracks.resolve(state(),args)


def test_bilibili_auto_track_and_original_auto_caption_work_with_unknown_audio_language():
    s={'language':'auto','probe':{'source_type':'bilibili'},'captions':[{'kind':'auto','lang':'ai-zh'}]}
    assert tracks.resolve(s,{'track_id':'auto:ai-zh'})[1]['lang']=='ai-zh'
    s={'language':'auto','captions':[{'kind':'auto','lang':'ko-orig'},{'kind':'auto','lang':'la'}]}
    assert [c['track_id'] for c in tracks.catalog(s)]==['auto:ko-orig']


def test_duplicate_track_id_is_not_silently_resolved_to_another_entry():
    s=state();s['captions'].append({'lang':'ko-orig','kind':'auto'})
    with pytest.raises(ValueError,match='不唯一'):tracks.resolve(s,{'track_id':'auto:ko-orig'})
