"""Build editable Blender depth meshes, render silent video or verify a lossless master."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import lossless
from inference import load_model
from pipeline import (
    MP4_FILTER,
    class_groups,
    decode,
    get_rate,
    padded_size,
    prepare,
    probe,
)

HERE = Path(__file__).resolve().parent


def blender():
    app = os.getenv("BLENDER") or shutil.which("blender")
    if app:
        return app
    for path in (
        Path("/Applications/Blender.app/Contents/MacOS/Blender"),
        Path(os.getenv("ProgramFiles", "C:/Program Files"))
        / "Blender Foundation/Blender 5.3/blender.exe",
    ):
        if path.is_file():
            return str(path)
    raise FileNotFoundError("Set BLENDER to your Blender executable")


def render_frames(app, project, folder):
    subprocess.run(
        [
            app,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            str(project),
            "--python-exit-code",
            "1",
            "-P",
            str(HERE / "render.py"),
            "--",
            str(folder),
        ],
        check=True,
    )


def render(app, project, name):
    root = project.parent
    data = json.loads((root / "scene.json").read_text(encoding="utf-8"))
    target = root / name
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=root) as tmp:
        # 从保存后的工程重新打开，确保成片经过 Blender 渲染，保留用户的材质及机位修改。
        folder = Path(tmp)
        render_frames(app, project, folder)
        movie = folder / "output.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-framerate",
                data["fps"],
                "-start_number",
                "1",
                "-i",
                "%06d.png",
                "-an",
                "-frames:v",
                str(data["frames"]),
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
                movie.name,
            ],
            cwd=folder,
            check=True,
        )
        streams = probe(movie, "v")
        stream = streams[0]
        if (
            len(streams) != 1
            or probe(movie, "a")
            or stream["codec_name"] != "h264"
            or int(stream["nb_frames"]) != data["frames"]
            or Fraction(stream["avg_frame_rate"]) != Fraction(data["fps"])
            or (stream["width"], stream["height"]) != padded_size(data)
        ):
            raise ValueError("Output verification failed")
        movie.rename(target)
    print("Movie:", target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path, help="Local video file")
    inputs.add_argument(
        "--render-project",
        type=Path,
        help="Re-render an edited .blend next to scene.json",
    )
    parser.add_argument(
        "--output", type=Path, help="New directory (default: builds/<video stem>)"
    )
    parser.add_argument(
        "--blend-only", action="store_true", help="Skip movie rendering"
    )
    parser.add_argument(
        "--layers", choices=["depth", "single", "semantic"], default="depth"
    )
    parser.add_argument(
        "--cuts",
        default="auto",
        help="auto, 1 for no cuts, or comma-separated first frames",
    )
    parser.add_argument(
        "--threshold", type=float, default=0.32, help="Automatic cut sensitivity, 0–1"
    )
    parser.add_argument(
        "--grid", type=int, default=256, help="Faces on the longer side, 8–1024"
    )
    parser.add_argument(
        "--resolution", type=int, default=518, help="Depth model long edge, 140–1120"
    )
    parser.add_argument("--fps", help="Override output rate, e.g. 24 or 30000/1001")
    parser.add_argument("--limit", type=int, help="Stop after N output frames")
    parser.add_argument(
        "--lens",
        type=float,
        default=35,
        help="Assumed focal length on a 36 mm wide sensor",
    )
    parser.add_argument("--near", type=float, default=2)
    parser.add_argument("--far", type=float, default=30)
    parser.add_argument(
        "--models", type=Path, default=Path.home() / ".cache" / "video-depth-blender"
    )
    parser.add_argument(
        "--offline", action="store_true", help="Never download missing models"
    )
    parser.add_argument(
        "--classes", help="Semantic groups, e.g. 12,20+80,2 (ADE20K, zero-based)"
    )
    parser.add_argument(
        "--lossless",
        action="store_true",
        help="Verify every Blender frame and lossless RGB MKV against the decoded input",
    )
    parser.add_argument(
        "--verify",
        type=Path,
        help="Recheck an existing lossless directory against --input",
    )
    parser.add_argument(
        "--reference-hashes",
        type=Path,
        help="Optional BGR24 SHA-256 list, one digest per source frame",
    )
    args = parser.parse_args()
    if args.lossless or args.verify:
        if args.render_project or args.blend_only or args.fps or args.limit is not None:
            parser.error(
                "Lossless verification requires the full unedited input at native fps"
            )
        if args.verify and (args.lossless or args.output):
            parser.error(
                "Use --verify DIR with --input only, optionally with --reference-hashes"
            )
        if (
            args.lossless
            and args.reference_hashes
            and not args.reference_hashes.is_file()
        ):
            parser.error("Missing reference hash list")
    elif args.reference_hashes:
        parser.error("--reference-hashes requires --lossless or --verify")
    if args.classes is not None:
        if args.layers != "semantic":
            parser.error("--classes requires --layers semantic")
        class_groups(args.classes)
    if args.verify:
        if not (args.verify / "scene.json").is_file():
            parser.error("Expected an input video and an existing lossless project")
        return lossless.verify(
            args.input.resolve(), args.verify.resolve(), args.reference_hashes
        )
    app = blender()
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        parser.error("Install ffmpeg and ffprobe on PATH")
    if not args.blend_only:
        encoders = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"])
        if b"libx264" not in encoders.split():
            parser.error("FFmpeg must include libx264")
        if args.lossless and b"libx264rgb" not in encoders.split():
            parser.error("FFmpeg must include libx264rgb")
    if args.render_project:
        if args.blend_only or args.output or not args.render_project.is_file():
            parser.error("Specify an existing .blend without --blend-only or --output")
        project = args.render_project.resolve()
        if project.suffix.lower() != ".blend":
            parser.error("Expected a .blend project")
        name = "edited.mp4"
        number = 1
        while (project.parent / name).exists():
            number += 1
            name = f"edited-{number}.mp4"
        return render(app, project, name)
    if not args.input.is_file():
        parser.error("Input must be a local video file")
    if not (
        8 <= args.grid <= 1024
        and 140 <= args.resolution <= 1120
        and 1 <= args.lens <= 500
        and 0.01 <= args.near < args.far <= 100000
        and 0 <= args.threshold <= 1
        and (args.limit is None or args.limit > 0)
    ):
        parser.error("Invalid geometry, threshold or frame limit")
    video = args.input.resolve()
    root = (args.output or Path("builds") / video.stem).resolve()
    if root.exists():
        parser.error(f"Output exists. Choose another --output directory: {root}")
    streams = probe(video)
    if not streams:
        parser.error("No video stream")
    info = streams[0]
    fps = get_rate(info, args.fps)
    if info.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        parser.error("Convert HDR (PQ/HLG) to SDR before processing.")
    if args.lossless:
        lossless.source_filter(info)
    subprocess.run([app, "--version"], stdout=subprocess.DEVNULL, check=True)
    depth = load_model("depth", args.models, args.offline)
    seg = (
        load_model("seg", args.models, args.offline)
        if args.layers == "semantic"
        else None
    )
    root.mkdir(parents=True)
    print("Decoding", video.name, "at", fps, "fps", flush=True)
    if args.lossless:
        count = lossless.extract(video, root, info, fps)
    else:
        count = decode(video, root, fps, info["index"], args.limit)
    prepare(root, count, fps, args, depth, seg)
    subprocess.run(
        [
            app,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "-P",
            str(HERE / "scene.py"),
            "--",
            str(root),
        ],
        check=True,
    )
    project = root / "scene.blend"
    if not project.is_file():
        raise FileNotFoundError(project)
    print("Scene:", project, flush=True)
    if args.lossless:
        (root / "render").mkdir()
        render_frames(app, project, root / "render")
        lossless.encode(
            root, json.loads((root / "scene.json").read_text(encoding="utf-8"))
        )
        lossless.verify(video, root, args.reference_hashes)
    elif not args.blend_only:
        render(app, project, "output.mp4")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        ZeroDivisionError,
        subprocess.CalledProcessError,
    ) as error:
        sys.exit(f"Failed: {error}")
