"""Local WHAMR16k separation only for overlapping speaker turns."""

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

from video_translate.cache import (
    cuda_library_dirs,
    default_cache_dir,
    prepend_library_path,
)
from video_translate.ocr4.turns import audio

RATE = 16000
REV = "21a5b500c6f52fddc387c5d9e5fb13ffd6f039c5"
SHAS = {
    "decoder": "2d959cb46de5b15f008bf5476cf7c19bc680b310c7e10883e3eddfdbde533cb8",
    "encoder": "31d23d395a408b887b8f6ac01e477f00bcba27f95785426359fb52d52f1dc6ed",
    "masknet": "e5fb8c690668e5d1bbbc9a8256974577093a09cd08e845e9f30024fdd33472ce",
}


def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def separator(folder, device):
    import torch
    from speechbrain.lobes.models.dual_path import (
        Decoder,
        Dual_Path_Model,
        Encoder,
        SBTransformerBlock,
    )

    for name, h in SHAS.items():
        if sha(folder / (name + ".ckpt")) != h:
            raise ValueError(f"Unexpected official weight fingerprint: {name}")
    # Architecture from the fixed publisher revision. No downloaded Python or YAML
    # is executed. Only tensor state dictionaries are admitted.
    block = lambda: SBTransformerBlock(
        num_layers=8,
        d_model=256,
        nhead=8,
        d_ffn=1024,
        dropout=0,
        use_positional_encoding=True,
        norm_before=True,
    )
    model = {
        "encoder": Encoder(kernel_size=16, out_channels=256),
        "masknet": Dual_Path_Model(
            num_spks=2,
            in_channels=256,
            out_channels=256,
            num_layers=2,
            K=250,
            intra_model=block(),
            inter_model=block(),
            norm="ln",
            linear_layer_after_inter_intra=False,
            skip_around_intra=True,
        ),
        "decoder": Decoder(in_channels=256, out_channels=1, kernel_size=16, stride=8, bias=False),
    }
    for name, m in model.items():
        state = torch.load(folder / (name + ".ckpt"), map_location="cpu", weights_only=True)
        m.load_state_dict(state, strict=True)
        m.eval().to(device)
    return model


def separate_wave(x, model, device):
    import torch

    pad = round(0.16 * RATE)
    z = torch.from_numpy(np.pad(x, (pad, pad + 8))).unsqueeze(0).to(device)
    with torch.inference_mode():
        enc = model["encoder"](z)
        mask = model["masknet"](enc)
        separated = [model["decoder"](enc * mask[i])[0].cpu().numpy()[pad : pad + len(x)] for i in range(2)]
    if any(y.shape != x.shape or not np.isfinite(y).all() for y in separated):
        raise ValueError("Separator duration/shape mismatch")
    # Common headroom for saving. Never independently inflate the quiet channel
    # for the signal-strength/crosstalk checks.
    scale = min(1.0, 0.995 / max(0.001, *(float(np.abs(y).max()) for y in separated)))
    return [y * scale for y in separated], scale


def intervals(turns, duration):
    spans = []
    for i, (a, b, who) in enumerate(turns):
        for c, d, other in turns[i + 1 :]:
            if c >= b:
                break
            if who == other or min(b, d) - c < 180:
                continue
            start, end = max(0, c - 700), min(duration, min(b, d) + 700)
            if spans and spans[-1][1] >= start:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([start, end])
    for start, end in spans:
        for left in range(start, end, 4800):
            yield left, min(end, left + 4800)


def run(video, turns, target):
    from faster_whisper import WhisperModel

    root = default_cache_dir()
    x = audio(video)
    clips = list(intervals(sorted(json.loads(Path(turns).read_bytes())), len(x) // 16))
    print(f"Overlap: {len(clips)} short clips")
    rows = []
    if clips:
        sep = separator(root / "sepformer-whamr16k", "cuda")
        weights = next(
            (root / "huggingface/hub/models--Systran--faster-whisper-large-v3/snapshots").glob(
                "*/model.bin"
            )
        )
        engine = WhisperModel(
            str(weights.parent), device="cuda", compute_type="float16", local_files_only=True
        )
        for a, b in clips:
            stems, _ = separate_wave(x[a * 16 : b * 16], sep, "cuda")
            levels = [float(np.linalg.norm(s)) for s in stems]
            if min(levels) < 0.06 * max(levels) or abs(np.corrcoef(*stems)[0, 1]) > 0.8:
                continue
            text = []
            for stem in stems:
                z = stem / max(0.02, float(np.abs(stem).max()))
                segments, _ = engine.transcribe(
                    z,
                    language="ko",
                    temperature=0.0,
                    beam_size=2,
                    condition_on_previous_text=False,
                    vad_filter=False,
                )
                text.append(" ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8))
            if any(text):
                rows.append([a, b, text])
    with open(target, "x", encoding="utf8") as f:
        json.dump(rows, f, ensure_ascii=False)


if __name__ == "__main__":
    if not os.getenv("OCR4_SEP"):
        env = dict(os.environ, OCR4_SEP="1")
        prepend_library_path(env, cuda_library_dirs())
        os.execve(
            sys.executable, [sys.executable, "-u", "-m", "video_translate.ocr4.overlap", *sys.argv[1:]], env
        )
    run(*sys.argv[1:])
