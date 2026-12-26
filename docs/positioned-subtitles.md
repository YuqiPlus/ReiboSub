# 原位翻译字幕（实验）

## 网页 Agent · 原位翻译 2.6（独立识别）

在首页选择 **自主 Agent → 原位翻译 2.6 · 独立识别**，使用韩语原片，目标选简体中文。输入视频链接；相同链接、相同分 P 在素材库已有原片时直接复用，否则下载。默认「智能提取」不受影响。

需要本机 OCR 4.0、分轨、ASR 3.10 及其配套模型。任务从原视频独立识别，不导入作者外挂字幕或旧译稿。识别后会停在术语审核，确认人名和固定译法并保存后才翻译。如需改正识别错误，请使用原文纠错，不要把错字当成译名保存。

原位 Agent 会将抽样帧、局部截图、识别文字、相关术语及匹配的历史纠错示例发给配置的模型，可能产生 API 费用。历史示例只提示疑点。系统先独立读取不同帧，再结合全景、前后对白和原始 OCR 核对；证据不足时保留原稿。字形复核记录保存在本轮工作目录的 `review/glyphs/report.json` 中，自动结果不会写入人工纠错库。

每次提交使用新的工作目录。翻译后的画面文字按原位置显示，画面未表达的对白优先在底部居中，有冲突时向上避让。遇到待确认的对白可查看原片和上下文，选择保留、修改、画面已覆盖或跳过。处理失败可在任务面板重试，复用本轮已完成阶段。

完成后下载 ASS 或直接在视频旁选择带本轮编号的独立白字 ASS。请勿同时加载其他字幕。动态贴字使用 80% 等比白字黑边，透明背景；不会替换固定轨道或作者轴版本。需要硬压视频时，请按下文的“原位 2.6”说明使用视频处理功能。

## 原位翻译 1.0：从原始证据重建

独立命令，不改变网页默认交付。需要项目视频环境和支持图片的 `video_analysis` 服务。显式启用 `--review` 会把选取的画面、局部截图、识别文本、标题和已审术语发给配置的模型，产生费用。请使用同一视频的识别文件。**无需旧中文字幕或韩文成稿**。

```bash
python -m video_translate.subtitle.inplace --review \
  --video original.mp4 --raw hybrid23/raw.jsonl \
  --tracks hybrid23/draft/result/tracks.json --qwen hybrid23/raw.q.json \
  --glossary approved.yaml --destination new-run
```

- raw 为 960×540 坐标的逐帧检测；tracks 提供语音候选和识别证据，不拿它的画面保留列表决定翻译范围。术语只读取已审核、非空的译名；可用 `--term-overrides corrections.json` 追加人工确认的原文到译名映射。目标目录须为新目录。
- 从原始检测重建文字轨，独立抽帧抄录，按时间和位置合并证据。左右字牌先合词再拆译，短暂变化、滚动字幕、位置冲突分别处理；画面已包含的台词尽量不在底部重复。原位模式不显示分类方括号。
- `inventory.json` 记录视觉观察和 OCR 轨迹；`decisions.json`、`audited.json`、`proof.json` 记录裁决与回查；`polish.json` 是组版校对结果。`positions.json` 与 `positioned.zh.ass` 为最终位置记录和播放器外挂文件。请按需将 ASS 另存到视频旁，不替换固定排版版。
- 独立命令输出自动稿，不包含单次成品的人工措辞校订。固定柔边色块只模拟背景，不是实时像素模糊；快速移动、极短花字、滚动背景和弱语音仍需抽查。画面块数不是识别准确率。

## 旧版：从已配对的双语稿回填位置

这是独立导出器，不切换 Agent 默认路线，不改变已有交付，不压视频。需要播放器启用 ASS 样式；播放器强制改字号、位置或关闭高级特效时，遮罩可能错位。只加载这个 ASS，不要同时开启旧字幕。

## 输入

- 同一任务、同一版本的原文及译稿 SRT，使用**排版前**保留行序的文本。翻译和术语审核照旧。请勿输入已重排的分栏稿、带占位行的观影稿、或者只有时间相似的其他版本。
- OCR 的 raw.jsonl：一行一帧，格式为 `[毫秒, [[[左,上,右,下], "识别文字", 置信度], ...]]`，坐标基准 960×540，时间升序。不能用作者字幕中的时间代替位置证据。
- 混合路线提供对应 trace.json，使用最终保留的 spans 和 rows。Hybrid 双轨先完成对白覆盖判定、消重和语音补漏；导出器不会因为画面配字像某一句话而自行删语音。老版按时间交集和原文字形找回锚点。只有全画面字幕的项目可省略 trace，用已筛选的原文逐行匹配原始框；不能据此推断哪个人说了什么。

## 原位翻译 2.0（独立实验入口，韩语 → 简体中文）

已有主线 Hybrid 识别目录、原视频和已审核的术语表时，使用：

```bash
python -m video_translate.subtitle.inplace.v2 \
  original.mp4 job/hybrid23 approved.yaml outputs/inplace-new --review
```

- 输入目录需要同一原片的 `raw.jsonl`、`raw.wh.json`、`raw.q.json` 和
  `draft/result/tracks.json`。优先使用目录中的 `asr310/source.asr310.srt`，
  也可用 `--asr310` 指定整片韩语识别结果。两者都没有时会调用本地主线 ASR 3.10，
  需要其模型和环境。不要用片段缓存代替整片。
- `--review` 表示同意调用配置的文本及视觉服务（会发送抽帧、标题、识别文本和术语，可能产生费用）。
  有同一视频的原始画面识别记录可加 `--inventory inventory.json` 复用；
  不传旧译文、旧排版或人工改稿。可用 `--updated-glossary` 覆盖已审核的同名术语。
- 场景概要和时间上下文用于画面翻译与原声校对，历史相似台词只作纠错参考。
  画面原位保留；语音已在同屏完整显示则不重复，只有半句或内容不同则保留底部语音。
  复核会调用视觉模型，结果非人工核准。ASS 只能模拟柔边遮盖，不能对原片动态模糊。
- 首次使用新的输出目录。可拆为 `--stage screen` 和 `--stage speech`，后者复用前者的工作目录；
  加 `--edition 新目录` 可以从同一批识别证据再导出一版，不覆盖已生成的文件。
  `positions.json` 记录实际显示位置，`coverage.json` 记录每句的两轮意见、追加仲裁和最终去向。
  成品是 `positioned.zh.ass`，不会自动替换素材库或固定排版字幕。

### 原位 2.2：只重新排版

已有原位 2.x 的 `positions.json`、`coverage.json` 以及同目录或上一级的 `context.json` 时，可直接使用原片和现有译稿：

```bash
python -m video_translate.subtitle.inplace.reflow original.mp4 outputs/inplace-new outputs/inplace-reflow
```

目标目录必须不存在。此命令不调用翻译、OCR 或语音识别。对于同一区域短暂重叠的两条字幕，只在原帧笔画能够确认交接时调整边界，并在 `positions.json` 的 `edge_check` 记录依据。确认同时出现或证据不足的保留各自时间。

### 原位排版：透明背景和动态字号

动态模式（`fit`、`accent`）先完成原位避让，再将贴字字号和描边缩到适配值的 80%，保持中心与字形比例。底部语音字幕不缩放。

`inplace.v2` 和 `inplace.reflow` 都支持 `--typography`。默认的 `classic` 保留原透明白字黑边版；`fit` 以原字幕框的高度为目标，等比例调整字号和描边并居中。宽度只用于限制过长的译文，短句两边留空，不拉伸字形。`accent` 在此基础上从原视频多帧估算强调色，颜色不稳定时使用白字。取色按画面横向区域分配，不代表逐词语义对齐。

```bash
python -m video_translate.subtitle.inplace.reflow original.mp4 outputs/inplace-new outputs/inplace-fit --typography fit
python -m video_translate.subtitle.inplace.reflow original.mp4 outputs/inplace-new outputs/inplace-accent --typography accent
```

每个原位事件只定一次样式，主动避开同屏文字和底部补充对白。两个动态模式都不绘制背景、不擦除原视频中的文字，倾斜花字和长原文可能仍有露出。请在播放器中使用 ASS 内置样式，只加载一个版本。

### 原位 2.6：直接导出带字幕的 MP4

在「视频处理」选择原片，关闭画面变换和贴图，勾选「把原位字幕压进视频」，默认白字黑边，可改为彩色。读取原片旁的 `片名.zh.原位翻译2.6.等比白字80.ass` 或 `片名.zh.原位翻译2.6.等比取色80.ass`，不会自动使用其他版本。网页生成独立的 `.inplace-white.mp4` 或 `.inplace-color.mp4`，重名加序号。没有对应 ASS 时，可把上节生成的 `positioned.zh.ass` 按样式改名后放在原片旁。

也可使用命令行，要求 FFmpeg 支持 libass、H.264 编码和 `-enc_time_base demux`，安装 Noto Sans CJK SC 字体。默认软件编码，有 NVIDIA 编码器可加 `--nvenc`：

```bash
python -m video_translate.subtitle.inplace.burn original.mp4 white.mp4
python -m video_translate.subtitle.inplace.burn original.mp4 color.mp4 --accent
# 没有同名 ASS 时，可指定原位 2.x 目录重新排版，不重跑识别和翻译
python -m video_translate.subtitle.inplace.burn original.mp4 new.mp4 --edition outputs/inplace-new
```

压制沿用原片帧时间戳，音频直接复制（音轨须兼容 MP4）。使用透明背景，不擦除原文。播放成片时请关闭外挂字幕，避免重复显示。

## 旧版：按现有译稿导出

在项目环境下运行，目标目录必须不存在：

```bash
python -m video_translate.subtitle.positioned \
  --source source.ko.srt --translation zh.srt \
  --raw raw.jsonl --trace trace.json --video original.mp4 \
  --review-splits --destination preview
```

- `positioned.zh.ass`：1920×1080 逻辑画布。原位版不显示分类方括号，纯语音在底部找空位。可选 `--video` 在本地取每条中间帧的局部色带，做柔边覆盖，不是动态虚化视频像素。不提供视频则使用中性色柔边。
- 可选 `--review-splits` 将疑似成对字牌的文字和上下文发给已配置的文本模型，先合词再拆译。不会发送原视频。默认不调用。
- `positions.json`：原文、译文、时间（毫秒）、来源 ID、OCR 框 box、ASS 实际占位 rect。located 为已定位、audio 为语音；moving 用中位框、nearby 在附近错开，weak、anchor、oversize 不盖底图。recovered 为补回的配对字牌，collision、unmapped 退到安全位置。mask 记录是否覆盖原字。
- `positioned.zh.bcc`：实验性六区映射（上 7/8/9，下 1/2/3），不保留像素级遮罩；同区同屏按阅读顺序合并。分区是转换器的假设，不保证 B 站各端遵照显示，也未验证多区同时显示的上传兼容性。需要稳定的单区兼容版时，请从普通中文 SRT 转换。

可通过字幕工具箱「格式转换」或下述命令单独将此 ASS 转为 BCC。仅识别本导出器的标记、样式和画布约定；不是通用 ASS 特效解析器。

```bash
python -m video_translate.tools.convert_subtitle preview/positioned.zh.ass --format bcc --out preview/zones.bcc
```
