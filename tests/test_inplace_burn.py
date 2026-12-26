import subprocess

import pytest

from video_translate.subtitle.inplace.burn import burn, sidecar


@pytest.mark.parametrize("accent", [False, True])
def test_burn_uses_selected_sidecar_and_never_clobbers(tmp_path, monkeypatch, accent):
    video = tmp_path / "a'b [1], 视频.mp4"
    video.touch()
    style = "等比取色80" if accent else "等比白字80"
    ass = video.with_suffix(f".zh.原位翻译2.6.{style}.ass")
    ass.write_text("; ReiboSub-Positioned: 1\nDialogue: " + style, encoding="utf8")
    assert sidecar(video, accent) == ass
    with pytest.raises(FileNotFoundError):
        sidecar(video, not accent)
    output = tmp_path / "out.mp4"

    def render(args, cwd, check):
        assert check and args[args.index("-vf") + 1] == "ass=titles.ass"
        assert (cwd / "titles.ass").read_bytes() == ass.read_bytes()
        assert not output.exists()
        (cwd / args[-1]).write_bytes(b"done")

    monkeypatch.setattr(subprocess, "run", render)
    burn(video, output, accent=accent)
    with pytest.raises(FileExistsError):
        burn(video, output, accent=accent)
    assert output.read_bytes() == b"done"
    assert not list(tmp_path.glob(".burn-*"))


def test_failed_render_leaves_no_video(tmp_path, monkeypatch):
    video = tmp_path / "demo.mp4"
    video.touch()
    video.with_suffix(".zh.原位翻译2.6.等比白字80.ass").write_text(
        "; ReiboSub-Positioned: 1\nDialogue: Test"
    )
    output = tmp_path / "out.mp4"

    def fail(args, cwd, check):
        (cwd / args[-1]).touch()
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        burn(video, output)
    assert not output.exists()
    assert not list(tmp_path.glob(".burn-*"))
