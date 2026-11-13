"""Read pinned Xuannv products; never run remote code or admit formal evidence.

Hash verification and raster recount check artifact integrity, not model accuracy.
"""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

DATASET = "WeijieWu/xuannv_haidian_gep"
SOURCE_URL = "https://modelscope.cn/datasets/" + DATASET
MANIFEST_SHA256 = "ab9fdab328c1f17b4a883255739fd69a2ec0c224487d49f324deb73221ff9774"
MANIFEST_REVISION = "b5611f518c28bb46aacf212f6f3a180ebdc7a159"
MONTHS = ("202512", "202601", "202602", "202603", "202604", "202605")
# Root metadata is outside manifest.json's own file inventory.
ROOT_FILES = {
    ".gitattributes": {"size": 5098, "sha256": "3ccfbc961c5d7b2a8a8317e8c90570010cd37f1cb594b0ebafdd6a307559de3b",
                       "revision": "f5a28a3b44d94720037efd7aeb9c5502a9a41284"},
    "checksums.sha256": {"size": 848685, "sha256": "cfc02167b5e8a4b5a17aff3bf6ede974c6a0da3dc1ac068aaf67a7a1d597bb5b",
                         "revision": "9d5ec2d868088183784d52ed4c996c4c389cc206"},
    "README.md": {"size": 10494, "sha256": "48bdf91658a660270a2d679f8c03dee7b1c55a4a8414ac1085d34fd5a3008132",
                  "revision": "0544488db38877f7277c67c5baf399d6225574ff"},
    "manifest.json": {"size": 1030772, "sha256": MANIFEST_SHA256, "revision": MANIFEST_REVISION},
}
FILES = (
    "embedding/grid.json", "products/area_details.json", "products/numbers.json",
    "products/check600_scores_all_methods.json", "models/model_card.json",
    "products/final_class.npy", "aux/aoi.npy",
)
CLASSES = {"U": "城市绿地", "F": "森林", "O": "园地与草地", "C": "耕地",
           "W": "湿地与水域", "B": "建设用地与裸地"}
MAPPINGS = {
    "F": {"trial_keys": {"RS-3.S[森林]": "hm²", "area_km2[森林]": "km²"},
          "note": "森林面积候选；须核对时段、分类定义及方法适用范围。"},
    "U": {"trial_keys": {"RS-6.S_veg[城市绿地]": "km²"},
          "note": "仅城市绿地，不是城市生态系统总面积；其余洪水调蓄输入仍需取数。"},
    "O": {"trial_keys": {}, "note": "园地与草地混合，拆分前不能整体映成草地或农田。"},
    "C": {"trial_keys": {}, "note": "仅耕地，尚未区分水田、旱田与管理措施；不自动填农田参数。"},
    "W": {"trial_keys": {}, "note": "湿地与水域混合，须按科目区分湿地、城市水体及水库河湖等。"},
    "B": {"trial_keys": {}, "note": "建设用地与裸地混合，不能整体映成城市。"},
}


class DatasetError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@lru_cache(maxsize=1024)
def _checked_digest(path: str, fingerprint: tuple) -> str:
    # Include ctime as well as mtime: restoring a file's mtime cannot reuse a
    # previous integrity check. This cache never survives the worker process.
    return sha256(Path(path))


@lru_cache(maxsize=8)
def _artifact_index(path: str, fingerprint: tuple, expected_digest: str) -> dict:
    if _checked_digest(path, fingerprint) != expected_digest:
        raise DatasetError("E_XUANNV_INTEGRITY", "数据清单版本与已适配版本不一致。")
    meta = _json(Path(path))
    if meta.get("repo") != DATASET:
        raise DatasetError("E_XUANNV_SCHEMA", "数据集标识不匹配。")
    return {e["path"]: e for e in meta["files"]}


def artifact_index(root: Path) -> dict:
    path = _file(root.resolve(), "manifest.json", 2_000_000)
    stat = path.stat()
    return _artifact_index(str(path), (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns), MANIFEST_SHA256)


def verified_file(root: Path, name: str) -> Path:
    """Only known, pinned release artifacts; never resolve an arbitrary input path."""
    root = root.resolve()
    entry = artifact_index(root).get(name)
    if entry is None:
        raise DatasetError("E_XUANNV_FILE", "请求的文件不在已适配的数据清单中。")
    path = _file(root, name, entry["size"])
    stat = path.stat()
    if (stat.st_size != entry["size"] or _checked_digest(str(path), (
            stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)) != entry["sha256"]):
        raise DatasetError("E_XUANNV_INTEGRITY", f"{name} 文件指纹不匹配。")
    return path


def _file(root: Path, name: str, max_size: int) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise DatasetError("E_XUANNV_FILE", "成果文件必须位于配置的数据目录内。")
    if not path.is_file():
        command = "scripts/sync_xuannv.py" + ("" if name in (*FILES, "manifest.json") else " --all")
        raise DatasetError("E_XUANNV_MISSING", f"缺少 {name}；请运行 {command} 下载所需资产。")
    if path.stat().st_size > max_size:
        raise DatasetError("E_XUANNV_SCHEMA", f"{name} 超出本版本文件大小限制。")
    return path


def _invalid_constant(value):
    raise ValueError("非有限JSON数值")


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_invalid_constant)


def _number(value, *, fraction=False):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0:
        raise DatasetError("E_XUANNV_SCHEMA", "成果包含缺失、非有限或负数值。")
    if fraction and value > 1:
        raise DatasetError("E_XUANNV_SCHEMA", "质量比例必须位于0至1之间。")
    return float(value)


def read_release(root: Path) -> dict:
    """Load the verified subset; compare horizontal pixel counts to area_details."""
    import numpy as np

    root = root.resolve()
    manifest = _file(root, "manifest.json", 2_000_000)
    if sha256(manifest) != MANIFEST_SHA256:
        raise DatasetError("E_XUANNV_INTEGRITY", "数据清单版本与已适配版本不一致，须先核对新版本。")
    meta = _json(manifest)
    if meta["repo"] != DATASET:
        raise DatasetError("E_XUANNV_SCHEMA", "数据集标识不匹配。")
    index = {f["path"]: f for f in meta["files"]}
    loaded, provenance = {}, []
    for name in FILES:
        expected = index[name]
        path = _file(root, name, 10_000_000 if name.endswith(".npy") else 100_000)
        digest = sha256(path)
        if path.stat().st_size != expected["size"] or digest != expected["sha256"]:
            raise DatasetError("E_XUANNV_INTEGRITY", f"{name} 校验和或大小不匹配。")
        provenance.append({"path": name, "sha256": digest})
        loaded[name] = np.load(path, mmap_mode="r", allow_pickle=False) if name.endswith(".npy") else _json(path)

    grid, areas = loaded[FILES[0]], loaded[FILES[1]]
    image, raw_mask = loaded["products/final_class.npy"], loaded["aux/aoi.npy"]
    if (grid["crs"] != "EPSG:32650" or grid["height"] != 3072 or grid["width"] != 3072
            or grid["transform"][:2] != [10.0, 0.0] or grid["transform"][3:5] != [0.0, -10.0]
            or grid["months"] != ["202512", "202601", "202602", "202603", "202604", "202605"]
            or image.shape != (3072, 3072) or raw_mask.shape != image.shape
            or image.dtype != np.uint8 or raw_mask.dtype not in (np.uint8, np.bool_)):
        raise DatasetError("E_XUANNV_SCHEMA", "网格、时间或分类数组与已适配版本不一致。")
    if np.any((raw_mask != 0) & (raw_mask != 1)):
        raise DatasetError("E_XUANNV_SCHEMA", "区域掩膜必须为0或1。")
    # The published AOI is uint8: cast before indexing to avoid integer fancy indexing.
    mask = np.asarray(raw_mask, dtype=bool)
    counts = np.bincount(image[mask], minlength=7)
    if len(counts) != 7 or counts[0] != 0:
        raise DatasetError("E_XUANNV_SCHEMA", "有效区域含未知分类，不能当作已覆盖面积。")
    pixel_area_m2 = abs(grid["transform"][0] * grid["transform"][4])
    total_hm2 = int(mask.sum()) * pixel_area_m2 / 10000
    if not math.isclose(total_hm2, _number(areas["aoi_hm2_horizontal"]), abs_tol=1e-6):
        raise DatasetError("E_XUANNV_AREA", "区域掩膜面积与成果明细不一致。")
    for i, code in enumerate(CLASSES, 1):
        reported = _number(areas["final_hm2_horizontal"][code])
        if not math.isclose(int(counts[i]) * pixel_area_m2 / 10000, reported, abs_tol=1e-6):
            raise DatasetError("E_XUANNV_AREA", f"{code} 的像元复算面积与明细不一致。")
        if _number(areas["final_hm2_slope_corrected"][code]) < reported - 1e-6:
            raise DatasetError("E_XUANNV_AREA", "坡度改正面积小于水平面积。")
    scores = loaded["products/check600_scores_all_methods.json"]["v4_current"]
    return {"grid": grid, "areas": areas, "counts": counts.tolist(), "pixel_area_m2": pixel_area_m2,
            "total_hm2": total_hm2, "scores": scores, "files": provenance}


def parameters(root: Path, region: str, year: int, class_code: str = "") -> dict:
    """Return unreviewed candidates and their origin, with no formal-state writes."""
    if region != "海淀":
        return {"error": "E_XUANNV_REGION", "message": "当前玄女成果仅覆盖海淀区，不能用于其他地区。"}
    if isinstance(year, bool) or not isinstance(year, int) or not 1900 <= year <= 2100:
        return {"error": "E_XUANNV_YEAR", "message": "请提供有效的核算年份。"}
    if class_code and class_code not in CLASSES:
        return {"error": "E_XUANNV_CLASS", "message": "类别请选择 U/F/O/C/W/B，或留空查看全部。"}
    try:
        data = read_release(root)
        areas, scores = data["areas"], data["scores"]
        quality = {
            "area_weighted_accuracy_600": _number(scores["OA_weighted"], fraction=True),
            "clear_points_accuracy_314": _number(scores["OA_weighted_conf"], fraction=True),
            "low_confidence_fraction": _number(areas["low_conf_frac"], fraction=True),
            "pixels_without_embedding": areas["no_embedding_px"],
            "note": "发布者的AI辅助影像判读检验，非外业核查；精度不是参数误差区间。低置信像元经参考类别及后处理补充。",
        }
        rows = []
        for i, (code, name) in enumerate(CLASSES.items(), 1):
            if class_code and code != class_code:
                continue
            h = areas["final_hm2_horizontal"][code]
            basis = (f"玄女海淀已发布分类成果 {SOURCE_URL} ；影像2025-12至2026-05，NDVI特征2025年。"
                     f"{name}水平面积由{data['counts'][i]}个10米像元复算为{h:g}公顷；"
                     f"用于{year}年需明确时段近似假设，非该年实测。清单SHA256={MANIFEST_SHA256}。")
            rows.append({
                "class_code": code, "name": name, "horizontal_area_hm2": h,
                "horizontal_area_km2": h / 100,
                "slope_corrected_area_hm2": areas["final_hm2_slope_corrected"][code],
                "pixel_count": data["counts"][i], "area_basis": "horizontal",
                "area_calculation": f"{data['counts'][i]} × {data['pixel_area_m2']:g} ÷ 10000 = {h:g} 公顷",
                "mapping": MAPPINGS[code],
                "quality": {"user_accuracy": _number(scores["UA"][code], fraction=True),
                            "producer_accuracy": _number(scores["PA"][code], fraction=True)},
                "calculation_input": {"label": name + "水平面积", "value": h, "unit": "公顷",
                                      "origin": "source", "basis": basis},
            })
        return {
            "dataset": DATASET, "source_url": SOURCE_URL, "mode": "released_products",
            "formal": False, "region": region, "requested_year": year,
            "observation_period": {"start": "2025-12", "end": "2026-05", "ndvi_year": 2025},
            "same_year_measurement": False, "requires_temporal_assumption": True,
            "notice": f"这是2025-12至2026-05影像分类成果，用于{year}年须说明时段近似；仅作为未审核试算依据。",
            "areas": rows, "aoi_horizontal_hm2": data["total_hm2"], "quality": quality,
            "excluded": ["不把缺少的灌丛类别补零", "坡度改正面积不替代水平面积",
                         "C、LS分类均值不直接代入逐栅格标准模型", "土壤保持占位参数与Qtot不作为有效核算结果"],
            "capabilities": {"released_area_reading": True, "raster_area_recount": True,
                             "new_model_inference": False, "polygon_query": False, "formal_admission": False},
            "provenance": {"manifest_sha256": MANIFEST_SHA256, "files": data["files"]},
        }
    except DatasetError as exc:
        return {"error": exc.code, "message": str(exc)}
    except (KeyError, TypeError, ValueError, OSError):
        return {"error": "E_XUANNV_SCHEMA", "message": "成果结构不符合已适配版本，请重新校验文件。"}
