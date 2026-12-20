import json
import subprocess
import sys
from pathlib import Path

import pytest

from video_translate.hybrid23.__main__ import main


def test_offline_cli(tmp_path):
    src = tmp_path / "draft.srt"
    src.write_text("1\n00:00:01,000 --> 00:00:02,000\n안녕\n", encoding="utf-8")
    dest = tmp_path / "run"
    argv = ["--srt", str(src), "--out", str(dest)]
    subprocess.run(
        [sys.executable, "-m", "video_translate.hybrid23", *argv],
        check=True,
        cwd=Path(__file__).resolve().parents[1],
    )
    assert (dest / "play.ko.srt").read_text(encoding="utf-8").strip() == src.read_text(
        encoding="utf-8"
    ).strip()
    assert json.loads((dest / "sealed.json").read_bytes())["version"] == "2.3"
    with pytest.raises(SystemExit):
        main(argv)


def test_no_implicit_upload(tmp_path):
    with pytest.raises(SystemExit):
        main(["--review", "--srt", "draft.srt", "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()
