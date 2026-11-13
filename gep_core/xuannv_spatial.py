"""Spatial operations on the pinned release, in the isolated raster/ML environment.

Every area is a count of pixel centres inside the geometry and dataset AOI.
Mixed classes remain mixed; no-data is never silently counted as zero.
"""
from __future__ import annotations

import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from affine import Affine
from pyproj import Transformer
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import Window
from shapely.geometry import box, mapping, shape
from shapely.ops import transform as transform_geometry

from . import xuannv as release
from .xuannv import DatasetError

LAYERS = {
    "fvc": "products/fvc_erosivity_weighted_2025_10m.tif",
    "c_exp": "products/C_exp_annual_10m.tif",
    "c_log": "products/C_log_annual_10m.tif",
    "ls": "products/LS_cop30_10m.tif",
}


class Assets:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.used = {}
        self.grid = json.loads(self.file("embedding/grid.json").read_text())
        self.shape = (self.grid["height"], self.grid["width"])
        self.transform = Affine(*self.grid["transform"][:6])
        if (self.shape != (3072, 3072) or self.grid["crs"] != "EPSG:32650"
                or tuple(self.grid["months"]) != release.MONTHS
                or self.transform.a != 10 or self.transform.e != -10
                or self.transform.b or self.transform.d):
            raise DatasetError("E_XUANNV_SCHEMA", "网格与已适配版本不一致。")

    def file(self, name):
        path = release.verified_file(self.root, name)
        if name not in self.used:
            # Reuse the authenticated manifest digest, already checked above.
            self.used[name] = release.artifact_index(self.root)[name]["sha256"]
        return path

    def array(self, name, window=None):
        a = np.load(self.file(name), mmap_mode="r", allow_pickle=False)
        if a.shape[-2:] != self.shape or a.dtype.kind not in "buif":
            raise DatasetError("E_XUANNV_SCHEMA", f"{name} 数组网格或类型不匹配。")
        if window is None:
            return a
        r0, r1, c0, c1 = window
        return a[..., r0:r1, c0:c1]

    def raster(self, name, window):
        r0, r1, c0, c1 = window
        with rasterio.open(self.file(name)) as src:
            if (src.shape != self.shape or src.crs != self.grid["crs"]
                    or not src.transform.almost_equals(self.transform)):
                raise DatasetError("E_XUANNV_GRID", f"{name} 的坐标或分辨率不匹配。")
            a = src.read(window=Window(c0, r0, c1-c0, r1-r0), masked=True).astype(np.float64)
            return np.asarray(a.filled(np.nan))

    def provenance(self):
        return {"manifest_sha256": release.MANIFEST_SHA256,
                "files": [{"path": k, "sha256": v} for k, v in sorted(self.used.items())]}


def selection(assets, geometry=None):
    """WGS84 bbox/GeoJSON polygon; centre inclusion, with explicit AOI coverage."""
    h, w = assets.shape
    if geometry is None:
        win = (0, h, 0, w)
        selected = np.ones((h, w), bool)
        requested_area = None
        clipped_grid = False
        normalized = None
    else:
        try:
            if len(json.dumps(geometry)) > 100_000:
                raise ValueError("geometry too large")
            if isinstance(geometry, list):
                if (len(geometry) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) for v in geometry)
                        or not -180 <= geometry[0] < geometry[2] <= 180
                        or not -90 <= geometry[1] < geometry[3] <= 90):
                    raise ValueError("invalid bbox")
                geom = box(*geometry)
            else:
                if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
                    raise ValueError("polygon required")
                geom = shape(geometry)
            if geom.is_empty or not geom.is_valid or geom.area <= 0:
                raise ValueError("invalid polygon")
            west, south, east, north = geom.bounds
            if not all(math.isfinite(v) for v in geom.bounds) or not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise ValueError("WGS84 required")
            # Reject distant geometries before projection to avoid wraparound.
            if west < 115 or east > 118 or south < 39 or north > 42:
                raise DatasetError("E_XUANNV_EXTENT", "范围不在海淀数据附近；请检查经纬度与坐标系。")
            projected = transform_geometry(Transformer.from_crs("EPSG:4326", assets.grid["crs"], always_xy=True).transform, geom)
            x0, y0, x1, y1 = projected.bounds
            inv = ~assets.transform
            c0, r0 = inv * (x0, y1)
            c1, r1 = inv * (x1, y0)
            bounds = (math.floor(r0), math.ceil(r1), math.floor(c0), math.ceil(c1))
            win = (max(0, bounds[0]), min(h, bounds[1]), max(0, bounds[2]), min(w, bounds[3]))
            if win[0] >= win[1] or win[2] >= win[3]:
                raise DatasetError("E_XUANNV_EXTENT", "所选范围与玄女海淀网格没有交集。")
            clipped_grid = win != bounds
            transform = assets.transform * Affine.translation(win[2], win[0])
            selected = geometry_mask([mapping(projected)], (win[1]-win[0], win[3]-win[2]), transform,
                                     all_touched=False, invert=True)
            requested_area = float(projected.area)
            normalized = mapping(geom)
        except DatasetError:
            raise
        except (TypeError, ValueError, KeyError, OverflowError):
            raise DatasetError("E_XUANNV_GEOMETRY", "请提供WGS84经纬度范围或有效的GeoJSON多边形，不能使用自交边界。") from None
    raw = assets.array("aux/aoi.npy", win)
    if np.any((raw != 0) & (raw != 1)):
        raise DatasetError("E_XUANNV_SCHEMA", "区域掩膜必须为0或1。")
    mask = selected & raw.astype(bool)
    count = int(mask.sum())
    if not count:
        raise DatasetError("E_XUANNV_EMPTY", "所选范围没有海淀有效像元；很小的地块可能小于10米分辨率。")
    selected_count = int(selected.sum())
    info = {"geometry": normalized, "window": list(win), "pixel_rule": "10米网格像元中心落入边界",
            "selected_grid_pixels": selected_count, "covered_pixels": count,
            "outside_aoi_pixels": selected_count-count, "clipped_by_grid": clipped_grid,
            "requested_geometry_area_m2": requested_area, "covered_horizontal_area_hm2": count/100,
            "scope": "海淀全区" if geometry is None else "用户指定范围与海淀数据覆盖区的交集",
            "notice": "按像元中心计面积；边界像元存在10米分辨率误差。范围外或无数据部分不按零值核算。"}
    return win, mask, info


def describe(values, mask):
    a = np.asarray(values)[mask]
    good = np.isfinite(a)
    valid = a[good]
    return {"valid_pixels": int(good.sum()), "missing_pixels": int((~good).sum()),
            "mean": float(valid.mean(dtype=np.float64)) if valid.size else None,
            "min": float(valid.min()) if valid.size else None,
            "max": float(valid.max()) if valid.size else None}


def spatial_parameters(root, year, geometry=None, class_code="", *, predicted=None):
    base = release.parameters(Path(root), "海淀", year, class_code)
    if base.get("error"):
        return base
    quality_scope = "发布版全区的检验统计，不代表当前地块或本次未经后处理预测的精度。"
    base["quality"]["scope"] = quality_scope
    for row in base["areas"]:
        row["quality"]["scope"] = quality_scope
    assets = Assets(root)
    win, mask, coverage = selection(assets, geometry)
    classes = assets.array("products/final_class.npy", win)
    if predicted is not None:
        classes = predicted["classes"]
        # Raw inference has unknown pixels where any month's embedding is missing.
        mask = mask & predicted["valid"]
        base["mode"] = "rf_inference"
        base["published_product_quality"] = base.pop("quality")
        for row in base["areas"]:
            row["published_product_quality"] = row.pop("quality")
        if not mask.any():
            raise DatasetError("E_XUANNV_EMPTY", "所选范围没有可用于模型推理的有效embedding像元。")
    if classes.shape != mask.shape or np.any(~np.isin(classes[mask], range(1, 7))):
        raise DatasetError("E_XUANNV_SCHEMA", "有效范围内存在未知地物类型。")
    layers = {key: assets.raster(name, win)[0] for key, name in LAYERS.items()}
    slope = np.asarray(assets.array("aux/slope_cop30_bil10m.npy", win), dtype=np.float64)
    if np.any((slope[mask] < 0) | (slope[mask] > 90)):
        raise DatasetError("E_XUANNV_SCHEMA", "坡度值超出0至90度。")
    secant = 1 / np.cos(np.radians(np.minimum(slope, 45)))
    low = assets.array("products/low_conf.npy", win).astype(bool) if predicted is None else predicted["confidence"] < .6
    if predicted is not None and predicted.get("post_processed"):
        embedding_valid = assets.array("embedding/valid.npy", win).all(0)
        low &= embedding_valid
    selection_id = hashlib.sha256(json.dumps(coverage, sort_keys=True).encode()).hexdigest()[:16]
    for row in base["areas"]:
        index = list(release.CLASSES).index(row["class_code"]) + 1
        selected = mask & (classes == index)
        n = int(selected.sum())
        area = n / 100
        row.update({"pixel_count": n, "horizontal_area_hm2": area, "horizontal_area_km2": area/100,
                    "slope_corrected_area_hm2": float(np.sum(secant[selected], dtype=np.float64)/100) if np.isfinite(secant[selected]).all() else None,
                    "slope_missing_pixels": int(np.count_nonzero(selected & ~np.isfinite(slope))),
                    "area_calculation": f"{n} × 100 ÷ 10000 = {area:g} 公顷",
                    "layers": {k: describe(v, selected) for k, v in layers.items()},
                    "low_confidence_pixels": int(np.count_nonzero(selected & low))})
        mode_label = "已发布分类" if predicted is None else (
            "随机森林全区重算及后处理" if predicted.get("post_processed") else "本次随机森林重新预测（尚未后处理）")
        row["calculation_input"].update(value=area, basis=(
            f"玄女海淀{mode_label} {release.SOURCE_URL} ；{coverage['scope']}，范围记录{selection_id}；"
            f"影像2025-12至2026-05，用于{year}年需时间近似，非该年实测。"
            f"{n}个10米像元×100÷10000={area:g}公顷；清单SHA256={release.MANIFEST_SHA256}。"))
    combined_files = {e["path"]: e for e in [*base["provenance"]["files"], *assets.provenance()["files"]]}
    base.update({"coverage": coverage, "selection_id": selection_id,
                 "aoi_horizontal_hm2": int(mask.sum())/100,
                 "layers_notice": "FVC、C、LS为发布的栅格参数；类别均值只作描述。土壤保持须逐像元相乘后求和，不能将均值相乘。",
                 "provenance": {"manifest_sha256": release.MANIFEST_SHA256, "files": list(combined_files.values())}})
    base["capabilities"].update(polygon_query=True, new_model_inference=predicted is not None)
    if predicted is not None:
        base["inference"] = {k: v for k, v in predicted.items() if k not in {"classes", "valid", "confidence", "second"}}
        base["inference"]["unclassified_pixels"] = coverage["covered_pixels"]-int(mask.sum())
        base["inference"]["filled_without_embedding_pixels"] = (
            int(np.count_nonzero(mask & ~embedding_valid)) if predicted.get("post_processed") else 0)
    return base


def soil_retention(root, year, geometry, erosivity, erodibility, class_codes=("U", "F", "O", "C")):
    """Explicit R/K scenarios; published log-C and LS per pixel, no default R/K/P.

    This is not formal DB11 admission: the published C/LS derivation and time
    alignment still require review. GB/DB11 soil-conservation formulas omit P.
    """
    for item, unit in [(erosivity, "MJ·mm/(hm²·h·a)"), (erodibility, "t·hm²·h/(hm²·MJ·mm)")]:
        if (not isinstance(item, dict) or item.get("origin") not in ("source", "user", "assumption")
                or not isinstance(item.get("basis"), str) or not 0 < len(item["basis"].strip()) <= 2000
                or item.get("unit") != unit or type(item.get("value")) not in (int, float)
                or not 0 < item["value"] <= 1e100):
            raise DatasetError("E_XUANNV_INPUT", "降雨侵蚀力和土壤可蚀性均须提供正值、准确单位及来源/假设依据，不能使用隐含占位值。")
    if (not isinstance(class_codes, (list, tuple)) or not class_codes
            or any(c not in ("U", "F", "O", "C") for c in class_codes) or len(set(class_codes)) != len(class_codes)):
        raise DatasetError("E_XUANNV_CLASS", "本次土壤保持试算仅支持城市绿地、森林、园地草地和耕地，且类别不能重复。")
    assets = Assets(root)
    win, mask, coverage = selection(assets, geometry)
    cls = assets.array("products/final_class.npy", win)
    c = assets.raster(LAYERS["c_log"], win)[0]
    ls = assets.raster(LAYERS["ls"], win)[0]
    eligible = mask & np.isin(cls, [list(release.CLASSES).index(k)+1 for k in class_codes])
    good = eligible & np.isfinite(c) & np.isfinite(ls) & (c >= 0) & (c <= 1) & (ls >= 0)
    if np.any(eligible & ~good):
        raise DatasetError("E_XUANNV_NODATA", "所选土壤保持范围存在缺失或越界的C/LS像元，不能按零填补后给出完整结果。")
    if not np.any(good):
        raise DatasetError("E_XUANNV_EMPTY", "所选范围没有可用于土壤保持试算的植被像元。")
    factor = ls[good] * (1-c[good]) * .01
    combined = float(np.sum(factor, dtype=np.float64))
    r, k = erosivity["value"], erodibility["value"]
    amount = r*k*combined
    if not math.isfinite(amount):
        raise DatasetError("E_XUANNV_INPUT", "输入导致结果超出有限数值范围。")
    trace = [f"逐像元：坡长坡度因子 ×（1 − 覆盖因子）× 0.01公顷，再汇总{int(good.sum())}个像元 = {combined:.12g}",
             f"土壤保持量：{r:g} × {k:g} × {combined:.12g} = {amount:.12g} 吨/年"]
    from .calculator import calculate
    calculation = calculate({
        "rain": {**erosivity, "label": "降雨侵蚀力"}, "soil": {**erodibility, "label": "土壤可蚀性"},
        "raster_sum": {"value": combined, "label": "逐像元汇总的地形覆盖量", "unit": "公顷",
                       "origin": "source", "basis": f"{trace[0]}；{release.SOURCE_URL} ；清单SHA256={release.MANIFEST_SHA256}。"}},
        [{"name": "retained", "label": "所选植被范围的土壤保持量", "expression": "rain*soil*raster_sum", "unit": "吨/年"}],
        "逐像元汇总土壤保持情景", f"{coverage['scope']}，{year}年近似；分类影像2025-12至2026-05，C栅格为2025年参考数据；R/K均一情景，未审核。")
    if calculation.get("error"):
        raise DatasetError("E_XUANNV_INPUT", calculation["message"])
    positions = np.flatnonzero(good)
    samples = []
    for index in np.linspace(0, len(positions)-1, min(3, len(positions)), dtype=int):
        row, col = np.unravel_index(positions[index], good.shape)
        samples.append({"row": int(row+win[0]), "col": int(col+win[2]), "area_hm2": .01,
                        "cover_factor": float(c[row,col]), "terrain_factor": float(ls[row,col]),
                        "soil_retention_t_per_year": float(r*k*ls[row,col]*(1-c[row,col])*.01)})
    return {"mode": "raster_soil_estimate", "formal": False, "requested_year": year,
            "source_url": release.SOURCE_URL, "coverage": coverage, "classes": list(class_codes),
            "inputs": {"erosivity": erosivity, "erodibility": erodibility},
            "result": {"value": amount, "unit": "吨/年", "label": "所选植被范围的土壤保持量"},
            "pixel_count": int(good.sum()), "raster_factor_sum_hm2": combined,
            "formula": "sum(R * K * LS_i * (1 - C_i) * pixel_area_hm2)",
            "trace_text": "\n".join(trace), "provenance": assets.provenance(),
            "calculation": calculation,
            "pixel_examples": samples,
            "pixel_examples_notice": f"仅展示{len(samples)}个网格的计算示例；总量逐一汇总全部{int(good.sum())}个有效网格，不以示例外推。",
            "notice": f"未审核情景估算；R/K视为所选范围均一值。使用发布的2025年降雨加权对数C和LS栅格，分类时段2025-12至2026-05，近似用于{year}年。不是完整土壤保持价值，不使用占位R/K或额外P因子。"}


def similar_places(assets, points, geometry=None, *, months=None, top_k=10, spacing_m=100):
    """Average monthly cosine similarity, with valid reference points and spatial separation."""
    months = list(release.MONTHS) if months is None else months
    if (not isinstance(months, list) or not months or any(m not in release.MONTHS for m in months)
            or len(set(months)) != len(months)):
        raise DatasetError("E_XUANNV_MONTH", "月份必须来自2025-12至2026-05，且不能重复。")
    if not isinstance(points, list) or not 1 <= len(points) <= 16:
        raise DatasetError("E_XUANNV_POINTS", "请提供1至16个WGS84经纬度参考点。")
    if type(top_k) is not int or not 1 <= top_k <= 30 or type(spacing_m) not in (int, float) or not 10 <= spacing_m <= 5000:
        raise DatasetError("E_XUANNV_INPUT", "返回点数须为1至30，间距须为10至5000米。")
    forward = Transformer.from_crs("EPSG:4326", assets.grid["crs"], always_xy=True)
    backward = Transformer.from_crs(assets.grid["crs"], "EPSG:4326", always_xy=True)
    rows, cols = [], []
    for p in points:
        if (not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
                or not 115 <= p[0] <= 118 or not 39 <= p[1] <= 42):
            raise DatasetError("E_XUANNV_POINTS", "参考点必须是海淀附近的WGS84经纬度。")
        x, y = forward.transform(*p)
        c, r = ~assets.transform * (x, y)
        row, col = math.floor(r), math.floor(c)
        if not 0 <= row < assets.shape[0] or not 0 <= col < assets.shape[1]:
            raise DatasetError("E_XUANNV_POINTS", "参考点超出玄女网格。")
        rows.append(row); cols.append(col)
    months_idx = [release.MONTHS.index(m) for m in months]
    valid = assets.array("embedding/valid.npy")[months_idx].all(0)
    aoi = assets.array("aux/aoi.npy").astype(bool)
    if not np.all(valid[rows, cols] & aoi[rows, cols]):
        raise DatasetError("E_XUANNV_POINTS", "参考点存在缺测embedding或不在海淀覆盖区内。")
    vectors = []
    for m in months:
        e = assets.array(f"embedding/emb_f16_{m}.npy")
        q = e[:, rows, cols].T.astype(np.float32).mean(0)
        norm = np.linalg.norm(q)
        if not np.isfinite(q).all() or norm <= 1e-8:
            raise DatasetError("E_XUANNV_POINTS", "参考点不能形成有效的相似度向量。")
        vectors.append(q/norm)
    win, mask, coverage = selection(assets, geometry)
    r0, r1, c0, c1 = win
    score = np.zeros(mask.shape, np.float32)
    # One contiguous conversion per month avoids reopening strided memmaps for
    # every raster strip. Peak data memory is one float32 month (2.4 GB at most),
    # while the arithmetic still uses bounded strips and exact cosine norms.
    for m, q in zip(months, vectors):
        source = assets.array(f"embedding/emb_f16_{m}.npy", win)
        if source.size < 8_000_000:
            monthly = source.astype(np.float32)
        else:
            # NumPy's half-to-float conversion is CPU bound. Copy disjoint
            # channel groups with at most eight threads, without extra buffers.
            monthly = np.empty(source.shape, np.float32)
            def copy_channels(start):
                np.copyto(monthly[start:start+8], source[start:start+8])
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(copy_channels, range(0, source.shape[0], 8)))
        with np.errstate(invalid="ignore", over="ignore"):
            for row in range(0, r1-r0, 128):
                tile = monthly[:, row:row+128]
                norm = np.sqrt(np.einsum("chw,chw->hw", tile, tile))
                score[row:row+128] += np.einsum("chw,c->hw", tile, q)/np.maximum(norm, 1e-8)
        del monthly
    score /= len(months)
    score[~mask | ~valid[r0:r1, c0:c1]] = np.nan
    search = np.where(np.isfinite(score), score, -np.inf)
    # Self-matches and immediately adjacent pixels do not constitute another place.
    yy, xx = np.ogrid[r0:r1, c0:c1]
    radius = spacing_m/10
    for r, c in zip(rows, cols):
        search[(yy-r)**2+(xx-c)**2 < radius**2] = -np.inf
    hits = []
    cls = assets.array("products/final_class.npy")
    for _ in range(top_k):
        best = int(np.argmax(search))
        rr, cc = np.unravel_index(best, search.shape)
        if not np.isfinite(search[rr, cc]):
            break
        r, c = int(rr+r0), int(cc+c0)
        x, y = assets.transform * (c+.5, r+.5)
        lon, lat = backward.transform(x, y)
        code = list(release.CLASSES)[int(cls[r, c])-1]
        hits.append({"longitude": lon, "latitude": lat, "row": r, "col": c,
                     "cosine_similarity": float(np.clip(score[rr, cc], -1, 1)),
                     "published_class": release.CLASSES[code]})
        search[(yy-r)**2+(xx-c)**2 < radius**2] = -np.inf
    return {"mode": "embedding_similarity", "formal": False, "source_url": release.SOURCE_URL,
            "reference_points": points, "months": months, "spacing_m": spacing_m, "matches": hits,
            "coverage": coverage, "provenance": assets.provenance(),
            "notice": "相似度是embedding向量的余弦相似度，不是分类准确率，也不是正式反演准入的证明。"}, score


PALETTE = np.array([[245, 247, 243], [126, 178, 127], [45, 102, 71], [191, 205, 128],
                    [222, 191, 108], [100, 161, 198], [175, 169, 163]], np.uint8)


def save_preview(array, directory, *, continuous=False, markers=()):
    from PIL import Image, ImageDraw, ImageFont
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if continuous:
        finite = np.isfinite(array)
        lo, hi = (float(np.nanmin(array)), float(np.nanmax(array))) if finite.any() else (0, 1)
        t = np.nan_to_num((array-lo)/max(hi-lo, 1e-8)).clip(0, 1)
        light, dark = np.array([232, 241, 225]), np.array([45, 102, 71])
        rgb = (light[None, None]*(1-t[..., None])+dark[None, None]*t[..., None]).astype(np.uint8)
        rgb[~finite] = PALETTE[0]
    else:
        if np.any((array < 0) | (array > 6)):
            raise DatasetError("E_XUANNV_SCHEMA", "分类预览含未知类别。")
        rgb = PALETTE[array.astype(np.uint8)]
    image = Image.fromarray(rgb)
    image.thumbnail((1024, 1024), Image.Resampling.NEAREST)
    if markers:
        draw, font = ImageDraw.Draw(image), ImageFont.load_default(size=16)
        placed = []
        for index, (row, col) in enumerate(markers, 1):
            x, y = (col+.5)/array.shape[1]*image.width, (row+.5)/array.shape[0]*image.height
            # Displace labels, not coordinates, so nearby hits remain legible.
            candidates = [(x+radius*math.cos(angle), y+radius*math.sin(angle))
                          for radius in (0, 30, 60, 90, 120) for angle in np.arange(8)*math.pi/4]
            px, py = next(((xx,yy) for xx,yy in candidates
                           if 13 <= xx <= image.width-13 and 13 <= yy <= image.height-13
                           and all((xx-a)**2+(yy-b)**2 >= 28**2 for a,b in placed)), (x,y))
            placed.append((px,py))
            draw.line((x,y,px,py), fill="#2d6647", width=2)
            draw.ellipse((x-3,y-3,x+3,y+3), fill="#2d6647")
            draw.ellipse((px-12,py-12,px+12,py+12), fill="#ffffff", outline="#2d6647", width=2)
            draw.text((px,py), str(index), fill="#2d6647", font=font, anchor="mm")
    image.save(directory/"map.png")
    return {"file": "map.png", "width": image.width, "height": image.height,
            "alt": "玄女相似度分布，数字对应候选位置列表" if continuous else "玄女地表分类图",
            "legend": [{"name": f"较低相似度 {lo:.3f}", "color": "#e8f1e1"},
                       {"name": f"较高相似度 {hi:.3f}", "color": "#2d6647"}] if continuous else [{"name": release.CLASSES[c], "color": "#"+bytes(PALETTE[i]).hex()}
                                             for i, c in enumerate(release.CLASSES, 1)]}
