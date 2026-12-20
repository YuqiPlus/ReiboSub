from video_translate.agent import subtitle_style
from video_translate.subtitle.srt import read_srt


def test_chinese_line_endings_keep_expressive_punctuation_and_inner_punctuation():
    assert subtitle_style.chinese_line_endings(
        '宥智：喂，我们走吧。\n[你来了，]\n等等……\n真的？\n快走！\n好吧...\n太好了！！\n“这就来。”\n9.83秒,'
    ) == '宥智：喂，我们走吧\n[你来了]\n等等……\n真的？\n快走！\n好吧...\n太好了！！\n“这就来”\n9.83秒'
    assert subtitle_style.chinese_line_endings('……。\n我们走吧.,\n「好。」。')=='……\n我们走吧\n「好」'


def test_formatter_creates_a_new_file_without_changing_timing_or_input(tmp_path):
    path=tmp_path/'original.srt'
    raw='1\r\n00:00:02,000 --> 00:00:03,100\r\n我来了。\r\n\r\n2\r\n00:00:05,000 --> 00:00:06,000\r\n你呢？\r\n'
    path.write_bytes(raw.encode('utf-8'))
    result=subtitle_style.format_chinese_file(path)
    assert str(path)!=result and path.read_bytes()==raw.encode('utf-8')
    from pathlib import Path
    cues=read_srt(Path(result))
    assert [(c.index,c.start,c.end,c.text) for c in cues]==[(1,2,3.1,'我来了'),(2,5,6,'你呢？')]
    assert subtitle_style.format_chinese_file(result)==result


def test_style_only_applies_to_new_chinese_generated_translation():
    state={'controller_version':2,'evidence_translation_version':1,'target_language':'zh'}
    assert subtitle_style.chinese_style_enabled(state)
    assert not subtitle_style.chinese_style_enabled({**state,'target_language':'en'})
    assert not subtitle_style.chinese_style_enabled({'controller_version':2,'target_language':'zh'})
