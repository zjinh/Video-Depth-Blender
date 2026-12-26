"""本地推理与模型缓存。首次使用下载固定版本，验证后才加载。"""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import cv2
import numpy as np
import onnxruntime as ort

MODELS = {
    "depth": (
        "onnx-community/depth-anything-v2-small",
        "4472b7362082ad9968fee890ca0f1e5aca36b93d",
        "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c",
    ),
    "seg": (
        "Xenova/segformer-b0-finetuned-ade-512-512",
        "d3e5499fa8701ff0453ca940a8dfeae39b2f1504",
        "3e5c18a4be395f16646438d54c42377ddc202edfa33d5eced0c9506de75c44c2",
    ),
}


def load_model(name, cache, offline):
    repo, revision, expected = MODELS[name]
    target = cache / f"{name}.onnx"
    if not target.exists():
        if offline:
            raise FileNotFoundError(f"Offline model missing: {target}")
        cache.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{repo}/resolve/{revision}/onnx/model.onnx"
        print("Downloading", url, flush=True)
        with TemporaryDirectory(dir=cache) as folder:
            temp = Path(folder) / target.name
            with urlopen(url, timeout=120) as response, temp.open("wb") as out:
                while chunk := response.read(1024 * 1024):
                    out.write(chunk)
            verify(temp, expected)
            temp.replace(target)
    else:
        verify(target, expected)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    return ort.InferenceSession(
        str(target), options, providers=["CPUExecutionProvider"]
    )


def verify(path, expected):
    digest = sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f"Unexpected model checksum: {path}")


def predict(model, bgr, size):
    rgb = cv2.resize(bgr, size, interpolation=cv2.INTER_CUBIC)[:, :, ::-1]
    x = rgb.astype(np.float32) / 255
    x -= (0.485, 0.456, 0.406)
    x /= (0.229, 0.224, 0.225)
    return model.run(
        None, {"pixel_values": np.ascontiguousarray(x.transpose(2, 0, 1)[None])}
    )[0][0]


def depth_map(model, image, grid, resolution):
    h, w = image.shape[:2]
    # 维持纵横比，令长边接近指定尺寸，两个维度都是补丁宽度的整数倍。
    size = tuple(
        max(28, round(axis * resolution / max(w, h) / 14) * 14) for axis in (w, h)
    )
    d = predict(model, image, size)
    if not np.isfinite(d).all():
        raise ValueError("Non-finite depth values")
    return cv2.resize(d, grid, interpolation=cv2.INTER_AREA)


def regions(model, image, inv, classes):
    if model is None:
        return np.digitize(inv, [0.33, 0.66]).astype(np.uint8)
    logits = predict(model, image, (512, 512))
    labels = logits.argmax(axis=0)
    # 每组 ADE20K 类别独占一个颜色通道，未选中的类别留在背景层。
    ids = np.zeros_like(labels, np.uint8)
    for layer, group in enumerate(classes, 1):
        ids[np.isin(labels, group)] = layer
    return cv2.resize(ids, inv.shape[::-1], interpolation=cv2.INTER_NEAREST)
