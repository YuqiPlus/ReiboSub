# Hybrid 1.0 · 韩语混合节目实验

独立实验入口，不注册网页任务，不读取素材项目的字幕或参考轴，不翻译。使用 OCR 4.0 已配置的 CUDA、模型缓存和各推理环境。在仓库根目录执行：

```bash
python -m video_translate.hybrid1 --video path/to/input.mp4 --out outputs/hybrid-run-01
```

默认仅本地计算。需要模型裁决时加 `--review`：每 20 秒最多一批，将 OCR 候选、韩语听写、局部分轨文字、时间与说话人编号发给配置的 OCR 精修服务，不发送视频、原声或整帧。可能产生费用。模型只给出角色、候选文字和语音类别，不能自行决定起止时间。缺少裁决的行回退到本地证据。每次使用新的输出目录。

已有证据时，无需下载或重新识别：

```bash
python -m video_translate.hybrid1 --evidence outputs/hybrid-run-01/evidence --out outputs/hybrid-run-02
```

也可用 `--raw path/to/raw` 读取同前缀的 OCR 4.0 采样 (.jsonl，4 fps)、.wh.json、.q.json、.turns.json、.sep.json，代替 `--video`。请确保原始流来自同一个视频。不要传参考字幕。若使用旧版证据，可能没有整句语音分类。

## 查看 result/

- play.ko.srt：观看版，聚合 125 ms 内的近邻边界，最多同时展示三行，已说完的旧对白可为新发言让位。
- combined.ko.srt：完整的已选事件，按所有独立起止点展开。可能有短闪。
- dialogue.ko.srt / caption.ko.srt：最终对白 / 配字，后者使用方括号。
- voice.ko.srt：独立听写候选，包含可能未通过去噪的歌词、误识别等，不是最终版。
- tracks.json / sealed.json：证据与取舍、计数和文件校验值。额外补入的语音片段不等于人工确认的正确句数。

程序先按停顿、说话人和标点划分 Whisper 词段，用 Qwen 交叉核查。OCR 独立追踪每行，再结合文字与发言位置判定是否已经表达。分轨文字只为复核提供上下文。节目提要、同屏多人、歌词、弱音、姓名近音仍可能误判。
