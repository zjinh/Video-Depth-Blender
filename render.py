"""在 Blender 后台渲染工程中的每帧，拒绝缺失的相对路径和时间线变更。"""

import json
import sys
from pathlib import Path

import bpy

dest = Path(sys.argv[sys.argv.index("--") + 1])
root = Path(bpy.data.filepath).parent
data = json.loads((root / "scene.json").read_text(encoding="utf-8"))
scene = bpy.context.scene
if (scene.frame_start, scene.frame_end) != (1, data["frames"]):
    raise ValueError("Keep the original frame range")
for filename in bpy.utils.blend_paths(absolute=True):
    if not Path(filename).exists():
        raise FileNotFoundError(filename)
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.render.use_file_extension = True
scene.render.use_persistent_data = True
for frame in range(1, data["frames"] + 1):
    for folder in ["light", "detail"] + (["masks"] if len(data["layers"]) > 1 else []):
        path = root / folder / f"{frame:06d}.png"
        if not path.is_file():
            raise FileNotFoundError(path)
    scene.frame_set(frame)
    scene.render.filepath = str(dest / f"{frame:06d}.png")
    bpy.ops.render.render(write_still=True)
