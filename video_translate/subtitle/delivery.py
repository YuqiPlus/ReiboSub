"""Optional local format exports. Never overwrite an existing different file."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
import os
from pathlib import Path
import tempfile

from video_translate.subtitle.convert import convert_subtitle_file


def copy_delivery_file(source: Path, destination: Path, *, version: str) -> Path:
    """Publish a complete copy; keep differing, possibly user-edited sidecars."""
    source, destination = source.resolve(), destination.resolve()
    content = source.read_bytes()
    digest = hashlib.sha256(content).hexdigest()[:12]
    version = ''.join(c for c in version if c.isalnum() or c in '-_')[:48] or digest
    alternatives = (destination, destination.with_name(f'{destination.stem}.run_{version}{destination.suffix}'),
                    destination.with_name(f'{destination.stem}.{digest}{destination.suffix}'))
    with tempfile.TemporaryDirectory(prefix='.subtitle-copy-', dir=destination.parent) as folder:
        temporary = Path(folder) / 'copy'
        temporary.write_bytes(content)
        for target in alternatives:
            try:
                os.link(temporary, target)
                return target
            except FileExistsError:
                if target.read_bytes() == content:
                    return target
    raise FileExistsError('字幕副本目标已有不同内容，未覆盖旧文件。')


def export_playback(source: Path, base: Path, *, version: str, layout=None) -> dict[str, str]:
    """Publish one standard SRT. Only add ASS if continuing lines need reserved space."""
    from video_translate.agent.stable_lanes import FILLER, stable_ass, stable_srt, verify_rendered
    from video_translate.subtitle.srt import read_srt

    cues = read_srt(source)
    result = {}
    if layout and layout.get('path'):
        try:
            plan = Path(layout['path']).read_bytes()
            if (layout.get('sha256') != hashlib.sha256(source.read_bytes()).hexdigest()
                    or layout.get('plan_sha256') != hashlib.sha256(plan).hexdigest()):
                raise ValueError('字幕或排版方案已更新')
            layout_data = json.loads(plan)
            changes = layout_data['changes']
            if not isinstance(changes, dict) or any(not isinstance(t,str) or not t.strip() for t in changes.values()):
                raise ValueError('无效排版')
            stitch = set(layout_data.get('stitch_ms', []))
            display = []
            for c in cues:
                text = changes.get(str(c.index), c.text)
                if (display and round(c.start * 1000) in stitch
                        and display[-1].end == c.start and display[-1].text == text):
                    display[-1] = replace(display[-1], end=c.end)
                else:
                    display.append(replace(c, text=text))
            cues = display
        except (OSError,ValueError,KeyError,TypeError):
            result['playback_warning'] = '场景排版记录缺失或与当前字幕不匹配，已使用稳定排版。'
    rendered = stable_srt(cues)
    # The planner rejects existing fillers. A new one means a row would
    # otherwise move when a different subtitle appears or disappears below it.
    fixed = FILLER in rendered
    in_project = base.resolve() != source.resolve()
    with tempfile.TemporaryDirectory(prefix='.playback-', dir=base.parent) as folder:
        standard = source
        if rendered != source.read_text(encoding="utf-8-sig"):
            standard = Path(folder) / 'standard.srt'
            standard.write_text(rendered, encoding='utf-8-sig')
        verify_rendered(cues, standard)
        if in_project:
            result['translated_sidecar'] = str(copy_delivery_file(standard, base, version=version))
        elif standard != source:
            # No media directory (e.g. isolated experiments): keep the clean task file.
            dest = base.with_suffix('.play.srt')
            result['playback_srt'] = str(copy_delivery_file(standard, dest, version=version))
        if not fixed:
            return result
        try:
            temporary = Path(folder) / 'fixed.ass'
            temporary.write_text(stable_ass(cues), encoding='utf-8-sig')
            verify_rendered(cues, temporary)
            destination = base.with_suffix('.固定轨道.ass')
            result['playback_ass'] = str(copy_delivery_file(temporary, destination, version=version))
        except (ValueError, OSError):
            result['playback_warning'] = '固定轨道 ASS 未能生成，已保留排版后的 SRT。'
    return result


def export_bcc(source: Path) -> Path:
    source = source.expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix='.bcc-export-', dir=source.parent) as folder:
        temporary = Path(folder) / 'export.bcc'
        convert_subtitle_file(source, temporary, output_format='bcc')
        content = temporary.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        for destination in (source.with_suffix('.bcc'), source.with_name(f'{source.stem}.{digest}.bcc')):
            try:
                os.link(temporary, destination)  # Atomic and exclusive, unlike replace().
                return destination
            except FileExistsError:
                if destination.read_bytes() == content:
                    return destination
        raise FileExistsError('BCC 目标已有不同内容，未覆盖；SRT 保持不变。')
