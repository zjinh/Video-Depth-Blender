"""验证工程迁移、时间线、缓存几何、分区互斥以及可编辑属性。"""

import json
from pathlib import Path

import bpy
import numpy as np

root = Path(bpy.data.filepath).resolve().parent
scene = bpy.context.scene
meta = json.loads((root / "scene.json").read_text(encoding="utf-8"))
assert all(
    Path(path).resolve().is_relative_to(root) and Path(path).is_file()
    for path in bpy.utils.blend_paths(absolute=True)
)
assert not bpy.data.sounds
nx, ny = meta["grid"]
for i, shot in enumerate(meta["shots"], 1):
    cache = np.memmap(
        root / "cache" / f"{i:06d}.pc2", dtype="<f4", offset=32, mode="r"
    ).reshape(-1, (nx + 1) * (ny + 1), 3)
    for f in sorted({shot["start"], (shot["start"] + shot["end"]) // 2, shot["end"]}):
        scene.frame_set(f)
        graph = bpy.context.evaluated_depsgraph_get()
        active = [
            ob for ob in scene.objects if ob.type == "MESH" and not ob.hide_render
        ]
        assert len(active) == len(meta["layers"]) and all(
            ob.name.startswith(f"{i:03d}") for ob in active
        )
        assert (
            sum(len(ob.evaluated_get(graph).data.polygons) for ob in active) == nx * ny
        )
        # 验证动态网格实际跟随 PC2，而非只有纹理在播放。
        z = [v.co.z for ob in active for v in ob.evaluated_get(graph).data.vertices]
        expected = cache[f - shot["start"], :, 2]
        assert np.isclose(min(z), expected.min(), atol=1e-4)
        assert np.isclose(max(z), expected.max(), atol=1e-4)
for ob in scene.objects:
    if ob.type == "MESH":
        ob["Clay"] = 1.0
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(root / "clay.blend"), compress=True)
print("Relocation, PC2, layers and editing OK")
