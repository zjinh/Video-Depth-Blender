# Video Depth Blender

[简体中文](README.md) · **English**

Turn a local video into animated depth meshes in Blender. Edit layers by shot, then render a silent MP4 or a pixel-verified lossless MKV with Cycles. This standalone project needs no Ocean footage or scripts.

![Seaside Baths in sync, from left to right, original frames, Blender clay render and lossless reconstruction](docs/comparison.gif)

Three shots from *Seaside Baths* play in sync. The left panel uses archived RGB frames checked against the original frame hashes (SHA-256). The center shows the Blender depth mesh rendered in clay. The right panel comes from the lossless MKV. At the original viewpoint and 1920 × 1080 resolution, all 1,440 frames matched with zero differing RGB pixels. The GIF uses a smaller image, fewer frames and a limited palette for preview only.

**The mesh covers surfaces visible from the original viewpoint.** Frame textures preserve the appearance of people, lighting and reflections. A fixed, assumed camera projects relative depth. Point caches and textures carry the apparent motion. You can adjust layers and explore small parallax shifts. Large moves can reveal gaps or stretching. The pipeline cannot recover hidden surfaces, measured dimensions, camera tracking or rigged characters.

## Quick start

Install Python 3.10–3.13 (3.12 recommended), Blender 5.3.1, and FFmpeg with ffprobe and libx264. Put ffmpeg and ffprobe on PATH. Set `BLENDER` to the full executable path if discovery fails. Tested on macOS with Python 3.12 and Blender 5.3.1. The launcher uses the current Python if compatible. Otherwise it tries 3.12, 3.13, 3.11 and 3.10 via PATH or the Windows py launcher.

Download and extract the source from [GitHub](https://github.com/zjinh/Video-Depth-Blender) or use the commands below. Start with a short clip. The Windows launcher has not yet been tested on Windows.

```sh
git clone https://github.com/zjinh/Video-Depth-Blender.git
cd Video-Depth-Blender
```

**Double-click** [Start.command](Start.command) on macOS or [Start.cmd](Start.cmd) on Windows in a writable copy of the project. Choose a local video. The Windows picker uses Tk and the Python Launcher. On first use the launcher creates a project-local `.venv`, installs Python dependencies and downloads model weights. Video processing stays local. You can also run the following command.

```sh
python3 run.py --input "my video.mp4"
```

On Windows replace `python3` with `py -3`. If extraction removed execute permissions on macOS, run `zsh Start.command`. To use your own virtual environment, run `python -m pip install -r requirements.txt` and substitute `python reconstruct.py` for `python3 run.py`.

| Default output | Contents |
| --- | --- |
| `builds/my video/scene.blend` | Camera, shot collections, editable meshes, materials and modifiers |
| `builds/my video/output.mp4` | Silent H.264 video rendered by reopening the saved Blender project |
| `scene.json` | Frame rate, dimensions, shot boundaries, grid and projection settings |
| `light/`, `detail/`, `cache/`, `masks/` | Shared light channel, color residuals, PC2 caches and masks |

**Move the whole output directory together.** A lone .blend loses its textures and motion. The launcher refuses existing output directories. Choose a fresh one with `--output`. Long clips may require tens of GB. Try 24 frames first. Interrupted builds leave intermediate files and do not resume automatically.

## 1:1 lossless reconstruction and verification

Double-click [Lossless.command](Lossless.command) on macOS or [Lossless.cmd](Lossless.cmd) on Windows and select a video. Results go to `builds/<name>-lossless/`. Alternatively, use the command below.

Use `--lossless` to check every pixel from the original viewpoint. FFmpeg must include `libx264rgb` and `libx264`. Allow space for the full render sequence and master. A minute of 1080p footage can require tens of GB.

```sh
python3 run.py --input clip.mp4 --lossless --output builds/exact
```

**Only `"status": "PASS"` in `verification.json` confirms a match.** The pipeline decodes the input to 8-bit RGB under a fixed conversion, estimates depth and builds a scene. Blender reopens the scene and renders PNGs. Those PNGs alone feed both silent encodes. The verifier independently decodes the input and the MKV and compares all three pairs frame by frame. A one-level difference in one channel of a single pixel fails verification and returns a nonzero exit code.

| Output | Purpose |
| --- | --- |
| `scene.blend` and its dependencies | Editable meshes, materials, animation and shots |
| `render/000001.png` and subsequent frames | Actual Blender RGB renders retained for verification |
| `lossless.mkv` | Full-range H.264 RGB at CRF 0 without audio. Use a player that supports RGB H.264 |
| `preview.mp4` | Lossy viewing copy checked for format only. Odd dimensions are padded at the right or bottom |
| `verification.json` | Status, decode settings, frame count, first failed frame, changed pixel counts and largest channel error |
| `errors.csv` | Three SHA-256 digests per frame, optional reference result, changed pixel counts, maximum error and mean absolute error for each pair |

`source_render` compares input against Blender, `source_master` compares input against MKV, and `render_master` compares Blender against MKV. Frames start at 1. A pixel counts once per frame even if several of its channels differ. Missing files or invalid formats can stop verification before per-frame results are available. The existence of a movie, a `RUNNING` status or an incomplete report cannot establish a pass.

### Verify an existing render

Keep the input video and the entire project directory. These commands refresh both reports without Blender or model inference. The second command also checks an independent reference list.

```sh
python3 run.py --input clip.mp4 --verify builds/exact
python3 run.py --input clip.mp4 --verify builds/exact --reference-hashes source.sha256
```

For automation, require both a zero exit code for this run and a PASS report. Once verification starts, a missing input or hash list records FAIL. Argument or environment errors can leave a previous report in place. The source frame rate must match the project even for a single frame. Verification requires neither Blender nor model downloads.

You can also supply `--reference-hashes` during the initial `--lossless` build. The list contains one hexadecimal SHA-256 digest per frame in decode order. Hash contiguous, top-to-bottom BGR24 bytes without file headers. After editing the .blend, render separately. Verification checks the frames and movies on disk, not unrendered edits.

### Scope

- Use common 8-bit SDR video with a constant frame rate, fixed dimensions, square pixels and no rotation metadata requiring a transform. Frame order and rate are preserved. Timestamps are measured from the first frame and allow container time-base rounding. Normalize VFR, HDR, higher bit depths or rotated footage first. The normalized file then becomes the reference.
- Do not combine this mode with `--fps`, `--limit`, `--blend-only` or `--render-project`. Use standard mode for excerpts and edited renders.
- YUV conversion uses the declared color matrix. Without a tag the fallback is BT.709 for heights of at least 720 and BT.601 otherwise. The report records the exact filter and FFmpeg version. Player color management can affect appearance.
- **1:1 applies only to decoded RGB pixels at the original viewpoint.** It does not certify the original YUV samples, container bytes, audio, occluded geometry or real-world scale. Monocular depth remains an estimate.

## Examples

```sh
python3 run.py --input clip.mp4 --limit 24 --output builds/test
python3 run.py --input clip.mp4 --blend-only --output builds/edit
python3 run.py --render-project builds/edit/scene.blend
python3 run.py --input clip.mp4 --layers semantic --output builds/semantic
python3 run.py --input clip.mp4 --layers semantic --classes 12,20,2 --output builds/custom
python3 run.py --input clip.mp4 --cuts 1,97,205 --fps 24000/1001 --output builds/manual
```

| Option | Default | Effect |
| --- | --- | --- |
| `--layers` | `depth` | Far, middle and near bands. Use `single` for one mesh per shot or `semantic` for Other, People, Sky and Water |
| `--classes` | Built-in semantic groups | Zero-based ADE20K IDs. Use commas for up to three groups and `+` within a group. Remaining classes go to Other. The example selects people, cars and sky |
| `--cuts` | `auto` | Detect hard cuts by mean color difference between thumbnails. Or provide one-based shot starts on the **output timeline**. Use `--cuts 1` for one shot |
| `--threshold` | 0.32 | Automatic cut threshold from 0 to 1. Raise it to reduce false cuts. Set cuts manually for flashes or dissolves |
| `--grid` | 256 | Faces on the long edge, 8–1024. Doubling this roughly quadruples cache size |
| `--resolution` | 518 | Target long edge for depth inference, 140–1120, rounded to multiples of 14. Independent of output dimensions |
| `--lens` | 35 | Assumed focal length in mm on a 36 mm wide sensor |
| `--near`, `--far` | 2, 30 | Relative depth range controlling parallax |
| `--fps` | Input average rate | Integer or fraction from 1 to 240. Variable frame rates are resampled to a constant rate |
| `--limit` | All frames | Process the first N output frames |

Use common SDR videos supported by FFmpeg. The pipeline reads the first non-cover video stream, applies rotation metadata and converts to square pixels, even dimensions and 8-bit RGB. Convert PQ/HLG footage to SDR first. The MP4 contains no audio. Lossy encoding can change pixels.

## Editing in Blender

1. Open `scene.blend`. Solid view shows geometry. Press Numpad 0 for the camera and F12 for a color render.
2. Use timeline markers to find the current shot collection. Move or hide individual layers. Hiding a layer reveals missing geometry. Shot visibility uses keyframes.
3. Adjust `Light`, `Detail` and `Clay` under Object Properties → Custom Properties. The first two gains default to 1. Set Clay to 1 to inspect geometry. Layers share a base mesh. Preserve vertex order before the cache modifier.
4. Save edits next to `scene.json`, keeping the original frame range and resolution. Use `--render-project` to create `edited.mp4`, `edited-2.mp4`, and so on. Only open trusted projects.

When re-rendering odd dimensions to MP4, the encoder pads the right or bottom edge by one pixel as needed. The project and lossless master keep their original dimensions.

## Models, privacy and distribution

[Inference](inference.py) uses ONNX Runtime on CPU. First use downloads [Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small) (about 99 MB). Semantic mode also downloads [SegFormer B0 ADE20K](https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512) (about 15 MB, [class IDs](https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512/blob/main/config.json)). Model revisions are pinned and SHA-256 checksums verified before loading.

The default cache is `~/.cache/video-depth-blender/` with files `depth.onnx` and `seg.onnx`. Override it with `--models PATH`. Once dependencies and weights are installed, use `--offline` to prevent downloads. Framewise predictions can flicker or misclassify small objects, reflections and fast motion.

**Model and demo licenses**  MIT covers this project's source code. The default [upstream Small weights](https://github.com/DepthAnything/Depth-Anything-V2#license) use Apache-2.0. For optional semantic layers, the [SegFormer model card](https://huggingface.co/nvidia/segformer-b0-finetuned-ade-512-512) lists “other”. [Section 3.3 of NVIDIA's upstream license](https://github.com/NVlabs/SegFormer/blob/master/LICENSE) limits covered works to non-commercial research or evaluation. Before commercial use, confirm permissions for the ONNX weights or use the default depth mode. Check media rights before reusing or redistributing the demo GIF.

The code uses the [MIT License](LICENSE). Third-party models and media have their own terms. **Generated textures can reproduce the input imagery.** Check rights before sharing generated projects. Run `python3 package.py` to package only the listed source files, documentation, tests and the comparison GIF above. Source footage, audio, weights and generated projects stay local.

## Verification

With dependencies and both models installed, run `python tests/smoke.py`. Synthetic clips exercise landscape and portrait video, fractional rates, automatic and manual cuts, PC2 deformation, relocation, clay re-rendering, silent encoding and scene-only output.

With the depth model cached, run `python tests/lossless_test.py` to check lossless mode. The test changes one pixel, removes a frame and supplies an invalid reference digest to verify that each case fails.

Before release, run `python package.py` and `python tests/release.py` to check the archive, links and executable permissions. GitHub Actions checks dependency installation, CLI startup and packaging. Run the full rendering tests locally.
