"""House style for new Agent translations, never an in-place subtitle edit."""
from pathlib import Path
import re
from uuid import uuid4

from video_translate.subtitle.srt import read_srt
from video_translate.translation_languages import target_language_code


EVIDENCE_TRANSLATION_VERSION = 1
_CLOSERS = '」』”’）》〉】〕］]）)"\''
_FINAL_PUNCTUATION = re.compile(r'(?:[，,。､｡]+|(?<![.．])[.．])$')


def enabled(state):
    return state.get('evidence_translation_version') == EVIDENCE_TRANSLATION_VERSION and state.get('controller_version',1)>=2


def chinese_style_enabled(state):
    return enabled(state) and target_language_code(state.get('target_language')) in {'zh','zh-hant'}


def chinese_line_endings(text):
    lines = []
    for line in text.split('\n'):
        value = line.rstrip()
        if not value:
            lines.append(line)
            continue
        # Closing quotation or caption marks are not themselves punctuation to strip.
        candidate = value
        while True:
            core = candidate.rstrip(_CLOSERS)
            stripped = _FINAL_PUNCTUATION.sub('', core.rstrip()).rstrip() + candidate[len(core):]
            if stripped == candidate:
                break
            candidate = stripped
        if re.search(r'[\w!?！？…]|\.{2,}|．{2,}', candidate):
            value = candidate
        lines.append(value)
    return '\n'.join(lines)


def format_chinese_file(translated):
    from video_translate.agent.translation_review import replace_only_cue_text
    path = Path(translated)
    changes = {}
    for cue in read_srt(path):
        updated = chinese_line_endings(cue.text)
        if updated != cue.text:
            changes[cue.index] = updated
    if not changes:
        return str(path)
    output = path.with_name(f'{path.stem}.style_{uuid4().hex[:10]}.srt')
    with output.open('xb') as stream:
        stream.write(replace_only_cue_text(path.read_bytes(), changes))
    return str(output)
