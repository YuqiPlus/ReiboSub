import argparse
import json
from pathlib import Path

from .runner import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OCR 4.0 韩语内嵌字幕实验")
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path, help="不存在的新目录")
    parser.add_argument(
        "--review", action="store_true", help="向已配置的 OCR 模型发送文字、位置与时间证据复核"
    )
    args = parser.parse_args()
    print(json.dumps(run(args.video, args.output, review=args.review), ensure_ascii=False))
