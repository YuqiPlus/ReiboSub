"""Sample the underlying frame for soft ASS plates. No video is written."""
from __future__ import annotations


def sample(rows, video):
    import cv2
    import numpy as np

    # One pass over the video, one palette per track. Do not chase noise
    # frame by frame or repaint a caption each time a voice comes and goes.
    cap = cv2.VideoCapture(str(video))
    index = -1
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not cap.isOpened() or not fps > 0:
            raise ValueError("无法读取原视频")
        for r in sorted((x for x in rows if x["mask"]), key=lambda x: x["start"] + x["end"]):
            target = round((r["start"]+r["end"]) * fps / 2000)
            while index < target:
                if not cap.grab():
                    raise ValueError("原视频长度与字幕不符")
                index += 1
            ok, frame = cap.retrieve()
            if not ok:
                raise ValueError("无法提取背景色")
            l, t, h, b = r["box"]
            sy, sx = frame.shape[0]/540, frame.shape[1]/960
            roi = frame[round(t*sy):round(b*sy), round(l*sx):round(h*sx)]
            count = max(1, min(24, round((h-l)/40)))
            small = cv2.resize(roi, (count*10, 28), interpolation=cv2.INTER_AREA)
            # Suppress white letters and dark outlines before low-pass filtering.
            color = cv2.GaussianBlur(cv2.medianBlur(small, 5), (0, 0), 4)
            palette = np.percentile(color.reshape(28, count, 10, 3), 38, axis=(0, 2))
            r["palette"] = ["%02X%02X%02X" % tuple(map(int, c)) for c in palette]
    finally:
        cap.release()


def plate(row, a, b):
    """Feathered drawing layers, kept separate from selectable text."""
    l, t, r, d = row["rect"]
    palette = row.get("palette") or ["554D47"]
    if row.get("plate") and row.get("palette"):
        # ASS cannot sample live video. One low-chroma, soft-edged backing
        # avoids dark joints where many independently blurred tiles met.
        from statistics import median

        channels = [median(int(c[i:i+2], 16) for c in palette) for i in (0,2,4)]
        mid = sum(channels)/3
        color = "".join(f"{round(0.62*mid+0.28*v+10):02X}" for v in channels)
        w,h = r-l,d-t
        k = min(38, w//5, h//4)
        blur = min(13,max(4,h//12))
        path = (f"m {k} 0 l {w-k} 0 b {w} 0 {w} 0 {w} {k} "
                f"l {w} {h-k} b {w} {h} {w} {h} {w-k} {h} "
                f"l {k} {h} b 0 {h} 0 {h} 0 {h-k} "
                f"l 0 {k} b 0 0 0 0 {k} 0")
        base = (f"Dialogue: 0,{a},{b},Base,RS_Mask,0,0,0,,"
                f"{{\\an7\\pos({l},{t})\\bord0\\shad0\\blur{blur}\\1c&H{color}&\\1a&H00&\\p1}}"
                f"{path}{{\\p0}}\n")
        # Blend the flanks into that continuous base without visible seams.
        if w < 240 or len(palette) < 4:
            return base
        n = len(palette)//3
        for x, shades in ((l, palette[:n]), (l+w//2,palette[-n:])):
            tint = "".join(f"{round(median(int(c[i:i+2],16) for c in shades)):02X}"
                           for i in (0,2,4))
            radius=min(40,h//4)
            base+=(f"Dialogue: 0,{a},{b},Base,RS_Mask,0,0,0,,"
                   f"{{\\an7\\pos({x},{t})\\bord0\\shad0\\blur{radius}\\1c&H{tint}&\\1a&H40&\\p1}}"
                   f"m 0 0 l {w//2} 0 {w//2} {h} 0 {h}{{\\p0}}\n")
        return base
    tile = bool(row.get("tile"))
    blur = 6 if tile else max(8, min(18, (d-t)//6))
    alpha = "00" if row.get("palette") else "70"
    pieces = []
    n = len(palette)
    for i, color in enumerate(palette):
        x = round(l+(r-l)*i/n) - (blur if i else 0)
        end = round(l+(r-l)*(i+1)/n) + (blur if i+1<n else 0)
        w, h = end-x, d-t
        pieces.append(f"Dialogue: 0,{a},{b},Base,RS_Mask,0,0,0,,"
                      f"{{\\an7\\pos({x},{t})\\bord0\\shad0\\blur{blur}\\1c&H{color}&\\1a&H{alpha}&\\p1}}"
                      f"m 0 0 l {w} 0 {w} {h} 0 {h}{{\\p0}}\n")
    return "".join(pieces)
