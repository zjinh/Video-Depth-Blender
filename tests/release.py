"""检查公开文件、启动权限、文档相对链接和打包内容，无需模型或 Blender。"""

import re
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from package import FILES, PREVIEW


def main():
    prefix = "video-depth-blender/"
    with ZipFile(ROOT / "dist/video-depth-blender.zip") as archive:
        assert archive.testzip() is None
        assert sorted(archive.namelist()) == sorted(prefix + f for f in FILES)
        for name in FILES:
            entry = archive.getinfo(prefix + name)
            data = archive.read(entry)
            assert data == (ROOT / name).read_bytes(), name
            if name.endswith(".command"):
                assert entry.external_attr >> 16 & 0o111, name
            if name == PREVIEW:
                assert data.startswith((b"GIF87a", b"GIF89a"))
                continue
            assert name.endswith(
                (".md", ".py", ".cmd", ".command", ".txt", ".yml")
            ) or name in {"LICENSE", ".gitignore"}
            text = data.decode("utf-8")
            if name.startswith("README"):
                links = re.findall(r"\]\(([^)]+)\)", text)
                assert PREVIEW in links
                for url in links:
                    if not url.startswith(("https://", "#")):
                        assert url.split("#")[0] in FILES, url
    print("Release checks passed")


if __name__ == "__main__":
    main()
