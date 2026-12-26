"""从公开文件清单创建发布包，禁止把输入素材、模型或输出目录带入压缩包。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
PREVIEW = "docs/comparison.gif"
FILES = [
    PREVIEW,
    ".github/workflows/check.yml",
    "tests/release.py",
    "README.md",
    "README.en.md",
    "LICENSE",
    ".gitignore",
    "requirements.txt",
    "Start.command",
    "Start.cmd",
    "Lossless.command",
    "Lossless.cmd",
    "run.py",
    "reconstruct.py",
    "pipeline.py",
    "lossless.py",
    "inference.py",
    "scene.py",
    "render.py",
    "tests/check_blend.py",
    "tests/smoke.py",
    "tests/lossless_test.py",
    "package.py",
]


def main():
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / "video-depth-blender.zip"
    with TemporaryDirectory(dir=dist) as tmp:
        archive = Path(tmp) / target.name
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for name in FILES:
                path = ROOT / name
                limit = 8 * 1024 * 1024 if name == PREVIEW else 512 * 1024
                if path.resolve(strict=True) != path or path.stat().st_size > limit:
                    raise ValueError(name)
                if name == PREVIEW:
                    with path.open("rb") as preview:
                        if preview.read(6) not in (b"GIF87a", b"GIF89a"):
                            raise ValueError(name)
                else:
                    path.read_text(encoding="utf-8")
                # 从 Windows 打包时也为 macOS 启动器保留可执行位。
                entry = ZipInfo(f"video-depth-blender/{name}")
                entry.create_system = 3
                entry.external_attr = (
                    0o100755 if name.endswith(".command") else 0o100644
                ) << 16
                bundle.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)
        with ZipFile(archive) as bundle:
            if bundle.testzip() or len(set(bundle.namelist())) != len(FILES):
                raise ValueError("Invalid archive")
        archive.replace(target)
    print(target)


if __name__ == "__main__":
    main()
