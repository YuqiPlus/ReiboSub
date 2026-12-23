"""Small, read-only audio previews for the subtitle timing workspace."""
from array import array
from functools import lru_cache
import math
from pathlib import Path
import shutil
import subprocess
import sys
from threading import BoundedSemaphore


SAMPLE_RATE = 8000
BUCKETS = 160
MAX_WINDOW = 64
PREVIEW_SLOTS = BoundedSemaphore(2)


def pcm_peaks(pcm, count):
    """Return a normalized envelope including a silent tail if the clip ends."""
    samples = array('h')
    samples.frombytes(pcm[:len(pcm)//2*2])
    if sys.byteorder != 'little':
        samples.byteswap()
    size = round(count*SAMPLE_RATE)
    values = []
    for i in range(BUCKETS):
        lo,hi = i*size//BUCKETS,(i+1)*size//BUCKETS
        values.append(round(max((abs(n) for n in samples[lo:hi]),default=0)/32768,4))
    return values


@lru_cache(maxsize=96)
def _decode(path, _revision, start, duration):
    executable = shutil.which('ffmpeg')
    if not executable:
        raise ValueError('服务器没有找到 FFmpeg，仍可使用时间输入和视频试听')
    if not PREVIEW_SLOTS.acquire(timeout=2):
        raise ValueError('波形预览繁忙，请稍后再试')
    try:
        process = subprocess.run(
            [executable,'-hide_banner','-v','error','-nostdin','-threads','1','-protocol_whitelist','file,pipe',
             '-ss',str(start),'-i',path,'-t',str(duration),'-map','0:a:0',
             '-vn','-ac','1','-ar',str(SAMPLE_RATE),'-c:a','pcm_s16le','-f','s16le','pipe:1'],
            capture_output=True,timeout=12,check=False)
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError('无法读取这一段的原音，仍可手动校时') from None
    finally:
        PREVIEW_SLOTS.release()
    if process.returncode or not process.stdout:
        raise ValueError('这个区间没有可用的音轨')
    return tuple(pcm_peaks(process.stdout,duration))


def audio_waveform(path, start, duration):
    try:
        a,length=float(start),float(duration)
    except (TypeError,ValueError):
        raise ValueError('波形时间必须是数字') from None
    if not (math.isfinite(a) and math.isfinite(length) and 0<=a<=86400 and .5<=length<=MAX_WINDOW):
        raise ValueError('波形窗口无效，单次最多 64 秒')
    a,length=round(a,3),round(length,3)
    path=Path(path)
    stats=path.stat()
    return {'start':a,'duration':length,'peaks':list(_decode(str(path),(stats.st_mtime_ns,stats.st_size),a,length))}
