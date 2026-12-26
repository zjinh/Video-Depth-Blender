"""用 FFmpeg 测试源验证完整流程，无需用户素材。"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import probe, read
from reconstruct import blender


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--models", type=Path, default=Path.home() / ".cache" / "video-depth-blender"
    )
    args = parser.parse_args()
    cli = [
        sys.executable,
        ROOT / "reconstruct.py",
        "--offline",
        "--models",
        args.models,
        "--grid",
        "64",
        "--resolution",
        "196",
    ]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        video = root / "测试 clip.mp4"
        run(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=24000/1001",
            "-frames:v",
            "6",
            "-c:v",
            "libx264",
            video,
        )
        run(*cli, "--input", video, "--output", root / "first", "--cuts", "1,4")
        out = root / "迁移后"
        (root / "first").rename(out)
        video.unlink()
        run(
            blender(),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            out / "scene.blend",
            "--python-exit-code",
            "1",
            "-P",
            ROOT / "tests/check_blend.py",
        )
        run(*cli, "--render-project", out / "clay.blend")
        stream = probe(out / "output.mp4")[0]
        assert (
            stream["avg_frame_rate"] == "24000/1001" and int(stream["nb_frames"]) == 6
        )
        for movie in ("output", "edited"):
            run(
                "ffmpeg",
                "-v",
                "error",
                "-i",
                out / (movie + ".mp4"),
                "-frames:v",
                "1",
                root / (movie + ".png"),
            )
        a, b = [read(root / (name + ".png")) for name in ("output", "edited")]
        assert cv2.absdiff(a, b).mean() > 10
        run(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=180x320:r=12:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "color=white:s=180x320:r=12:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "anullsrc",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            video,
        )
        out = root / "portrait"
        run(
            *cli,
            "--input",
            video,
            "--output",
            out,
            "--layers",
            "semantic",
            "--classes",
            "12,20+80,2",
        )
        meta = json.loads((out / "scene.json").read_text())
        assert [s["start"] for s in meta["shots"]] == [1, 7]
        assert (meta["width"], meta["height"], meta["frames"]) == (180, 320, 12)
        assert not probe(out / "output.mp4", "a")
        frames = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(out / "output.mp4"),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ]
        )
        means = np.frombuffer(frames, np.uint8).reshape(12, -1).mean(axis=1)
        assert max(means[:6]) < 5 and min(means[6:]) > 250, means
        run(
            *cli,
            "--input",
            video,
            "--output",
            root / "one",
            "--layers",
            "single",
            "--limit",
            "1",
            "--blend-only",
        )
        assert (root / "one/scene.blend").is_file() and not (
            root / "one/output.mp4"
        ).exists()
        print("Smoke tests passed")


if __name__ == "__main__":
    main()
