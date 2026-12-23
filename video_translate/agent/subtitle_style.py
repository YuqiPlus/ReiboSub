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


def format_chinese_file(translated, *, source=None, review=None, audit=None):
    from video_translate.agent.chinese_layout import reflow
    from video_translate.agent.translation_review import replace_only_cue_text
    path = Path(translated)
    cues = read_srt(path)
    layout = reflow(source, cues, review, audit if audit is not None else {}) if source else {}
    changes = {}
    for cue in cues:
        updated = chinese_line_endings(layout.get(cue.index, cue.text))
        if updated != cue.text:
            changes[cue.index] = updated
    if not changes:
        return str(path)
    output = path.with_name(f'{path.stem}.style_{uuid4().hex[:10]}.srt')
    with output.open('xb') as stream:
        stream.write(replace_only_cue_text(path.read_bytes(), changes))
    return str(output)


def format_agent_translation(source, translated, root):
    from scripts.asr_review_agent import llm_json

    audit = {}
    def review(prompt, batch):
        return llm_json(root, f'zh-layout-{uuid4().hex[:10]}', 'asr_correction',
                        prompt, {'candidates': batch})
    result = format_chinese_file(translated, source=source, review=review, audit=audit)
    if (source.get('pipeline') == 'hybrid23' and source.get('asr310_srt')
            and source.get('media') and source.get('trace') and source.get('speech_timing')):
        import json
        from video_translate.hybrid23.editorial import delivery_review
        from video_translate.agent.translation_review import replace_only_cue_text

        protected = set(source.get('protected_ids', ())) | set(source.get('patched_ids', ()))
        changes, audit['editorial'] = delivery_review(
            json.loads(Path(source['trace']).read_bytes()), json.loads(Path(source['speech_timing']).read_bytes()),
            source['media'], Path(root)/('editorial-'+uuid4().hex[:12]),
            read_srt(Path(source['path'])), read_srt(Path(result)), protected,
            traditional=target_language_code(source.get('target_language'))=='zh-hant')
        if changes:
            path = Path(result)
            output = path.with_name(f'{path.stem}.roles_{uuid4().hex[:10]}.srt')
            with output.open('xb') as stream:
                stream.write(replace_only_cue_text(path.read_bytes(), changes))
            result = str(output)
    return result, audit
