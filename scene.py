"""在 Blender 的 Python 中组装可编辑场景。"""

import json
import math
import struct
import sys
from fractions import Fraction
from pathlib import Path

import bpy as b
import numpy as np

root = Path(sys.argv[sys.argv.index("--") + 1])
config = json.loads((root / "scene.json").read_text(encoding="utf-8"))
NX, NY = config["grid"]
W, H = NX + 1, NY + 1


def sequence(folder):
    im = b.data.images.load(str(root / folder / "000001.png"))
    im.source = "SEQUENCE"
    im.colorspace_settings.name = "Non-Color"
    im.name = folder
    return im


def linear(data):
    a = data.animation_data
    if a is None or a.action is None:
        return
    for lay in a.action.layers:
        for strip in lay.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    for k in fc.keyframe_points:
                        k.interpolation = "LINEAR"


def visible(thing, a, z):
    for key in ["hide_render", "hide_viewport"]:
        for frame, off in [(a - 1, True), (a, False), (z, False), (z + 1, True)]:
            setattr(thing, key, off)
            thing.keyframe_insert(data_path=key, frame=frame)


def gamma_group():
    # 非色彩数据在相加之后只解码一次，避免黑位变化；支持两段式标准显示曲线。
    tree = b.data.node_groups.new("底片 ｜ 显示编码还原", "ShaderNodeTree")
    tree.interface.new_socket(
        name="输入", in_out="INPUT", socket_type="NodeSocketColor"
    )
    tree.interface.new_socket(
        name="线性光", in_out="OUTPUT", socket_type="NodeSocketColor"
    )

    def node(kind, x, y):
        z = tree.nodes.new(kind)
        z.location = (x, y)
        return z

    a = node("NodeGroupInput", -960, 0)
    z = node("NodeGroupOutput", 720, 0)
    sep = node("ShaderNodeSeparateXYZ", -760, 0)
    join = node("ShaderNodeCombineXYZ", 530, 0)
    tree.links.new(a.outputs[0], sep.inputs[0])
    tree.links.new(join.outputs[0], z.inputs[0])
    for i in range(3):

        def calc(op, x, y, *args, channel=i):
            n = node("ShaderNodeMath", x, y - channel * 530)
            n.operation = op
            for s, v in zip(n.inputs, args):
                if isinstance(v, b.types.NodeSocket):
                    tree.links.new(v, s)
                else:
                    s.default_value = v
            return n.outputs[0]

        u = sep.outputs[i]
        lo = calc("DIVIDE", -550, 0, u, 12.92)
        t = calc("MULTIPLY_ADD", -550, -165, u, 1 / 1.055, 0.055 / 1.055)
        hi = calc("POWER", -315, -165, t, 2.4)
        mix = calc("GREATER_THAN", -315, -330, u, 0.04045)
        dif = calc("SUBTRACT", -90, -80, hi, lo)
        out = calc("MULTIPLY_ADD", 160, -60, dif, mix, lo)
        tree.links.new(out, join.inputs[i])
    return tree


def surface_shader(title, im_a, im_b, gamma):
    m = b.data.materials.new(title)
    m.cycles.emission_sampling = "NONE"
    t = m.node_tree
    t.nodes.clear()

    def node(kind, x, y, name):
        a = t.nodes.new("ShaderNode" + kind)
        a.location = x, y
        a.name = a.label = name
        return a

    def connect(s, v):
        if isinstance(v, b.types.NodeSocket):
            t.links.new(v, s)
        else:
            s.default_value = v

    def vec(op, x, y, label, *args):
        n = node("VectorMath", x, y, label)
        n.operation = op
        for j, val in enumerate(args):
            connect(n.inputs[3 if op == "SCALE" and j == 1 else j], val)
        return n.outputs[0]

    # 局部三维坐标而非窗口坐标；移动观看相机不会把纹理一起拖走。
    pos = node("TexCoord", -1900, 150, "点在本镜头扫描坐标系的位置").outputs["Object"]
    xyz = node("SeparateXYZ", -1680, -110, "提取镜头深度")
    connect(xyz.inputs[0], pos)
    lens = node("Value", -1660, -355, "记录镜头 · 毫米")
    lens.outputs[0].default_value = config["lens"]
    p = node("Math", -1440, -195, "相似三角形 · 焦距 / 纵深")
    p.operation = "DIVIDE"
    connect(p.inputs[0], lens.outputs[0])
    connect(p.inputs[1], xyz.outputs["Z"])
    xy = vec("SCALE", -1220, 80, "感光面投影", pos, p.outputs[0])
    uv = vec(
        "MULTIPLY_ADD",
        -990,
        80,
        "Film gate",
        xy,
        (-1 / 36, -config["width"] / (36 * config["height"]), 0),
        (0.5, 0.5, 0),
    )
    src = []
    for j, (im, label) in enumerate(((im_a, "低频明暗"), (im_b, "彩色残差"))):
        tex = node("TexImage", -740, 360 - 470 * j, label)
        tex.image = im
        tex.interpolation = "Closest"
        tex.extension = "EXTEND"
        tex.image_user.frame_start = 1
        tex.image_user.frame_duration = config["frames"]
        tex.image_user.frame_offset = 0
        tex.image_user.use_auto_refresh = True
        connect(tex.inputs[0], uv)
        src.append(
            vec("SCALE", -395, 300 - 405 * j, label + " · 增益", tex.outputs[0], 1.0)
        )
    color = vec("ADD", -165, 170, "重构表面颜色", src[0], src[1])
    decode = node("Group", 55, 160, "底片解码")
    decode.node_tree = gamma
    connect(decode.inputs[0], color)
    # 灰模模式可以独立检查表面起伏；默认保留原来的光照。
    e = node("Emission", 285, 150, "原片照明")
    connect(e.inputs[0], decode.outputs[0])
    # 固定视角的法线明暗与纵深衰减适合单采样检视，避免漫反射噪声。
    geo = node("NewGeometry", -1200, -820, "世界法线")
    dot = node("VectorMath", -980, -820, "侧上方检视光")
    dot.operation = "DOT_PRODUCT"
    connect(dot.inputs[0], geo.outputs["Normal"])
    connect(dot.inputs[1], (-0.48, -0.64, 0.6))
    shade = node("Math", -740, -820, "半球补光")
    shade.operation = "MULTIPLY_ADD"
    for port, value in zip(shade.inputs, (dot.outputs["Value"], 0.42, 0.54)):
        connect(port, value)
    falloff = node("MapRange", -740, -1080, "远景衰减")
    for port, value in zip(
        falloff.inputs, (xyz.outputs["Z"], -config["far"], -config["near"], 0.22, 1.0)
    ):
        connect(port, value)
    value = node("Math", -460, -820, "灰模亮度")
    value.operation = "MULTIPLY"
    connect(value.inputs[0], shade.outputs[0])
    connect(value.inputs[1], falloff.outputs[0])
    clay = node("Emission", 285, -40, "检视灰模")
    connect(clay.inputs[0], value.outputs[0])
    mix = node("MixShader", 525, 160, "表面检查 0 原色 / 1 灰模")
    mix.inputs[0].default_value = 0
    connect(mix.inputs[1], e.outputs[0])
    connect(mix.inputs[2], clay.outputs[0])
    out = node("OutputMaterial", 755, 160, "表面着色")
    connect(out.inputs[0], mix.outputs[0])
    return m


def grid(objname, idx, layer):
    path = root / "cache" / f"{idx:06d}.pc2"
    shot = config["shots"][idx - 1]
    start, end = shot["start"], shot["end"]
    with path.open("rb") as fp:
        name, version, count, _, __, n = struct.unpack("<12sii ffi", fp.read(32))
        if (
            name != b"POINTCACHE2\0"
            or version != 1
            or count != W * H
            or n != end - start + 1
            or path.stat().st_size != 32 + 12 * n * count
        ):
            raise ValueError(f"Invalid PC2: {path}")
        vertices = np.frombuffer(fp.read(count * 12), "<f4").copy()
    ids = np.arange(count, dtype=np.int32).reshape(H, W)[:-1, :-1].reshape(-1)
    faces = np.stack((ids, ids + W, ids + W + 1, ids + 1), axis=-1).reshape(-1)
    me = b.data.meshes.new(objname)
    me.vertices.add(count)
    me.vertices.foreach_set("co", vertices)
    me.loops.add(len(faces))
    me.loops.foreach_set("vertex_index", faces)
    me.polygons.add(len(ids))
    me.polygons.foreach_set("loop_start", np.arange(0, len(faces), 4, dtype=np.int32))
    me.update(calc_edges=True)
    ob = b.data.objects.new(objname, me)
    layer.objects.link(ob)
    cache = ob.modifiers.new("深度反投影 ｜ 点缓存", "MESH_CACHE")
    cache.cache_format = "PC2"
    cache.filepath = str(path)
    cache.play_mode = "CUSTOM"
    cache.time_mode = "FRAME"
    for frame, val in [(start, 0.0), (end, n - 1.0)]:
        cache.eval_frame = val
        cache.keyframe_insert(data_path="eval_frame", frame=frame)
    linear(ob)
    ob["网格用途"] = "从原片恢复的可见面，背面与遮挡区域没有观测数据。"
    ob["采样点数"] = W * H
    ob["镜头帧段"] = f"{start}—{end}"
    return ob


def graph(image, layer, index_id):
    t = b.data.node_groups.new("原生网格拆分 ｜ " + layer, "GeometryNodeTree")
    t.interface.new_socket(
        name="原始表面", in_out="INPUT", socket_type="NodeSocketGeometry"
    )
    t.interface.new_socket(
        name="所选分区", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )

    def node(typ, x, y, label):
        n = t.nodes.new(typ)
        n.name = n.label = label
        n.location = x, y
        return n

    def arg(slot, value):
        if isinstance(value, b.types.NodeSocket):
            t.links.new(value, slot)
        else:
            slot.default_value = value

    def calc(op, x, y, *vals):
        a = node("ShaderNodeMath", x, y, op)
        a.operation = op
        for s, v in zip(a.inputs, vals):
            arg(s, v)
        return a.outputs[0]

    # 面中心对齐至分区图的像素中心，黑色归入第一层。
    index = node("GeometryNodeInputIndex", -1350, 45, "原始面号").outputs[0]
    col = calc("MODULO", -1130, 65, index, NX)
    row = calc("FLOOR", -935, -145, calc("DIVIDE", -1130, -155, index, NX))
    u = calc("MULTIPLY_ADD", -710, 95, col, 1 / NX, 0.5 / NX)
    v = calc("MULTIPLY_ADD", -710, -138, row, -1 / NY, 1 - 0.5 / NY)
    uv = node("ShaderNodeCombineXYZ", -483, 95, "分区图取样")
    arg(uv.inputs[0], u)
    arg(uv.inputs[1], v)
    clock = node("GeometryNodeInputSceneTime", -744, -412, "时间轴")
    frame = clock.outputs["Frame"]
    tex = node("GeometryNodeImageTexture", -261, 133, "动态分区")
    tex.inputs["Image"].default_value = image
    tex.interpolation = "Closest"
    tex.extension = "EXTEND"
    arg(tex.inputs["Vector"], uv.outputs[0])
    arg(tex.inputs["Frame"], frame)
    rgb = node("ShaderNodeSeparateXYZ", -50, 100, "Layer mask")
    arg(rgb.inputs[0], tex.outputs[0])
    if index_id:
        test = calc("LESS_THAN", 165, 156, rgb.outputs[index_id - 1], 0.5)
    else:
        test = calc(
            "MAXIMUM",
            175,
            140,
            rgb.outputs[2],
            calc("MAXIMUM", 105, 10, rgb.outputs[0], rgb.outputs[1]),
        )
    inp = node("NodeGroupInput", 155, 396, "输入")
    out = node("NodeGroupOutput", 585, 396, "输出")
    cut = node("GeometryNodeDeleteGeometry", 374, 396, "剔除其他分区")
    cut.domain = "FACE"
    cut.mode = "ALL"
    arg(cut.inputs["Geometry"], inp.outputs[0])
    arg(cut.inputs["Selection"], test)
    arg(out.inputs[0], cut.outputs[0])
    return t


def controls(obj):
    # 只使用读取物体属性的简单驱动，关闭自动执行脚本也能调节。
    tree = obj.material_slots[0].material.node_tree
    for prop, label, port, default, high in [
        ("Light", "低频明暗 · 增益", 3, 1.0, 3.0),
        ("Detail", "彩色残差 · 增益", 3, 1.0, 3.0),
        ("Clay", "表面检查 0 原色 / 1 灰模", 0, 0.0, 1.0),
    ]:
        obj[prop] = default
        obj.id_properties_ui(prop).update(min=0.0, max=high)
        driver = tree.nodes[label].inputs[port].driver_add("default_value").driver
        var = driver.variables.new()
        var.type = "SINGLE_PROP"
        var.name = "gain"
        var.targets[0].id = obj
        var.targets[0].data_path = f'["{prop}"]'
        driver.expression = "gain"


def setup():
    b.ops.wm.read_factory_settings(use_empty=True)
    scene = b.context.scene
    scene.name = "Video Depth"
    scene.frame_start, scene.frame_end = 1, config["frames"]
    r = scene.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y = config["width"], config["height"]
    r.resolution_percentage = 100
    rate = Fraction(config["fps"])
    r.fps = round(rate)
    r.fps_base = float(r.fps / rate)
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.image_settings.compression = 8
    r.dither_intensity = 0
    r.use_sequencer = r.use_compositing = False
    r.filepath = "//render/"
    scene.view_settings.view_transform = "Standard"
    c = scene.cycles
    c.samples = c.preview_samples = 1
    c.use_denoising = c.use_preview_denoising = c.use_adaptive_sampling = False
    c.max_bounces = 0
    c.pixel_filter_type = "GAUSSIAN"
    c.filter_width = r.filter_size = 0.01
    scene.world = b.data.worlds.new("Clay preview")
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (
        0.5,
        0.5,
        0.5,
        1,
    )
    camera = b.data.cameras.new("Projection")
    camera.sensor_fit = "HORIZONTAL"
    camera.sensor_width, camera.lens = 36, config["lens"]
    camera.clip_start, camera.clip_end = config["near"] * 0.1, config["far"] * 10
    scene.camera = b.data.objects.new("Camera", camera)
    scene.collection.objects.link(scene.camera)
    # 相机与网格都旋转到 Z 向上，材质仍用物体局部坐标投影。
    scene.camera.rotation_euler.x = math.pi / 2
    return scene


def main():
    scene = setup()
    light, detail = sequence("light"), sequence("detail")
    gamma = gamma_group()
    layers = config["layers"]
    graphs = []
    if len(layers) > 1:
        masks = sequence("masks")
        graphs = [graph(masks, label, i) for i, label in enumerate(layers)]
    for i, shot in enumerate(config["shots"], 1):
        title = f"Shot {i:03d} [{shot['start']}–{shot['end']}]"
        collection = b.data.collections.new(title)
        scene.collection.children.link(collection)
        scene.timeline_markers.new(title, frame=shot["start"])
        base = grid(title, i, collection)
        base.rotation_euler.x = math.pi / 2
        # 分区共享基础网格，独立保留材质、变换、可见性和点缓存修改器。
        objects = [base] + [base.copy() for _ in layers[1:]]
        base.data.materials.append(None)
        for j, (obj, label) in enumerate(zip(objects, layers)):
            if j:
                collection.objects.link(obj)
                obj.animation_data.action = base.animation_data.action.copy()
            obj.name = f"{i:03d} · {label}"
            obj.material_slots[0].link = "OBJECT"
            obj.material_slots[0].material = surface_shader(
                obj.name, light, detail, gamma
            )
            controls(obj)
            if graphs:
                mod = obj.modifiers.new("Layer · " + label, "NODES")
                mod.node_group = graphs[j]
            visible(obj, shot["start"], shot["end"])
    scene.frame_set(1)
    for area in b.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.region_3d.view_perspective = "CAMERA"
            space.clip_end = config["far"] * 10
            space.overlay.show_overlays = False
            space.shading.type = "SOLID"
    # 首次保存后 Blender 才有相对路径基准；再次保存前统一转换依赖。
    b.context.preferences.filepaths.save_version = 0
    b.ops.wm.save_as_mainfile(filepath=str(root / "scene.blend"), compress=True)
    b.ops.file.make_paths_relative()
    b.ops.wm.save_as_mainfile(
        filepath=str(root / "scene.blend"), compress=True, relative_remap=False
    )


if __name__ == "__main__":
    main()
