# OCR 4.0 · 韩语原文实验

在 OCR Lab 选 **OCR 4.0**，选择含声音的本地视频。新任务会重新提取整片，不加载邻近的字幕、旧任务、参考文本或先前的识别数据。适合画面对白与口语大体对应的韩语节目。不做翻译、不跳转术语表，也不改变自主 Agent 的路线。后续如要翻译，应单独经过术语审核。

这是从 V133 保守融合思路重新实现的独立实验，并非加载整条历史实验链。复现了画面原文保护、语音词级核查、短应答双引擎门槛、说话人活动和分轨辅助、独立配字及事件合成。不能视为与历史实验输出等价：没有继承旧稿、全部移窗与多尺度分离读数、旧视觉大模型看帧结果或历轮修订。画面每秒采样 4 帧，位置与文字轨迹估算时间；台标在识别后按位置和反复出现的字形过滤，不是逐帧遮罩。

## 运行

在项目根目录，用网页项目 Python 环境执行：

```bash
python -m video_translate.ocr4 input.mp4 outputs/ocr4/new-run --review
```

- 必须指定尚不存在的输出目录。失败任务保留现场，重试请更换目录。
- CLI 默认本地模式。加 `--review` 或打开网页的模型复核开关，会调用设置中的 OCR 精修模型，发送文字、时间、位置和匿名说话人标签，不发送音视频；约每 20 秒一批，再对疑似漏句的批次复核一次，可能产生服务费。请求失败或无效条目走本地规则，检查复核行数和 review、gaps 中的记录。
- `result/` 存放识别结果，开启复核时另有 `result/checked/` 漏句复核版。网页显示最终版本的下载链接；每次使用新任务目录，不写入视频旁边。
- `dialogue.ko.srt` 对白，`caption.ko.srt` 中括号配字，`combined.ko.srt` 全量合并，`play.ko.srt` 每个时间段最多三个文本行（优先对白，不等于播放器自动折行后的行数）。`tracks.json` 为合并前独立轨迹，`sealed.json` 保存文件摘要。不同轨迹各自进出时，合并稿可能连续多条显示同一行；不要用合并稿条数当作独立句数。

## 本机依赖

需要 NVIDIA CUDA、FFmpeg、PyAV、OpenCV、支持韩语的 PaddleOCR、faster-whisper、pyannote.audio。使用项目模型目录（默认 `models/`，可以用 `VIDEO_TRANSLATE_CACHE_DIR` 设置绝对路径）下的 Paddle 权重、`huggingface/hub/models--Systran--faster-whisper-large-v3`、`pyannote-speaker-diarization-community-1`，以及：

- Qwen 环境通过 `REIBOSUB_QWEN_PYTHON` 指定，默认与主环境同级的 `reibosub-asr3/bin/python`。需要 qwen-asr 和本地 `asr3/Qwen3-ASR-1.7B`、`asr3/Qwen3-ForcedAligner-0.6B`。
- 分轨解释器通过 `REIBOSUB_SEP_PYTHON` 指定，默认模型目录下的 `ocr4-speechbrain/bin/python`。在有 Whisper 依赖的主环境可用 `python -m venv --system-site-packages models/ocr4-speechbrain` 后用新环境安装 `speechbrain==1.1.2`。需要 `sepformer-whamr16k/` 内三个 SpeechBrain 官方权重，版本与 SHA256 见 `video_translate/ocr4/overlap.py`。该步骤仅在重叠片段分轨。
- 这是网页项目的可选实验，不随字幕工具包安装。运行时不需要旧实验目录。
