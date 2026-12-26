"""解码、切镜、纹理分离以及逐镜头点缓存。"""

import json
import struct
import subprocess
from fractions import Fraction

import cv2
import numpy as np

from inference import depth_map, regions

# 兼容 YUV 4:2:0，奇数尺寸仅在右侧和底部补边。
MP4_FILTER = "pad=ceil(iw/2)*2:ceil(ih/2)*2,scale=out_color_matrix=bt709,format=yuv420p"


def padded_size(data):
    return tuple(data[k] + data[k] % 2 for k in ("width", "height"))


def probe(path, stream="V:0"):
    data = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            stream,
            "-show_streams",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(data)["streams"]


def rate(value):
    fps = Fraction(value)
    if not 1 <= fps <= 240:
        raise ValueError("Use --fps between 1 and 240")
    return fps


def get_rate(info, override):
    if override:
        return rate(override)
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            return rate(info.get(key, "0/0"))
        except (ValueError, ZeroDivisionError):
            continue
    raise ValueError("No usable frame rate. Specify --fps.")


def decode(video, root, fps, stream, limit):
    # FFmpeg 自动应用旋转元数据，再将非方形像素和可变帧率统一到输出时间线。
    folder = root / "source"
    folder.mkdir()
    vf = f"setpts=PTS-STARTPTS,fps={fps}:round=near:eof_action=pass,scale=w='max(2,round(iw*sar/2)*2)':h='max(2,round(ih/2)*2)',setsar=1"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-i",
        str(video),
        "-map",
        f"0:{stream}",
        "-an",
        "-vf",
        vf,
        "-pix_fmt",
        "rgb24",
        "-compression_level",
        "1",
    ]
    if limit:
        cmd += ["-frames:v", str(limit)]
    subprocess.run(
        cmd + ["-start_number", "1", "source/%06d.png"], cwd=root, check=True
    )
    count = sum(1 for _ in folder.glob("*.png"))
    if not 1 <= count <= 1048574:
        raise ValueError(f"Invalid Blender frame count: {count}")
    return count


def read(path):
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Cannot decode {path}")
    return image


def save(path, image):
    ok, encoded = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise OSError(path)
    encoded.tofile(path)


def plates(root, name, image):
    # 共享明暗分量不能超过最暗通道，保证逐像素相加无负数与截断。
    floor = image.min(axis=2)
    light = np.minimum(floor, cv2.GaussianBlur(floor, (9, 9), 2))
    save(root / "light" / name, light)
    save(root / "detail" / name, image - light[:, :, None])


def class_groups(value):
    groups = [[int(label) for label in group.split("+")] for group in value.split(",")]
    labels = [label for group in groups for label in group]
    if (
        len(groups) > 3
        or len(set(labels)) != len(labels)
        or not all(0 <= label < 150 for label in labels)
    ):
        raise ValueError("Expected up to 3 disjoint ADE20K groups with IDs 0..149")
    return groups


def parse_cuts(value, n):
    if value == "auto":
        return None
    starts = {int(f) for f in value.split(",")}
    if min(starts) < 1 or max(starts) > n:
        raise ValueError(f"Cut frames must be in 1..{n}")
    return starts | {1}


def grid_size(w, h, edge):
    return tuple(min(axis, max(2, round(axis * edge / max(w, h)))) for axis in (w, h))


def project(inv, xy, near, far):
    # 先把面中心深度平均到顶点，再以针孔相机模型反投影。
    padded = np.pad(inv, 1, mode="edge")
    vertices = (
        padded[:-1, :-1] + padded[1:, :-1] + padded[:-1, 1:] + padded[1:, 1:]
    ) * 0.25
    z = 1 / (1 / far + vertices * (1 / near - 1 / far))
    return (xy * z[:, :, None]).astype("<f4")


def prepare(root, count, fps, args, depth, seg):
    for folder in ("light", "detail", "cache", "masks"):
        (root / folder).mkdir()
    h, w = read(root / "source/000001.png").shape[:2]
    nx, ny = grid_size(w, h, args.grid)
    # 将顶点投影到像素边缘。若采样射线正好穿过多个面的公共顶点，
    # 浮点求交可能漏掉所有面，让少量像素露出世界背景。
    x, y = np.meshgrid(
        (np.rint(np.linspace(0, w, nx + 1)) - w / 2) * (36 / w),
        (h / 2 - np.rint(np.linspace(0, h, ny + 1))) * (36 / w),
    )
    xy = np.stack((x / args.lens, y / args.lens, -np.ones_like(x)), axis=2).astype("f")
    starts = parse_cuts(args.cuts, count)
    layers = {
        "single": ["Surface"],
        "depth": ["Far", "Middle", "Near"],
        "semantic": ["Other", "People", "Sky", "Water"],
    }[args.layers]
    classes = (
        class_groups(args.classes)
        if args.classes
        else [[12], [2], [21, 26, 60, 109, 128]]
    )
    if args.classes:
        layers = ["Other"] + ["Class " + group for group in args.classes.split(",")]
    shots = []
    fp = previous = prev_inv = bounds = None

    def finish():
        if fp:
            fp.seek(0)
            shot = shots[-1]
            fp.write(
                struct.pack(
                    "<12siiffi",
                    b"POINTCACHE2\0",
                    1,
                    (nx + 1) * (ny + 1),
                    0.0,
                    1.0,
                    shot["end"] - shot["start"] + 1,
                )
            )
            fp.close()

    try:
        for f in range(1, count + 1):
            name = f"{f:06d}.png"
            path = root / "source" / name
            frame = read(path)
            if frame.shape[:2] != (h, w):
                raise ValueError("Variable frame size is unsupported")
            thumb = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA)
            cut = (
                f in starts
                if starts is not None
                else (
                    previous is None
                    or cv2.absdiff(previous, thumb).mean() / 255 > args.threshold
                )
            )
            previous = thumb
            if cut:
                finish()
                shots.append({"start": f, "end": f})
                fp = (root / "cache" / f"{len(shots):06d}.pc2").open("wb")
                fp.write(bytes(32))
                bounds = prev_inv = None
            d = depth_map(depth, frame, (nx, ny), args.resolution)
            limits = np.percentile(d, (1, 99))
            bounds = limits if bounds is None else 0.85 * bounds + 0.15 * limits
            inv = np.clip((d - bounds[0]) / max(bounds[1] - bounds[0], 1e-6), 0, 1)
            if prev_inv is not None:
                inv = np.where(
                    abs(inv - prev_inv) < 0.08, 0.65 * inv + 0.35 * prev_inv, inv
                )
            prev_inv = inv
            fp.write(project(inv, xy, args.near, args.far).tobytes())
            if len(layers) > 1:
                # 非零分区分别占用红、绿、蓝通道，黑色表示其余面。
                ids = regions(seg, frame, inv, classes)
                save(
                    root / "masks" / name,
                    np.stack([ids == i for i in (3, 2, 1)], 2).astype("uint8") * 255,
                )
            plates(root, name, frame)
            shots[-1]["end"] = f
            path.unlink()
            if cut or f % 10 == 0 or f == count:
                print(f"Depth {f}/{count} · shot {len(shots)}", flush=True)
    finally:
        if fp and not fp.closed:
            finish()
    (root / "source").rmdir()
    data = {
        "width": w,
        "height": h,
        "grid": [nx, ny],
        "lens": args.lens,
        "fps": str(fps),
        "frames": count,
        "shots": shots,
        "layers": layers,
        "near": args.near,
        "far": args.far,
    }
    (root / "scene.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8"
    )
    return data
