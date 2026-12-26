"""初始化项目虚拟环境，无参数时打开本地文件选择器。"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def choose():
    if sys.platform == "darwin":
        result = subprocess.run(
            [
                "osascript",
                "-e",
                'POSIX path of (choose file with prompt "选择视频 / Select a video")',
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        return result.stdout.rstrip("\n")
    try:
        import tkinter as tk
        from tkinter.filedialog import askopenfilename
    except ImportError:
        sys.exit("Install Tk or pass --input video.mp4")
    window = tk.Tk()
    window.withdraw()
    try:
        return askopenfilename(title="选择视频 / Select a video")
    finally:
        window.destroy()


def interpreter():
    # 系统默认解释器可能过旧，优先使用当前兼容版本，再查找并存的版本。
    if (3, 10) <= sys.version_info[:2] <= (3, 13):
        return [sys.executable]
    for version in ("3.12", "3.13", "3.11", "3.10"):
        if os.name == "nt":
            cmd = ["py", "-" + version]
        else:
            cmd = ["python" + version]
        if not shutil.which(cmd[0]):
            continue
        result = subprocess.run(
            [*cmd, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip() == version:
            return cmd
    sys.exit("请安装 Python 3.10–3.13 并加入 PATH / Install Python 3.10–3.13 on PATH.")


def main():
    args = sys.argv[1:]
    if not args or args == ["--lossless"]:
        path = choose()
        if not path:
            return
        name = Path(path).stem + ("-lossless" if args else "")
        args.extend(["--input", path, "--output", str(ROOT / "builds" / name)])
    env = ROOT / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    req = ROOT / "requirements.txt"
    marker = env / "video-depth-deps"
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    if not python.exists():
        if "--offline" in args:
            sys.exit("Install dependencies before using offline mode.")
        subprocess.run([*interpreter(), "-m", "venv", str(env)], check=True)
    if "--offline" not in args and (
        not marker.exists() or marker.read_text() != digest
    ):
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", str(req)], check=True
        )
        marker.write_text(digest)
    sys.exit(subprocess.call([str(python), str(ROOT / "reconstruct.py"), *args]))


if __name__ == "__main__":
    main()
