"""以固定的 8 位 BGR 解码为基准，独立比对源、Blender 帧与无损母版。"""

import csv
import json
import subprocess
from contextlib import contextmanager
from fractions import Fraction
from hashlib import sha256

import cv2
import numpy as np

from pipeline import MP4_FILTER, get_rate, padded_size, probe, save


def source_filter(info):
    # 仅接受能直接保持尺寸、方向、位深和显示比例的输入。
    if info.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A"):
        raise ValueError("Lossless mode requires square pixels")
    if any(item.get("rotation", 0) for item in info.get("side_data_list", [])):
        raise ValueError("Normalize video rotation before lossless reconstruction")
    if info.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        raise ValueError("Lossless verification requires SDR")
    fmt = info["pix_fmt"]
    space = info.get("color_space", "unknown")
    if fmt in {"rgb24", "bgr24", "gbrp"}:
        return "format=bgr24"
    if fmt not in {
        "yuv420p",
        "yuv422p",
        "yuv444p",
        "yuvj420p",
        "yuvj422p",
        "yuvj444p",
        "nv12",
        "nv21",
        "gray",
    }:
        raise ValueError(f"Unsupported pixel format for 8-bit RGB verification: {fmt}")
    matrices = {
        "bt709": "bt709",
        "bt470bg": "bt601",
        "smpte170m": "bt601",
        "smpte240m": "smpte240m",
        "bt2020nc": "bt2020",
    }
    if space in ("unknown", "unspecified"):
        matrix = "bt709" if info["height"] >= 720 else "bt601"
    elif space in matrices:
        matrix = matrices[space]
    else:
        raise ValueError(f"Unsupported color matrix: {space}")
    return f"scale=in_color_matrix={matrix}:flags=bicubic+accurate_rnd+full_chroma_int,format=bgr24"


def timeline(path, info, fps):
    # 容器时间基常为毫秒，逐帧检查相对时间是否只含一个时钟单位以内的舍入。
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-threads",
        "8",
        "-select_streams",
        str(info["index"]),
        "-show_frames",
        "-show_entries",
        "frame=best_effort_timestamp,width,height,pix_fmt",
        "-of",
        "json",
        str(path),
    ]
    frames = json.loads(subprocess.check_output(cmd))["frames"]
    if not frames or "best_effort_timestamp" not in frames[0]:
        raise ValueError("Missing source timestamps")
    origin = frames[0]["best_effort_timestamp"]
    tick = Fraction(info["time_base"])
    for i, frame in enumerate(frames):
        if any(frame.get(k) != info[k] for k in ("width", "height", "pix_fmt")):
            raise ValueError(f"Format change at frame {i + 1}")
        stamp = frame.get("best_effort_timestamp")
        if (
            stamp is None
            or (i and stamp <= frames[i - 1]["best_effort_timestamp"])
            or abs((stamp - origin) * tick - i / fps) > tick
        ):
            raise ValueError(
                f"Variable or missing timestamps at frame {i + 1}. Use standard mode."
            )
    return len(frames)


@contextmanager
def decoder(path, index, vf):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-noautorotate",
        "-i",
        str(path),
        "-map",
        f"0:{index}",
        "-an",
        "-vf",
        vf,
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "bgr24",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process:
        try:
            yield process.stdout
            if process.stdout.read(1):
                raise ValueError(f"Extra decoded frames: {path.name}")
            if process.wait():
                raise ValueError(f"Decode failed: {path.name}")
        finally:
            if process.poll() is None:
                process.kill()


def next_frame(pipe, w, h, f):
    buf = pipe.read(w * h * 3)
    if len(buf) != w * h * 3:
        raise ValueError(f"Truncated stream at frame {f}")
    return np.frombuffer(buf, np.uint8).reshape(h, w, 3)


def extract(video, root, info, fps):
    vf = source_filter(info)
    count = timeline(video, info, fps)
    if count > 1048574:
        raise ValueError("Too many frames for Blender")
    (root / "source").mkdir()
    with decoder(video, info["index"], vf) as pipe:
        for f in range(1, count + 1):
            if f % 100 == 0:
                print(f"Extracting {f}/{count}", flush=True)
            frame = next_frame(pipe, info["width"], info["height"], f)
            save(root / "source" / f"{f:06d}.png", frame)
    return count


def encode(root, data):
    # 两次编码都只读取 Blender 渲染结果。预览的色度抽样和补边不参与无损验收。
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-n",
        "-framerate",
        data["fps"],
        "-start_number",
        "1",
        "-i",
        "render/%06d.png",
        "-an",
        "-frames:v",
        str(data["frames"]),
    ]
    subprocess.run(
        cmd
        + [
            "-c:v",
            "libx264rgb",
            "-crf",
            "0",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "rgb24",
            "-colorspace",
            "rgb",
            "-color_range",
            "pc",
            "-color_trc",
            "iec61966-2-1",
            "-color_primaries",
            "bt709",
            "lossless.mkv",
        ],
        cwd=root,
        check=True,
    )
    subprocess.run(
        cmd
        + [
            "-vf",
            MP4_FILTER,
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "iec61966-2-1",
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-movflags",
            "+faststart",
            "preview.mp4",
        ],
        cwd=root,
        check=True,
    )


def metrics(a, b):
    if np.array_equal(a, b):
        return 0, 0, 0
    diff = cv2.absdiff(a, b)
    changed = cv2.countNonZero(diff.max(axis=2))
    return int(changed), int(diff.max()), float(diff.mean())


def check_streams(root, data, fps):
    movie = root / "lossless.mkv"
    streams = probe(movie, "v")
    if len(streams) != 1 or probe(movie, "a"):
        raise ValueError("Expected one silent video stream")
    stream = streams[0]
    if (
        stream["codec_name"] != "h264"
        or stream["pix_fmt"] != "gbrp"
        or stream.get("color_range") != "pc"
    ):
        raise ValueError("Expected full-range H.264 RGB")
    if (
        any(stream[k] != data[k] for k in ("width", "height"))
        or Fraction(stream["avg_frame_rate"]) != fps
    ):
        raise ValueError("Master dimensions or rate mismatch")
    if timeline(movie, stream, fps) != data["frames"]:
        raise ValueError("Master frame count mismatch")
    preview = root / "preview.mp4"
    tracks = probe(preview, "v")
    if len(tracks) != 1 or probe(preview, "a"):
        raise ValueError("Expected one silent preview stream")
    p = tracks[0]
    if (
        p["codec_name"] != "h264"
        or int(p["nb_frames"]) != data["frames"]
        or Fraction(p["avg_frame_rate"]) != fps
        or (p["width"], p["height"]) != padded_size(data)
    ):
        raise ValueError("Preview format mismatch")
    return stream


def compare(video, root, report, reference):
    data = json.loads((root / "scene.json").read_text(encoding="utf-8"))
    if not video.is_file():
        raise FileNotFoundError(video)
    streams = probe(video)
    if not streams:
        raise ValueError("No source video stream")
    info = streams[0]
    fps = Fraction(data["fps"])
    w, h, n = data["width"], data["height"], data["frames"]
    vf = source_filter(info)
    report.update(
        width=w,
        height=h,
        frames=n,
        fps=str(fps),
        source_pixel_format=info["pix_fmt"],
        source_matrix=info.get("color_space", "unspecified"),
        decode_filter=vf,
        hash_format="SHA-256 of packed BGR24, top to bottom",
        ffmpeg=subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[
            0
        ],
    )
    # 单帧或时间基较粗时，仅靠时间戳无法辨别帧率变化。
    source_fps = get_rate(info, None)
    report["source_fps"] = str(source_fps)
    if source_fps != fps:
        raise ValueError(f"Source frame rate {source_fps} differs from project {fps}")
    if info["width"] != w or info["height"] != h or timeline(video, info, fps) != n:
        raise ValueError("Source dimensions or timeline mismatch")
    master = check_streams(root, data, fps)
    render = root / "render"
    if sum(1 for _ in render.glob("*.png")) != n:
        raise ValueError("Rendered PNG count mismatch")
    expected = None
    if reference:
        expected = [
            s.strip().lower()
            for s in reference.read_text(encoding="utf-8").splitlines()
        ]
        if len(expected) != n:
            raise ValueError("Reference hash count mismatch")
    report.update(
        checked_frames=0,
        failed_frames=0,
        first_failure=None,
        reference_hashes=expected is not None,
    )
    pairs = ("source_render", "source_master", "render_master")
    for pair in pairs:
        report[pair] = {"changed_pixels": 0, "max_error": 0, "failed_frames": 0}
    with (
        (root / "errors.csv").open("w", newline="", encoding="utf-8") as out,
        decoder(video, info["index"], vf) as source,
        decoder(root / "lossless.mkv", master["index"], "format=bgr24") as exported,
    ):
        rows = csv.writer(out)
        rows.writerow(
            [
                "frame",
                "source_sha256",
                "render_sha256",
                "master_sha256",
                "reference_match",
            ]
            + [
                f"{p}_{k}"
                for p in pairs
                for k in ("changed_pixels", "max_error", "mae")
            ]
        )
        for f in range(1, n + 1):
            a = next_frame(source, w, h, f)
            # 保留原始通道与位深，禁止解码器悄悄丢弃透明度或量化 16 位图。
            png = np.fromfile(render / f"{f:06d}.png", np.uint8)
            b = cv2.imdecode(png, cv2.IMREAD_UNCHANGED)
            if b is None or b.dtype != np.uint8 or b.shape != a.shape:
                raise ValueError(f"Expected an 8-bit RGB PNG at frame {f}")
            c = next_frame(exported, w, h, f)
            hashes = [sha256(x).hexdigest() for x in (a, b, c)]
            match = expected[f - 1] == hashes[0] if expected is not None else None
            row = [f, *hashes, match]
            failed = match is False
            for pair, (left, right) in zip(pairs, ((a, b), (a, c), (b, c))):
                pixels, maximum, mae = metrics(left, right)
                row.extend([pixels, maximum, mae])
                summary = report[pair]
                summary["changed_pixels"] += pixels
                summary["max_error"] = max(summary["max_error"], maximum)
                summary["failed_frames"] += int(pixels > 0)
                failed |= pixels > 0
            rows.writerow(row)
            report["checked_frames"] = f
            if failed:
                report["failed_frames"] += 1
                report["first_failure"] = report["first_failure"] or f
            if f % 100 == 0:
                print(
                    f"Verified {f}/{n} · {report['failed_frames']} failed", flush=True
                )
    if report["failed_frames"]:
        raise ValueError(
            f"{report['failed_frames']} non-identical frames. See errors.csv"
        )


def verify(video, root, reference=None):
    path = root / "verification.json"
    report = {
        "status": "FAIL",
        "scope": "8-bit RGB pixels, same frame order and CFR, no audio",
    }
    # 复核前先撤销旧的通过状态，异常退出也不能留下误导性结果。
    path.write_text(json.dumps({"status": "RUNNING"}), encoding="utf-8")
    try:
        (root / "errors.csv").write_text("", encoding="utf-8")
        if reference and not reference.is_file():
            raise FileNotFoundError(f"Missing reference hash list: {reference}")
        compare(video, root, report, reference)
        report["status"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"PASS: {report['checked_frames']} identical frames · {path}")
