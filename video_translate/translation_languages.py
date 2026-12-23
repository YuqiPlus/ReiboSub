"""Translation targets, distinct from OCR/ASR source-language identifiers."""
from __future__ import annotations

TARGET_LANGUAGES = {'zh': '简体中文', 'zh-hant': '繁體中文', 'en': '英语', 'ja': '日语', 'ko': '韩语'}
_ALIASES = {
    'chinese': 'zh', '简体中文': 'zh', '中文': 'zh', 'zh-hans': 'zh', 'zh-cn': 'zh',
    '繁体中文': 'zh-hant', '繁體中文': 'zh-hant', 'zh-tw': 'zh-hant', 'zh-hk': 'zh-hant', 'zh-mo': 'zh-hant',
    'english': 'en', '英语': 'en', '英文': 'en',
    'japanese': 'ja', '日语': 'ja', '日文': 'ja',
    'korean': 'ko', '韩语': 'ko', '韩文': 'ko',
}


def target_language_code(value=None) -> str:
    raw = str(value or 'zh').strip().lower().replace('_', '-')
    code = _ALIASES.get(raw, raw)
    if code not in TARGET_LANGUAGES:
        raise ValueError('目标语言须选择简体中文、繁体中文、英语、日语或韩语')
    return code


def target_language_name(value=None) -> str:
    return TARGET_LANGUAGES[target_language_code(value)]


def default_translation_target(_url: str) -> str:
    return 'zh'


def generated_target_text(text: str, language: str) -> str:
    """Normalize generated Chinese text, never source or existing captions."""
    script = {'zh': 'simplified', 'zh-hant': 'traditional'}.get(target_language_code(language))
    if not script:
        return text
    from video_translate.chinese_script import convert_chinese_text
    return convert_chinese_text(text, script)


def target_track_matches(candidate: str, target: str) -> bool:
    """An explicitly labeled opposite Chinese script is not the same target."""
    from video_translate.video_source import caption_language
    tag = caption_language(candidate)
    code = target_language_code(target)
    if tag.split('-')[0] == 'zh':
        traditional = tag in {'zh-hant','zh-tw','zh-hk','zh-mo'} or tag.startswith('zh-hant-')
        return (code == 'zh-hant' and traditional) or (code == 'zh' and not traditional)
    return tag.split('-')[0] == code
