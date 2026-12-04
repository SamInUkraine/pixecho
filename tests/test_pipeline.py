"""End-to-end tests through real ffmpeg. Skipped when ffmpeg is not installed."""

import json
import shutil
import subprocess

import numpy as np
import pytest

from pixecho import cli
from pixecho.core import video_io
from pixecho.core.effects import EchoEffect
from pixecho.core.errors import FFmpegNotFoundError, PixechoError
from pixecho.core.pipeline import process_video
from pixecho.core.video_io import FrameReader, probe
from pixecho.testvideo import make_test_video

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("video") / "input.mp4"
    return make_test_video(path, duration=1.0, width=160, height=90, fps=30, square=20)


def audio_packets(path):
    """Sizes and timestamps of every audio packet: identical iff the stream was copied."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "packet=pts,size", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)["packets"]


def read_frames(path):
    with FrameReader(path) as reader:
        return np.stack(list(reader))


@needs_ffmpeg
def test_probe(clip):
    info = probe(clip)
    assert (info.width, info.height) == (160, 90)
    assert info.fps == 30
    assert info.frame_count == 30
    assert info.has_audio


@needs_ffmpeg
def test_process_keeps_size_length_and_audio(clip, tmp_path):
    output = tmp_path / "out.mp4"
    seen = []
    result = process_video(
        clip, output, EchoEffect("0.1s", 0.6), progress=lambda done, total: seen.append(done)
    )
    assert result.frames == 30
    assert seen == list(range(1, 31))

    info = probe(output)
    assert (info.width, info.height, info.fps, info.frame_count) == (160, 90, 30, 30)
    assert info.has_audio
    assert audio_packets(output) == audio_packets(clip)


@needs_ffmpeg
def test_echo_is_visible_in_the_output(clip, tmp_path):
    output = tmp_path / "out.mp4"
    process_video(clip, output, EchoEffect("5f", 0.7, range_mode="clip"))
    before, after = read_frames(clip), read_frames(output)
    assert before.shape == after.shape
    # Trails light up pixels that were black in the source.
    lit_before = (before[-1] > 40).mean()
    lit_after = (after[-1] > 40).mean()
    assert lit_after > 2 * lit_before


@needs_ffmpeg
def test_existing_output_needs_overwrite(clip, tmp_path):
    output = tmp_path / "out.mp4"
    output.write_bytes(b"keep me")
    with pytest.raises(PixechoError, match="already exists"):
        process_video(clip, output, EchoEffect(2, 0.5))
    assert output.read_bytes() == b"keep me"
    process_video(clip, output, EchoEffect(2, 0.5), overwrite=True)
    assert probe(output).frame_count == 30


@needs_ffmpeg
def test_memory_limit_refuses_to_start(clip, tmp_path):
    output = tmp_path / "out.mp4"
    with pytest.raises(PixechoError, match="history"):
        process_video(clip, output, EchoEffect("2s", 0.5, mode="feedback"), memory_limit_mb=1)
    assert not output.exists()


@needs_ffmpeg
def test_cli_end_to_end(clip, tmp_path):
    output = tmp_path / "cli.mp4"
    code = cli.main([
        str(clip), str(output), "--delay", "0.1s", "--decay", "0.6", "--mode", "feedback",
        "--delay-r", "2f", "--delay-b", "6f", "--range", "clip", "--crf", "30", "--quiet",
    ])
    assert code == 0
    assert probe(output).has_audio


@needs_ffmpeg
def test_cli_reports_missing_input(tmp_path, capsys):
    code = cli.main([str(tmp_path / "nope.mp4"), str(tmp_path / "out.mp4"), "--quiet"])
    assert code == 1
    assert "not found" in capsys.readouterr().err


def test_missing_ffmpeg_gives_a_clear_message(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(video_io.shutil, "which", lambda name: None)
    with pytest.raises(FFmpegNotFoundError, match="sudo apt install ffmpeg"):
        video_io.find_tool("ffmpeg")
    code = cli.main([str(tmp_path / "in.mp4"), str(tmp_path / "out.mp4")])
    assert code == 1
    assert "sudo apt install ffmpeg" in capsys.readouterr().err


def test_cli_rejects_bad_delay(capsys):
    with pytest.raises(SystemExit):
        cli.main(["in.mp4", "out.mp4", "--delay", "12"])
    assert "0.5s" in capsys.readouterr().err


@needs_ffmpeg
def test_cli_reverb_end_to_end(clip, tmp_path):
    output = tmp_path / "reverb.mp4"
    code = cli.main([
        "reverb", str(clip), str(output), "--decay-time", "0.5s", "--size", "5f",
        "--spread", "1", "--range", "clip", "--crf", "30", "--quiet",
    ])
    assert code == 0
    info = probe(output)
    assert (info.frame_count, info.has_audio) == (30, True)
    assert audio_packets(output) == audio_packets(clip)
    # The tail lights up pixels the square has already left.
    before, after = read_frames(clip), read_frames(output)
    assert (after[-1] > 20).mean() > 1.5 * (before[-1] > 20).mean()


@needs_ffmpeg
def test_cli_effect_name_is_optional_for_echo(clip, tmp_path):
    assert cli.main(["echo", str(clip), str(tmp_path / "a.mp4"), "--delay", "3f", "-q"]) == 0
    assert cli.main([str(clip), str(tmp_path / "b.mp4"), "--delay", "3f", "-q"]) == 0
    assert (tmp_path / "a.mp4").read_bytes() == (tmp_path / "b.mp4").read_bytes()


def test_cli_rejects_options_of_another_effect(capsys):
    with pytest.raises(SystemExit):
        cli.main(["reverb", "in.mp4", "out.mp4", "--repeats", "3"])
    with pytest.raises(SystemExit):
        cli.main(["in.mp4", "out.mp4", "--decay-time", "2s"])
