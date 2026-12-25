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


def export_playback(source: Path, base: Path, *, version: str, layout=None, viewing=False) -> dict[str, str]:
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
            bridges = {ms for edit in layout_data.get("sentence_qc", {}).get("edits", [])
                       if edit.get("status") == "applied" for ms in edit.get("bridges", [])}
            from video_translate.agent.role_conflict import retime
            reviewed = [replace(c, text=changes.get(str(c.index), c.text)) for c in cues]
            display = []
            timed = retime(reviewed, layout_data.get("sentence_qc", {}).get("timing"))
            turn_edits = layout_data.get("turn_layout", {}).get("edits", [])
            if turn_edits:
                from video_translate.agent import turn_layout
                try:
                    timed = turn_layout.apply(timed, turn_edits)
                except (ValueError, KeyError, TypeError):
                    result['playback_warning'] = '轮流对白与底稿不一致，已保留此前的场景排版。'
            for c in timed:
                text = c.text
                if (display and round(c.start * 1000) in stitch
                        and display[-1].text == text
                        and (display[-1].end == c.start or (
                            round(c.start * 1000) in bridges
                            and 0 < round((c.start - display[-1].end) * 1000) <= 300))):
                    display[-1] = replace(display[-1], end=c.end)
                else:
                    display.append(replace(c, text=text))
            cues = display
        except (OSError,ValueError,KeyError,TypeError):
            result['playback_warning'] = '场景排版记录缺失或与当前字幕不匹配，已使用稳定排版。'
    viewing_ass = None
    if viewing:
        from video_translate.agent import viewing_layout
        try:
            rendered, viewing_ass = viewing_layout.render(cues)
        except (ValueError, OSError, RuntimeError) as exc:
            # Never solve an infeasible layout by cutting words or shortening speech.
            rendered = stable_srt(cues)
            warning = '观影排版无法安全完成，已保留原稳定排版。'
            if isinstance(exc, viewing_layout.LayoutOverflow):
                warning = f'{exc}，已保留原稳定排版。'
            result['playback_warning'] = result.get('playback_warning', '') + warning
    else:
        rendered = stable_srt(cues)
    # The planner rejects existing fillers. A new one means a row would
    # otherwise move when a different subtitle appears or disappears below it.
    fixed = FILLER in rendered or (viewing_ass is not None and viewing_layout.MARK in rendered)

    def verify(path, expected):
        if viewing_ass is None:
            verify_rendered(cues, path)
        elif path.read_text(encoding='utf-8-sig') != expected:
            raise ValueError('观影排版文件与已校验的时间轴或内容不符')
    in_project = base.resolve() != source.resolve()
    with tempfile.TemporaryDirectory(prefix='.playback-', dir=base.parent) as folder:
        standard = source
        if rendered != source.read_text(encoding="utf-8-sig"):
            standard = Path(folder) / 'standard.srt'
            standard.write_text(rendered, encoding='utf-8-sig')
        verify(standard, rendered)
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
            ass = viewing_ass if viewing_ass is not None else stable_ass(cues)
            temporary.write_text(ass, encoding='utf-8-sig')
            verify(temporary, ass)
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
