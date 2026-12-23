from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from video_translate.subtitle import waveform


@pytest.mark.parametrize('a,length',[(-1,24),(0,0),(0,65),('NaN',2),(0,'Inf'),(86401,4)])
def test_waveform_rejects_unbounded_windows_before_media_or_ffmpeg(a,length,tmp_path):
    with pytest.raises(ValueError,match='窗口无效'):
        waveform.audio_waveform(tmp_path/'does-not-exist.mp4',a,length)


def test_waveform_extracts_only_selected_audio_and_caches_per_revision(tmp_path,monkeypatch):
    media=tmp_path/'video.mp4'
    media.write_bytes(b'media')
    runner=Mock(return_value=SimpleNamespace(returncode=0,stdout=b'\x00\x40'*4000))
    monkeypatch.setattr(waveform.shutil,'which',lambda _: '/tools/ffmpeg')
    monkeypatch.setattr(waveform.subprocess,'run',runner)
    payload=waveform.audio_waveform(media,'3','1')
    args=runner.call_args.args[0]
    assert args[args.index('-ss')+1]=='3.0' and args[args.index('-t')+1]=='1.0'
    assert args[args.index('-map')+1]=='0:a:0'
    assert args[args.index('-protocol_whitelist')+1]=='file,pipe'
    assert payload['peaks']==[.5]*80+[0]*80
    assert waveform.audio_waveform(media,3,1)==payload and runner.call_count==1
    media.write_bytes(b'a new version')
    waveform.audio_waveform(media,3,1)
    assert runner.call_count==2
