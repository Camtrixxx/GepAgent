"""Reproduce the published 588-feature random forest, with bounded raster blocks.

Feature and post-processing recipes follow the release's t1_context/t1_train/
t1_post scripts (Weijie Wu, Apache-2.0). Source artifacts stay unchanged.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timezone
import json
import pickle
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from . import xuannv as release
from .xuannv import DatasetError

MODEL = "models/rf_concat_ctx_ndvi.pkl"
RECIPE = "gep-xuannv-rf-588-v1"
CONTEXT_SIZES = (5, 15, 41)


class ModelUnpickler(pickle.Unpickler):
    """Only the audited sklearn/numpy reconstruction types in this fixed artifact."""
    ALLOWED = {
        ("sklearn.ensemble._forest", "RandomForestClassifier"),
        ("sklearn.tree._classes", "DecisionTreeClassifier"),
        ("sklearn.tree._tree", "Tree"),
        ("numpy.core.multiarray", "_reconstruct"), ("numpy.core.multiarray", "scalar"),
        ("numpy", "ndarray"), ("numpy", "dtype"),
    }

    def find_class(self, module, name):
        if (module, name) not in self.ALLOWED:
            raise DatasetError("E_XUANNV_MODEL", "模型包含未登记的反序列化类型。")
        return getattr(importlib.import_module(module), name)


def load_model(assets):
    import sklearn
    if sklearn.__version__ != "1.2.0":
        raise DatasetError("E_XUANNV_ENV", "本模型需要独立环境中的scikit-learn 1.2.0，与训练版本一致。")
    with assets.file(MODEL).open("rb") as stream:
        model = ModelUnpickler(stream).load()
    if (model.__class__.__name__ != "RandomForestClassifier" or model.n_features_in_ != 588
            or len(model.estimators_) != 500 or not np.array_equal(model.classes_, np.arange(1, 7))):
        raise DatasetError("E_XUANNV_MODEL", "模型结构与发布的六类随机森林不一致。")
    model.n_jobs = 8
    return model


def cache_root(assets):
    return assets.root / ".gep_cache" / RECIPE


def _cache_array(directory, name, meta):
    p = directory / name
    if not p.is_file() or release.sha256(p) != meta["files"].get(name):
        raise DatasetError("E_XUANNV_CACHE", "推理缓存不完整或已改动，请重新准备。")
    return np.load(p, mmap_mode="r", allow_pickle=False)


def context_grids(assets, *, build=False, progress=None):
    directory = cache_root(assets) / "context"
    info = directory / "receipt.json"
    # Consume and verify original inputs even when derived arrays already exist.
    for month in release.MONTHS:
        assets.file(f"embedding/emb_f16_{month}.npy")
    valid = assets.array("embedding/valid.npy")
    if valid.shape != (6, *assets.shape) or np.any((valid != 0) & (valid != 1)):
        raise DatasetError("E_XUANNV_SCHEMA", "六个月有效像元掩膜结构不匹配。")
    if info.is_file():
        meta = json.loads(info.read_text())
        if meta.get("manifest_sha256") == release.MANIFEST_SHA256 and meta.get("recipe") == RECIPE:
            return {k: _cache_array(directory, f"ctx{k}.npy", meta) for k in CONTEXT_SIZES}
    if not build:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    v = valid.all(0).astype(np.float32)
    mu = np.zeros((64, *assets.shape), np.float32)
    for m in release.MONTHS:
        a = assets.array(f"embedding/emb_f16_{m}.npy")
        if a.shape != mu.shape or a.dtype != np.float16:
            raise DatasetError("E_XUANNV_SCHEMA", "月度embedding形状或类型不匹配。")
        # Published storage outside the validity mask may contain uninitialised
        # values. Never perform arithmetic on those locations.
        np.add(mu, a.astype(np.float32), out=mu, where=v[None] > 0)
    mu /= 6
    mu = np.where(np.isfinite(mu) & (v[None] > 0), mu, 0).astype(np.float32)
    hashes = {}
    for k in CONTEXT_SIZES:
        den = ndi.uniform_filter(v, k, mode="constant")
        temp = directory / f"ctx{k}.partial.npy"
        out = np.lib.format.open_memmap(temp, mode="w+", dtype=np.float16, shape=mu.shape)
        for c in range(64):
            out[c] = (ndi.uniform_filter(mu[c] * v, k, mode="constant") / np.maximum(den, 1e-6)).astype(np.float16)
            if progress and c % 16 == 0:
                progress("context", {"kernel": k, "channels_completed": c})
        out.flush()
        del out
        target = directory / f"ctx{k}.npy"
        temp.replace(target)
        hashes[target.name] = release.sha256(target)
    info.write_text(json.dumps({"recipe": RECIPE, "manifest_sha256": release.MANIFEST_SHA256, "files": hashes}))
    return {k: np.load(directory/f"ctx{k}.npy", mmap_mode="r", allow_pickle=False) for k in CONTEXT_SIZES}


def features(assets, window, context=None):
    r0, r1, c0, c1 = window
    h, w = r1-r0, c1-c0
    valid = assets.array("embedding/valid.npy", window).all(0)
    pieces = []
    for m in release.MONTHS:
        e = assets.array(f"embedding/emb_f16_{m}.npy", window)
        if e.shape != (64, h, w) or e.dtype != np.float16:
            raise DatasetError("E_XUANNV_SCHEMA", "月度embedding形状或类型不匹配。")
        pieces.append(e.reshape(64, -1).T.astype(np.float32))
    if context is None:
        # A 20-pixel halo gives the same 41x41 support, including grid-edge zeros.
        halo = (max(0, r0-20), min(assets.shape[0], r1+20), max(0, c0-20), min(assets.shape[1], c1+20))
        v = assets.array("embedding/valid.npy", halo).all(0).astype(np.float32)
        mu = np.zeros((64, *v.shape), np.float32)
        for m in release.MONTHS:
            np.add(mu, assets.array(f"embedding/emb_f16_{m}.npy", halo).astype(np.float32),
                   out=mu, where=v[None] > 0)
        mu /= 6
        mu = np.where(np.isfinite(mu) & (v[None] > 0), mu, 0).astype(np.float32)
        crop = (slice(r0-halo[0], r1-halo[0]), slice(c0-halo[2], c1-halo[2]))
        for k in CONTEXT_SIZES:
            den = ndi.uniform_filter(v, k, mode="constant")[crop]
            ctx = np.stack([ndi.uniform_filter(mu[c]*v, k, mode="constant")[crop] / np.maximum(den, 1e-6) for c in range(64)])
            pieces.append(ctx.astype(np.float16).astype(np.float32).reshape(64, -1).T)
    else:
        pieces.extend(context[k][:, r0:r1, c0:c1].astype(np.float32).reshape(64, -1).T for k in CONTEXT_SIZES)
    ndvi = np.stack([assets.array(f"aux/ndvi_2025{m:02d}.npy", window) for m in range(1, 13)]).astype(np.float32)
    pieces.append(np.nan_to_num(ndvi, nan=0).reshape(12, -1).T)
    x = np.concatenate(pieces, axis=1)
    if x.shape != (h*w, 588) or not np.isfinite(x[valid.ravel()]).all():
        raise DatasetError("E_XUANNV_FEATURES", "模型有效像元存在缺失或非有限特征。")
    return x, valid


def predict(assets, window, *, context=None, model=None, limit=262144):
    pixels = (window[1]-window[0])*(window[3]-window[2])
    if pixels > limit:
        raise DatasetError("E_XUANNV_LIMIT", "实时推理范围过大；请缩小范围，或使用已完成的全区复算成果。")
    if context is None:
        context = context_grids(assets)
    model = model if model is not None else load_model(assets)
    x, valid = features(assets, window, context)
    indices = np.flatnonzero(valid.ravel())
    classes = np.zeros(pixels, np.uint8)
    second = np.zeros(pixels, np.uint8)
    confidence = np.zeros(pixels, np.float32)
    for start in range(0, len(indices), 32768):
        take = indices[start:start+32768]
        probability = model.predict_proba(x[take]).astype(np.float32)
        order = np.argsort(-probability, axis=1)
        classes[take] = model.classes_[order[:, 0]]
        second[take] = model.classes_[order[:, 1]]
        confidence[take] = probability.max(1)
    return {"classes": classes.reshape(valid.shape), "second": second.reshape(valid.shape),
            "confidence": confidence.reshape(valid.shape), "valid": valid,
            "model": MODEL, "recipe": RECIPE, "feature_count": 588,
            "post_processed": False, "provenance": assets.provenance()}


def postprocess(raw, second, confidence, valid, aoi, reference):
    """Same low-confidence fallback, majority/tie rule, and MMU as t1_post.py."""
    out = raw.copy()
    low = aoi & valid & (confidence < .6)
    choose_ref = low & np.isin(reference, range(1, 7)) & ((reference == raw) | (reference == second))
    out[choose_ref] = reference[choose_ref]
    missing = aoi & ~valid & np.isin(reference, range(1, 7))
    out[missing] = reference[missing]
    unknown = aoi & (out == 0)
    if unknown.any():
        if not np.any(aoi & (out > 0)):
            raise DatasetError("E_XUANNV_EMPTY", "没有可用于填补缺测位置的有效预测。")
        nearest = ndi.distance_transform_edt(~((out > 0) & aoi), return_distances=False, return_indices=True)
        out[unknown] = out[nearest[0][unknown], nearest[1][unknown]]
    counts = np.stack([ndi.uniform_filter((out == k).astype(np.float32), 3, mode="nearest") for k in range(1, 7)])
    major = (counts.argmax(0)+1).astype(np.uint8)
    ordered = np.sort(counts, axis=0)
    ties = ordered[-1]-ordered[-2] < 1e-6
    major[ties] = out[ties]
    out = np.where(aoi, major, 0).astype(np.uint8)
    struct = np.ones((3, 3), bool)
    for _ in range(3):
        changed = 0
        for k in range(1, 7):
            labels, n = ndi.label(out == k, struct)
            if not n:
                continue
            sizes = np.bincount(labels.ravel(), minlength=n+1)
            small_ids = np.flatnonzero((sizes < 10) & (np.arange(n+1) > 0))
            if not small_ids.size:
                continue
            small = np.isin(labels, small_ids)
            ring = ndi.binary_dilation(small, struct) & ~small & aoi
            nearest_label = ndi.grey_dilation(np.where(small, labels, 0), footprint=struct)
            ring &= nearest_label > 0
            table = np.zeros((n+1, 7), np.int64)
            np.add.at(table, (nearest_label[ring], out[ring]), 1)
            table[:, 0] = table[:, k] = 0
            replacement = table.argmax(1)
            update = small & (table.max(1)[labels] > 0)
            out[update] = replacement[labels[update]].astype(np.uint8)
            changed += int(update.sum())
        if not changed:
            break
    out[~aoi] = 0
    return out, low.astype(np.uint8)


def prepare_full_grid(assets, progress=None):
    """Run the actual RF and its post-processing over the full AOI, then compare."""
    directory = cache_root(assets) / "full_grid"
    directory.mkdir(parents=True, exist_ok=True)
    context = context_grids(assets, build=True, progress=progress)
    model = load_model(assets)
    aoi = assets.array("aux/aoi.npy").astype(bool)
    valid = assets.array("embedding/valid.npy").all(0)
    raw = np.zeros(assets.shape, np.uint8)
    second = np.zeros(assets.shape, np.uint8)
    confidence = np.zeros(assets.shape, np.float32)
    for row in range(0, assets.shape[0], 32):
        end = min(row+32, assets.shape[0])
        if aoi[row:end].any():
            result = predict(assets, (row, end, 0, assets.shape[1]), context=context, model=model)
            raw[row:end] = np.where(aoi[row:end], result["classes"], 0)
            second[row:end] = np.where(aoi[row:end], result["second"], 0)
            confidence[row:end] = np.where(aoi[row:end], result["confidence"], 0)
        if progress:
            progress("classifying", {"rows_completed": end, "rows_total": assets.shape[0]})
    if progress:
        progress("postprocessing", {})
    final, low = postprocess(raw, second, confidence, valid, aoi, assets.array("aux/ref_labels.npy"))
    published = assets.array("products/final_class.npy")
    published_low = assets.array("products/low_conf.npy")
    hashes = {}
    for name, array in {"raw.npy": raw, "second.npy": second, "confidence.npy": confidence,
                        "final.npy": final, "low_conf.npy": low}.items():
        temp = directory / (name + ".tmp")
        with temp.open("wb") as stream:
            np.save(stream, array, allow_pickle=False)
        target = directory/name
        temp.replace(target)
        hashes[name] = release.sha256(target)
    report = {"recipe": RECIPE, "manifest_sha256": release.MANIFEST_SHA256,
              "generated_at": datetime.now(timezone.utc).isoformat(),
              "mode": "full_grid_rf_reproduction", "formal": False, "files": hashes,
              "classified_pixels": int((aoi & valid).sum()),
              "no_embedding_pixels": int((aoi & ~valid).sum()),
              "published_class_mismatches": int(np.count_nonzero(final != published)),
              "published_low_conf_mismatches": int(np.count_nonzero(low != published_low)),
              "area_hm2": {n: int(np.count_nonzero(aoi & (final == k)))/100
                           for k, n in enumerate(release.CLASSES, 1)},
              "provenance": assets.provenance()}
    temp = directory/"receipt.tmp"
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    temp.replace(directory/"receipt.json")
    if progress:
        progress("complete", {k: v for k, v in report.items() if k not in {"files", "provenance"}})
    return report


def full_grid_prediction(assets, window):
    directory = cache_root(assets) / "full_grid"
    path = directory/"receipt.json"
    if not path.is_file():
        raise DatasetError("E_XUANNV_PREPARE", "尚未完成全区模型重算，请运行 scripts/prepare_xuannv.py --classify。")
    meta = json.loads(path.read_text())
    if meta.get("manifest_sha256") != release.MANIFEST_SHA256 or meta.get("recipe") != RECIPE:
        raise DatasetError("E_XUANNV_CACHE", "全区重算版本不匹配。")
    r0, r1, c0, c1 = window
    return {"classes": _cache_array(directory, "final.npy", meta)[r0:r1, c0:c1],
            "confidence": _cache_array(directory, "confidence.npy", meta)[r0:r1, c0:c1],
            "valid": assets.array("aux/aoi.npy", window).astype(bool),
            "model": MODEL, "recipe": RECIPE, "feature_count": 588,
            "post_processed": True, "published_class_mismatches": meta["published_class_mismatches"],
            "cache_read": True, "generated_at": meta.get("generated_at"),
            "no_embedding_pixels_full_grid": meta["no_embedding_pixels"],
            "notice": "本次读取已完成的全区分类复算；复算时重新执行随机森林及发布者后处理。缺embedding位置按参考分类/最近有效类别填补，不是新观测。",
            "provenance": meta["provenance"]}
