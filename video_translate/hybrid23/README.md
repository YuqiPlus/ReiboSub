# Hybrid 2.3 · 韩语字幕后处理定型版

2.2 负责稳定文字、组轴、按阅读顺序排版；2.3 在此基础上按独立文字轨迹过滤常驻菜单、预告、滚动信息带和实物背景字。不删除原视频像素，不剪掉广告段落。

## 网页自主 Agent

新建韩语链接任务时无需手选。整片处理限 1 小时内。通过验收的目标字幕和韩英人工参考轴仍优先，平台自动字幕不算人工参考轴。若有内嵌对白但没有可用的人工参考轴，Agent 会抽样对照画面和语音，必要时增抽最多 8 帧。至少 2 处有可用语音时，匹配至少 2 处且占比不低于三分之二走 OCR 4.0，否则走 Hybrid 2.3。仅有独立配字时仍用本地 ASR 加配字核查。证据不足或提取失败时使用原有 OCR 3.0 核查流程。

Hybrid 2.3 复用 OCR 4.0 的本地识别环境（GPU PaddleOCR、Whisper、Qwen、说话人检测和分轨），通过 Hybrid 1 生成分轨草稿，使用 OCR 精修模型做文本复核，再按下方规则做视觉复核。视觉去噪最多 30 次请求，不含前期抽样和文本复核。抽样的实物区域只作为候选证据，不整块遮挡。最终将新任务目录下的 `hybrid23/result/play.ko.srt` 交给原文检查和人工术语审核；确认后再翻译，保留配字方括号与对白分行。下面的独立命令仍然只处理已有草稿。

## 本地使用

从仓库根目录运行，Python 3.10+。先准备 UTF-8 SRT 播放稿，时间不重叠，每条独立文字占一行。独立配字用半角方括号，例如 `[微笑]`，对白不要加方括号。按整行区分角色，不要把对白和配字放在同一行。

```bash
python -m video_translate.hybrid23 --srt draft.ko.srt --out outputs/run-01
```

仅有 SRT 时只做本地组轴与排版。可以加下面的 OCR 证据参数辅助稳定同一位置的识别结果；不加 `--review` 不会发送图片或进行视觉去噪。输出目录必须是新目录。上游若产生重叠、空字幕或输出仍有不足 100 ms 的播放段，先检查输入，不强行拉长相邻字幕。

## 可选视觉去噪

按照仓库的网页项目说明安装依赖，另需 PyAV、OpenCV、NumPy 和视觉服务。下面是从仓库根目录安装相关 Python 依赖的示例：

```bash
python -m pip install -e './packages/subtitles'
python -m pip install -e '.[translate,video]' av
```

使用应用的 `video_analysis` 任务配置，需有模型、服务地址和密钥，服务支持 OpenAI 兼容的 Chat Completions 图片输入及 JSON 输出。只使用你有权处理、并允许发给该服务的画面。下列命令会发送抽样原帧及局部放大图、跨镜头拼图，可能计费；不发整片、整份字幕或音频。默认最多 30 次请求，预算耗尽或证据不足时保留未确认的轨迹。查看终端及 trace 中的 usage 和 reviews，不要将请求失败等同于没有噪声。

```bash
python -m video_translate.hybrid23 --srt draft.ko.srt --out outputs/run-02 \
  --raw raw.jsonl --tracks tracks.json --audit audit.json \
  --video source.mp4 --review --max-calls 30
```

所有输入必须来自同一原片、同一时间原点；时间使用毫秒，画面坐标统一到 960 × 540。以下为字段说明，非随包数据：

- `--raw`：UTF-8 JSONL，逐行形如 `[毫秒, [[[左,上,右,下], "文字", 0.96], ...]]`，按时间递增。定型规则按约 4 fps 的整片 OCR 观测设计。
- `--tracks`：JSON 对象，track、caps、ignored 各为轨迹数组，记录 l、h（起止）、t（文字）、x、y（框中心）。没有坐标的语音记录不用于定位。
- `--audit`：上游区域证据 JSON，键为候选 ID，值含 l、h、text、x、y、box（左上右下）、surfaces（数组，元素为 [区域编号, 中文场景描述, 支持数量]）。背景海报等需有场景证据才能提名。不是此模块输出的 trace。
- 视觉模式需 raw、原片和至少一份 tracks 或 audit。仅有轨迹时不具备完整实物场景识别能力。缺失、不同步或稀疏的证据会降低效果。不要把人工参考字幕当作预测证据。

## 输出和验证

- `play.ko.srt`：普通播放器用，按出字次序排列，同时出现按空间顺序处理。
- `stable.ko.ass`：推荐使用 libass 和 Noto Sans CJK KR，在同屏文字进出时保持旧行位置。与 SRT 二选一加载。
- `trace.json`：保留的独立轨迹、组合、修订和可选的过滤记录。含原文，仅本地保存。`sealed.json` 记录版本和文件 SHA-256。

运行 `python -m pytest -q tests/test_hybrid23_*.py`。用已有四片证据和相同视觉答复回放验证了定型输出；没有将视频、模型答复和字幕样本提交入库。外部模型重新调用可能产生不同判断。
