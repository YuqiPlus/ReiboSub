"""High-precision fixed text anchors on the OCR scan's 960 x 540 canvas."""

from collections import defaultdict
from statistics import median

from .lines import key


def anchors(samples):
    """Require the same compact text AND tight geometry across the whole clip."""
    if len(samples) < 12 or samples[-1][0] - samples[0][0] < 30000:
        return []
    groups = defaultdict(list)
    for ms, boxes in samples:
        for box, text, p in boxes:
            x, y, r, b = box
            word = key(text)
            if (p < .8 or len(word) < 3 or not (10 <= r-x <= 200 and 9 <= b-y <= 70)
                    or not (r < 290 or x > 670 or b < 110)):
                continue
            groups[word].append((ms, box))
    found = []
    for word, hits in groups.items():
        if len(hits) < len(samples) * .6:
            continue
        rect = [round(median(v)) for v in zip(*(box for _, box in hits))]
        times = {ms for ms, box in hits if max(abs(a-b) for a, b in zip(box, rect)) <= 6}
        duration = samples[-1][0] - samples[0][0]
        if len(times) >= .6 * len(samples) and max(times) - min(times) >= .8 * duration:
            found.append(dict(text=word, box=rect, hits=len(times)))
    return found


def inside(box, anchor):
    x, y, r, b = anchor["box"]
    a, c, d, e = box
    area = max(1, (d-a) * (e-c))
    overlap = max(0, min(r+4, d) - max(x-4, a)) * max(0, min(b+4, e) - max(y-4, c))
    return overlap >= .8 * area


def _edges(image, box):
    import cv2
    import numpy as np

    x, y, r, b = box
    gray = cv2.cvtColor(image[y:b, x:r], cv2.COLOR_BGR2GRAY)
    return np.stack([cv2.Sobel(gray, cv2.CV_32F, dx, dy)
                     for dx, dy in ((1, 0), (0, 1))])


def learn_masks(samples, images):
    """Median stroke templates, learned from sparse unmasked OCR probes."""
    import numpy as np

    masks = []
    for anchor in anchors(samples):
        box = anchor["box"]
        if not (0 <= box[0] < box[2] <= 960 and 0 <= box[1] < box[3] <= 540):
            continue
        patches = [_edges(image, box) for image, (_, boxes) in zip(images, samples)
                   if any(key(text) == anchor["text"] and inside(rect, anchor)
                          for rect, text, _ in boxes)]
        if len(patches) < 8:
            continue
        template = np.median(patches, axis=0)
        energy = float(np.linalg.norm(template))
        if energy > 15 * template.size ** .5:
            masks.append((anchor, template / energy))
    return masks


def masked_frame(image, masks):
    """Never paint the original frame, or a slot where the mark disappeared."""
    import numpy as np

    result = image
    for anchor, template in masks:
        edges = _edges(image, anchor["box"])
        correlation = (edges * template).sum() / max(1., float(np.linalg.norm(edges)))
        if correlation < .48:
            continue
        if result is image:
            result = image.copy()
        x, y, r, b = anchor["box"]
        result[y:b, x:r] = 0
    return result
