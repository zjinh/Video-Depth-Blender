"""端到端测试：合成源、Blender 重建、无损母版与故意引入的单像素误差。"""

import csv
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lossless import source_filter
from pipeline import probe, read, save


def invoke(*args, success=True):
    result = subprocess.run(
        [sys.executable, str(ROOT / "reconstruct.py"), "--offline", *map(str, args)],
        check=False,
    )
    assert (result.returncode == 0) == success, args


def main():
    assert "bt709" in source_filter({"pix_fmt": "yuv420p", "height": 1080})
    assert "bt601" in source_filter({"pix_fmt": "yuv420p", "height": 480})
    for info in [
        {"pix_fmt": "yuv420p10le"},
        {"sample_aspect_ratio": "4:3"},
        {"side_data_list": [{"rotation": 90}]},
    ]:
        try:
            source_filter(info)
        except ValueError:
            continue
        raise AssertionError(info)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        src = folder / "测试 clip.mp4"
        out = folder / "result"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=24000/1001",
                "-frames:v",
                "6",
                "-colorspace",
                "bt709",
                "-c:v",
                "libx264",
                str(src),
            ],
            check=True,
        )
        args = [
            "--input",
            src,
            "--lossless",
            "--output",
            out,
            "--resolution",
            "196",
            "--grid",
            "128",
            "--cuts",
            "1,3,4",
        ]
        for flag in ("--limit", "--fps"):
            invoke(*args, flag, "1", success=False)
        invoke(*args)
        report = out / "verification.json"
        assert json.loads(report.read_text())["status"] == "PASS"
        with (out / "errors.csv").open() as fp:
            rows = list(csv.DictReader(fp))
        assert len(rows) == 6 and all(
            r["source_sha256"] == r["render_sha256"] == r["master_sha256"] for r in rows
        )
        hashes = folder / "ref.sha256"
        hashes.write_text("".join(r["source_sha256"] + "\n" for r in rows))
        verify = ["--input", src, "--verify", out, "--reference-hashes", hashes]
        invoke(*verify[:-1], folder / "absent.sha256", success=False)
        assert json.loads(report.read_text())["status"] == "FAIL"
        assert (out / "errors.csv").read_bytes() == b""
        invoke(*verify)
        invoke("--input", folder / "missing.mp4", "--verify", out, success=False)
        assert json.loads(report.read_text())["status"] == "FAIL"
        path = out / "render/000002.png"
        original = path.read_bytes()
        image = read(path)
        image[4, 3, 0] ^= 1
        save(path, image)
        invoke(*verify, success=False)
        failure = json.loads(report.read_text())
        assert (
            failure["status"] == "FAIL"
            and failure["first_failure"] == 2
            and failure["failed_frames"] == 1
        )
        assert (
            failure["source_render"]["changed_pixels"] == 1
            and failure["source_render"]["max_error"] == 1
        )
        assert (
            failure["source_master"]["changed_pixels"] == 0
            and failure["render_master"]["changed_pixels"] == 1
        )
        path.unlink()
        invoke(*verify, success=False)
        assert json.loads(report.read_text())["status"] == "FAIL"
        path.write_bytes(original)
        invoke(*verify)
        assert json.loads(report.read_text())["status"] == "PASS"
        hashes.write_text("0" * 64 + "\n" + hashes.read_text().split("\n", 1)[1])
        invoke(*verify, success=False)
        assert json.loads(report.read_text())["first_failure"] == 1
        odd = folder / "odd.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=s=161x251:r=25",
                "-frames:v",
                "3",
                "-c:v",
                "libx264rgb",
                "-crf",
                "0",
                str(odd),
            ],
            check=True,
        )
        invoke(
            "--input",
            odd,
            "--output",
            folder / "odd",
            "--lossless",
            "--resolution",
            "196",
            "--layers",
            "single",
        )
        metadata = json.loads((folder / "odd/verification.json").read_text())
        assert metadata["status"] == "PASS" and (
            metadata["width"],
            metadata["height"],
        ) == (161, 251)
        invoke("--render-project", folder / "odd/scene.blend")
        edited = probe(folder / "odd/edited.mp4")[0]
        assert (edited["width"], edited["height"]) == (162, 252)
        # 两个单帧文件的首帧时间戳与像素完全相同，标称帧率不同。
        for fps in (24, 30):
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"testsrc=s=320x180:r={fps}",
                    "-frames:v",
                    "1",
                    "-c:v",
                    "libx264rgb",
                    "-crf",
                    "0",
                    str(folder / f"{fps}.mkv"),
                ],
                check=True,
            )
        one = folder / "one"
        invoke(
            "--input",
            folder / "24.mkv",
            "--output",
            one,
            "--lossless",
            "--resolution",
            "196",
            "--grid",
            "64",
        )
        invoke("--input", folder / "30.mkv", "--verify", one, success=False)
        failure = json.loads((one / "verification.json").read_text())
        assert failure["status"] == "FAIL" and failure["source_fps"] == "30"
        print("Lossless tests passed")


if __name__ == "__main__":
    main()
