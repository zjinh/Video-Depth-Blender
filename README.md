# Video Depth Blender

**简体中文** · [English](README.en.md)

把本地视频变成可编辑的 Blender 动态深度网格，按镜头分组，再用 Cycles 渲染静音 MP4，或导出经过逐帧像素验收的无损 MKV。适合做分层调色、灰模检查和小幅移机视差。工程独立运行，无需 Ocean 的素材或脚本。

![海滨浴场同步对比，左为原片，中为 Blender 三维灰模，右为无损重建](docs/comparison.gif)

《海滨浴场》三个镜头同步对比。左侧使用经原片逐帧 SHA-256 核对的 RGB 存档，中间是 Blender 深度网格的灰模渲染，右侧取自无损 MKV。全片 1,440 帧在原机位、1920 × 1080 下逐帧验收，RGB 差异像素为 0。GIF 已缩小、抽帧并限色，仅供预览。

**能恢复的是原机位看见的表面。** 人物、光影和反射的外观来自逐帧纹理。程序估算相对深度，使用固定的假设相机，画面中的运动由点缓存和纹理承载。它无法恢复遮挡背面、真实尺寸、原摄影机轨迹或带骨骼的独立角色。大幅移机会露出空洞或拉伸。

## 快速开始

安装 Python 3.10–3.13（推荐 3.12）、Blender 5.3.1 和带有 ffprobe、libx264 的 FFmpeg。将 ffmpeg 和 ffprobe 加入 PATH。找不到 Blender 时，用环境变量 `BLENDER` 指定可执行文件的完整路径。已在 macOS、Python 3.12 和 Blender 5.3.1 上测试。启动器优先使用当前兼容的 Python。若默认版本不兼容，将通过 PATH 或 Windows 的 py 查找 3.12、3.13、3.11、3.10。

从 [GitHub](https://github.com/zjinh/Video-Depth-Blender) 下载源码并解压，或使用下方命令。建议先用短片测试。Windows 启动器尚未在真机上验证。

```sh
git clone https://github.com/zjinh/Video-Depth-Blender.git
cd Video-Depth-Blender
```

**双击运行**　解压到可写目录，macOS 双击 [Start.command](Start.command)，Windows 双击 [Start.cmd](Start.cmd)，选择一个本地视频。Windows 图形选择器需要 Tk 和 Python Launcher。首次运行会在项目内创建 `.venv`、安装 Python 依赖并下载模型。视频在本机处理。命令行也可以直接运行。

```sh
python3 run.py --input "my video.mp4"
```

Windows 可将 `python3` 换成 `py -3`。macOS 若解压后丢失执行权限，可在项目目录运行 `zsh Start.command`。已有自己的虚拟环境时，先执行 `python -m pip install -r requirements.txt`，再以 `python reconstruct.py` 替代 `python3 run.py`。

| 默认输出 | 用途 |
| --- | --- |
| `builds/my video/scene.blend` | 可编辑的场景、摄影机、镜头集合、材质和修改器 |
| `builds/my video/output.mp4` | 从保存的 Blender 工程重新打开并渲染的 H.264 静音影片 |
| `scene.json` | 实际帧率、尺寸、分镜、网格和投影参数 |
| `light/`、`detail/`、`cache/`、`masks/` | 明暗层、彩色残差、PC2 点缓存、分区图 |

**迁移时请复制整个输出目录。** 只拷贝 .blend 会丢失纹理和动画。已有同名目录时脚本停止，请用 `--output` 选择新目录。长视频可能占用几十 GB，建议先试 24 帧。中断后保留已生成的数据，暂不支持断点恢复。

## 1:1 无损重建与逐帧验收

双击 [Lossless.command](Lossless.command)（macOS）或 [Lossless.cmd](Lossless.cmd)（Windows）选择视频，结果保存到 `builds/<片名>-lossless/`。也可以在命令行调用。

需要核对原机位的每个像素时，使用 `--lossless`。准备带有 `libx264rgb` 和 `libx264` 的 FFmpeg，并为完整渲染序列和母版预留空间。1080p 一分钟素材可能占用数十 GB。

```sh
python3 run.py --input clip.mp4 --lossless --output builds/exact
```

**只有 `verification.json` 中的 `status` 为 `PASS` 才表示通过。** 脚本将输入按固定规则解码为 8 位 RGB，逐帧估计深度并生成工程。接着重新打开工程，用 Blender 渲染 PNG，只用这些 PNG 编码两部静音影片。验收时独立解码输入与 MKV，逐帧比较三组像素。任何一个像素的任一通道相差 1 级都会失败，程序返回非零退出码。

| 输出 | 用途 |
| --- | --- |
| `scene.blend` 和配套目录 | 保留可编辑网格、材质、动画及分镜 |
| `render/000001.png` 等 | Blender 实际输出的 RGB 帧，保留用于复核 |
| `lossless.mkv` | H.264 RGB、CRF 0、全范围、无音轨，建议使用支持 RGB H.264 的播放器 |
| `preview.mp4` | 便于浏览的有损版本，仅检查规格。奇数尺寸会在右侧或下方补边 |
| `verification.json` | 验收状态、解码参数、帧数、首个失败帧、差异像素数和最大通道误差 |
| `errors.csv` | 每帧三份 SHA-256、可选参考核对结果、三组差异像素数、最大误差和平均绝对误差 |

`source_render` 对比输入与 Blender，`source_master` 对比输入与 MKV，`render_master` 对比 Blender 与 MKV。帧号从 1 开始。每帧同一像素有多个通道变化也只计一次。若输入、输出缺失或规格不符，验收可能在生成逐帧数据前停止。文件存在、`RUNNING` 或未完成的报告都不能视为通过。

### 再次验收

保留原视频及整个输出目录。以下命令只更新两份报告，不会调用 Blender 重渲或重新推理。第一条直接复核，第二条额外核对已有的独立参考清单。

```sh
python3 run.py --input clip.mp4 --verify builds/exact
python3 run.py --input clip.mp4 --verify builds/exact --reference-hashes source.sha256
```

自动化流程应同时检查本次命令退出码为 0 和报告状态为 PASS。进入复核后，缺失原片或参考清单会将报告标记为 FAIL。参数解析或环境初始化失败时可能保留上次报告。复核要求输入帧率与工程一致，即使只有一帧也会检查。复核无需安装 Blender 或下载模型。

也可以在首次 `--lossless` 时添加 `--reference-hashes`。清单每行一个 SHA-256 十六进制摘要，按解码顺序排列，每帧使用从上到下连续排列的 BGR24 原始字节，不含文件头。修改 .blend 后需另行渲染。`--verify` 检查磁盘上的帧和影片，不检查未渲染的编辑。

### 适用范围

- 恒定帧率、固定尺寸、方形像素、无需旋转的常见 8 位 SDR 视频。保留帧顺序和原始帧率，按容器时间基允许时间戳舍入，时间原点从首帧开始。变帧率、HDR、高位深或需旋转的素材请先规范化，验收基准将是规范化后的文件。
- 不能与 `--fps`、`--limit`、`--blend-only` 或 `--render-project` 合用。标准模式适合试渲和修改后出片。
- YUV 输入按照色彩矩阵标记转换。缺少标记时，高度至少 720 使用 BT.709，其余使用 BT.601。具体滤镜和 FFmpeg 版本写入报告。播放器色彩管理可能影响观感。
- **1:1 仅指约定解码下的原机位 RGB 像素。** 验收不涵盖原始 YUV 样本、容器字节、音频、隐藏几何或真实尺度。单目深度仍为估算值。

## 常用命令

```sh
python3 run.py --input clip.mp4 --limit 24 --output builds/test
python3 run.py --input clip.mp4 --blend-only --output builds/edit
python3 run.py --render-project builds/edit/scene.blend
python3 run.py --input clip.mp4 --layers semantic --output builds/semantic
python3 run.py --input clip.mp4 --layers semantic --classes 12,20,2 --output builds/custom
python3 run.py --input clip.mp4 --cuts 1,97,205 --fps 24000/1001 --output builds/manual
```

| 选项 | 默认值 | 作用 |
| --- | --- | --- |
| `--layers` | `depth` | 按相对深度分成远、中、近景。`single` 每镜一张网格。`semantic` 分为其他、人物、天空和水域 |
| `--classes` | 语义模式内置分组 | 使用从 0 起算的 ADE20K 类别 ID。逗号分隔最多三组，组内用 `+` 合并，未选中的类进入 Other。例中 12、20、2 对应人、汽车、天空 |
| `--cuts` | `auto` | 使用相邻缩略图平均色差检测硬切。手动填写**输出时间线**每镜首帧，从 1 起算。`--cuts 1` 视为单镜头 |
| `--threshold` | 0.32 | 自动切镜阈值 0–1。调高可减少误切，渐变和闪光建议手工标记 |
| `--grid` | 256 | 网格长边面数，范围 8–1024。翻倍后缓存约增至四倍 |
| `--resolution` | 518 | 深度网络的目标长边，范围 140–1120，按 14 的倍数取整。与成片分辨率独立 |
| `--lens` | 35 | 假设的焦距，单位毫米，按水平传感器宽 36 毫米计算 |
| `--near`、`--far` | 2、30 | 相对深度映射范围，影响视差 |
| `--fps` | 输入平均帧率 | 可选 1–240 或等值分数。可变帧率输入会重采样为恒定帧率 |
| `--limit` | 全片 | 仅处理前 N 个输出帧 |

适用 FFmpeg 可以解码的常见 SDR 视频。脚本读取首条非封面视频流，应用旋转信息，转换为方形像素、偶数宽高和 8 位 RGB。PQ/HLG 视频请先转换为 SDR。输出不含音频，不保证有损 MP4 逐像素一致。

## 在 Blender 中编辑

1. 打开 `scene.blend`。实体视图显示几何。按小键盘 0 切换相机，按 F12 看原色渲染。
2. 根据时间线标记找到当前镜头，展开对应集合。各层可独立移动和隐藏。隐藏一层会露出缺失区域。动画已控制镜头显隐，修改时注意关键帧。
3. 在物体自定义属性中调整 `Light`、`Detail` 和 `Clay`。前两者默认为 1，分别调节共享明暗与颜色细节。将 Clay 设为 1 检查灰模。分区共享基础网格，避免改变点缓存之前的顶点顺序。
4. 将修改后的工程保存在 `scene.json` 同级，保留原始帧范围和尺寸。使用 `--render-project` 输出 `edited.mp4`、`edited-2.mp4` 等，保留旧影片。只打开可信工程。

奇数尺寸工程再次导出 MP4 时，仅在右侧或下方补一个像素，原始工程和无损母版保持原尺寸。

## 推理、隐私与发布

[推理模块](inference.py) 使用 ONNX Runtime CPU。首次运行下载 [Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small)（约 99 MB）。仅语义模式额外下载 [SegFormer B0 ADE20K](https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512)（约 15 MB，[类别表](https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512/blob/main/config.json)）。版本固定，加载前校验 SHA-256。

模型默认保存在 `~/.cache/video-depth-blender/`，文件名为 `depth.onnx` 和 `seg.onnx`。可用 `--models PATH` 指定目录。安装依赖并准备好模型后使用 `--offline` 禁止下载。深度、分区均为逐帧估计，快速移动、反光、细小物体可能产生闪烁和误分。

**模型与演示素材的许可**  MIT 适用于本项目源码。默认深度模型的 [Small 上游权重](https://github.com/DepthAnything/Depth-Anything-V2#license) 采用 Apache-2.0。可选语义模式使用的 [SegFormer 模型卡](https://huggingface.co/nvidia/segformer-b0-finetuned-ade-512-512) 标为 other，[NVIDIA 上游许可第 3.3 条](https://github.com/NVlabs/SegFormer/blob/master/LICENSE) 对适用作品有非商业研究或评估限制。商业用途请先核实所用 ONNX 权重的授权，或使用默认深度模式。演示 GIF 仅用于展示，复制或再发布前请确认素材授权。

源码采用 [MIT 许可](LICENSE)。第三方模型及输入素材分别受各自许可约束。**生成的纹理可以还原源画面**，分享工程前请确认授权。运行 `python3 package.py` 只打包清单内的源码、文档、测试和上方的对比 GIF。原片、音轨、权重和生成的工程均保留在本地。

## 验证

在已安装依赖且已缓存两个模型的环境中运行 `python tests/smoke.py`。测试使用合成短片，检查横竖屏、分数帧率、自动与手动切镜、PC2 几何、迁移、灰模重渲、静音导出和仅生成工程。

缓存深度模型后，运行 `python tests/lossless_test.py` 检查无损模式。测试会故意改变一个像素、删除一帧、提供错误的参考摘要，确认三种情况均不能通过验收。

发布前运行 `python package.py` 和 `python tests/release.py`，核对压缩包、双语链接和启动权限。GitHub Actions 自动检查依赖安装、命令行入口和打包，完整渲染测试需在本地运行。
