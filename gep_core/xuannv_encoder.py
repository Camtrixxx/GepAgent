"""Pinned encoder preparation and real imagery inference, for offline verification.

The live workbench consumes the resulting embedding/classification assets. Model
preparation stays in the isolated worker environment, not in the web process.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tarfile
import uuid

from . import xuannv as release
from .xuannv import DatasetError

PACKAGE = "embedding_model/code/xuannv_embedding"
ARTIFACT = "embedding_model/artifacts/haidian-embedding-v1"
CHECKPOINT = ARTIFACT + "/checkpoints/haidian_embedding_v1_p10c_epoch800.pt"
TRAINING = ARTIFACT + "/training_data/haidian_embedding_v1_p10c_filtered_training_data_202512_202605.tar.zst"
EMBEDDINGS = ARTIFACT + "/embeddings/haidian_202512_202605_p10c_epoch800.tar.gz"
RECIPE = "gep-xuannv-encoder-v1"
SOURCE_ORDER = ("s2", "s1", "landsat", "highres_optical", "highres_sar")


def write_encoder_config(path, document):
    """Preserve sensor positions: fusion embeddings are indexed by source order."""
    import yaml
    path = Path(path)
    path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False))


def safe_extract(archive, destination, *, max_files=65000, max_bytes=20_000_000_000, progress=None):
    """Extract regular files only, into a new directory; reject links and escapes."""
    archive, destination = Path(archive), Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    root = destination.resolve()
    files, size = {}, 0
    try:
        with ExitStack() as stack:
            stream = stack.enter_context(archive.open("rb"))
            if archive.name.endswith(".zst"):
                import zstandard
                stream = stack.enter_context(zstandard.ZstdDecompressor().stream_reader(stream))
                mode = "r|"
            else:
                mode = "r|*"
            tar = stack.enter_context(tarfile.open(fileobj=stream, mode=mode))
            for member in tar:
                name = Path(member.name)
                target = root/name
                if name.is_absolute() or ".." in name.parts or not target.resolve().is_relative_to(root):
                    raise DatasetError("E_XUANNV_ARCHIVE", "压缩包含越界路径。")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile() or name.as_posix() in files or member.size < 0:
                    raise DatasetError("E_XUANNV_ARCHIVE", "压缩包含链接、重复文件或不支持的成员。")
                size += member.size
                if len(files) >= max_files or size > max_bytes:
                    raise DatasetError("E_XUANNV_ARCHIVE", "压缩包超出已适配的文件数或大小。")
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                digest, copied = hashlib.sha256(), 0
                with target.open("xb") as out:
                    while chunk := source.read(1024*1024):
                        out.write(chunk)
                        digest.update(chunk)
                        copied += len(chunk)
                if copied != member.size:
                    raise DatasetError("E_XUANNV_ARCHIVE", "压缩包成员不完整。")
                files[name.as_posix()] = digest.hexdigest()
                if progress and len(files) % 1000 == 0:
                    progress("extract", {"archive": archive.name, "files": len(files), "bytes": size})
        return {"files": files, "bytes": size}
    except BaseException:
        shutil.rmtree(destination)
        raise


def extracted(assets, name, *, progress=None):
    archive = assets.file(name)
    digest = release.artifact_index(assets.root)[name]["sha256"]
    destination = assets.root/".gep_cache"/RECIPE/digest[:16]
    receipt = destination/"extraction.json"
    if receipt.is_file():
        meta = json.loads(receipt.read_text())
        if meta.get("archive_sha256") == digest:
            # The receipt is an index, not proof that local extracted inputs remain intact.
            for member, expected in meta["files"].items():
                path = (destination/member).resolve()
                if (not path.is_relative_to(destination.resolve()) or not path.is_file()
                        or release.sha256(path) != expected):
                    raise DatasetError("E_XUANNV_INTEGRITY", "解压后的输入已缺失或改动，请重新准备该缓存。")
            return destination
    if destination.exists():
        raise DatasetError("E_XUANNV_CACHE", "存在不完整解压目录，请移走该缓存后重新准备。")
    temporary = destination.with_name(destination.name+"-"+uuid.uuid4().hex[:8])
    meta = safe_extract(archive, temporary, progress=progress)
    meta.update(archive_sha256=digest, archive=name, manifest_sha256=release.MANIFEST_SHA256)
    (temporary/"extraction.json").write_text(json.dumps(meta, ensure_ascii=False))
    temporary.rename(destination)
    return destination


def encoder(assets, config_path=None):
    """Verify all imported release code before loading its strictly registered weights."""
    import torch
    if not torch.__version__.startswith("2.6."):
        raise DatasetError("E_XUANNV_ENV", "已适配编码器需要PyTorch 2.6。")
    for name in release.artifact_index(assets.root):
        if name.startswith(PACKAGE+"/src/") or name == PACKAGE+"/configs/production/haidian_p10c_v1.yaml":
            assets.file(name)
    source = assets.root/PACKAGE/"src"
    sys.path.insert(0, str(source))
    from xuannv_embedding.config import Config
    from xuannv_embedding.models.model import AEFModel
    from xuannv_embedding.training.compatibility import load_compatible_checkpoint
    config = Config.from_yaml(config_path or assets.root/PACKAGE/"configs/production/haidian_p10c_v1.yaml")
    if tuple(config.model.sensor_channels) != SOURCE_ORDER:
        raise DatasetError("E_XUANNV_SCHEMA", "编码器数据源顺序与固定生产权重不一致，不能加载位置相关的模态参数。")
    model = AEFModel(sensor_channels=config.model.sensor_channels, embed_dim=config.model.embed_dim,
                     target_heads=config.model.decoder_specs, stem_dim=config.model.stem_dim,
                     stp=asdict(config.model.stp), num_months=config.model.num_months,
                     ref_year=config.model.ref_year, ref_month=config.model.ref_month,
                     gradient_checkpointing=False, source_roles=config.model.source_roles)
    report = load_compatible_checkpoint(assets.file(CHECKPOINT), model, profile="haidian_p10c_v1")
    return config, model, asdict(report)


def verify_encoder(assets, *, count=3, device="cuda:0", progress=None):
    """Run real archived observations through the encoder; save evidence per patch."""
    import numpy as np
    import torch
    import yaml
    if type(count) is not int or not 1 <= count <= 320:
        raise DatasetError("E_XUANNV_INPUT", "编码器测试样本数须在1至320之间。")
    training = extracted(assets, TRAINING, progress=progress)
    reference = extracted(assets, EMBEDDINGS, progress=progress)
    manifests = list(training.rglob("manifest_p6a_202512_202605_pixelmask_clean_osm_landcover.json"))
    if len(manifests) != 1:
        raise DatasetError("E_XUANNV_SCHEMA", "训练包缺少唯一的生产输入清单。")
    manifest = manifests[0]
    data_root = manifest.parent.parent.parent
    work = assets.root/".gep_cache"/RECIPE/"verification"
    work.mkdir(parents=True, exist_ok=True)
    (work/"receipt.json").unlink(missing_ok=True)
    raw = yaml.safe_load(assets.file(PACKAGE+"/configs/production/haidian_p10c_v1.yaml").read_text())

    def relocate(value):
        if isinstance(value, dict):
            return {k: relocate(v) for k, v in value.items()}
        if isinstance(value, list):
            return [relocate(v) for v in value]
        if isinstance(value, str) and value.startswith("/data/xuannv_embedding/"):
            return str(data_root/value.removeprefix("/data/xuannv_embedding/"))
        return value
    raw = relocate(raw)
    raw["paths"]["data_root"] = str(data_root)
    raw["data"]["datasets"][0]["manifest_path"] = str(manifest)
    # Legacy physical high-resolution names map to canonical input slots. Copy
    # statistics into derived cache without changing the published archive.
    stats = work/"statistics"
    stats.mkdir(exist_ok=True)
    for canonical in raw["model"]["input_sources"]:
        candidates = list(training.rglob(canonical+"_stats.json"))
        if not candidates:
            candidates = list(training.rglob(canonical+"_haidian_stats.json"))
        if len(candidates) != 1:
            raise DatasetError("E_XUANNV_SCHEMA", f"缺少唯一的{canonical}归一化统计量。")
        shutil.copyfile(candidates[0], stats/(canonical+"_stats.json"))
    raw["data"]["datasets"][0]["statistics_dir"] = str(stats)
    config_path = work/"config.yaml"
    write_encoder_config(config_path, raw)
    config, model, compatibility = encoder(assets, config_path)
    from xuannv_embedding.data.raster_dataset import RegionRasterDataset, collate_region_batch
    from xuannv_embedding.export.validation import model_input_evidence
    dataset = RegionRasterDataset(config, config.data.datasets[0])
    indices = np.linspace(0, len(dataset)-1, count, dtype=int).tolist()
    model.to(device).eval()
    torch.set_num_threads(8)
    torch.backends.cuda.matmul.allow_tf32 = False
    results = []
    with torch.inference_mode():
        for index in indices:
            batch = collate_region_batch([dataset[index]])
            patch_id = batch["patch_ids"][0]
            if not re.fullmatch(r"patch_\d{6}", patch_id):
                raise DatasetError("E_XUANNV_SCHEMA", "输入patch标识不符合固定数据版本。")
            digest, inputs = model_input_evidence(batch)
            move = lambda key: {k: v.to(device) for k, v in batch[key].items()}
            output = model(move("source_frames"), move("source_masks"), batch["timestamps"].to(device),
                           move("highres_frames"), move("highres_masks"))
            array = output.embedding_map[0].float().cpu().numpy()
            norms = np.linalg.norm(array, axis=1)
            if array.shape != (6, 64, 128, 128) or not np.isfinite(array).all():
                raise DatasetError("E_XUANNV_ENCODER", "真实影像编码结果维度错误或含非有限值。")
            norm_error = float(np.max(np.abs(norms-1)))
            if norm_error > 1e-4:
                raise DatasetError("E_XUANNV_ENCODER", "编码向量未通过发布者规定的单位范数检查。")
            output_path = work/(patch_id+".npz")
            temporary = work/(patch_id+".tmp.npz")
            np.savez_compressed(temporary, embedding=array, timestamps=batch["timestamps"][0].numpy())
            temporary.replace(output_path)
            item = {"patch_id": patch_id, "shape": list(array.shape), "input_sha256": digest,
                    "norm_min": float(norms.min()), "norm_max": float(norms.max()),
                    "max_norm_error": norm_error,
                    "output_sha256": release.sha256(output_path), "input_evidence": inputs}
            matches = [list(reference.rglob(f"{patch_id}/{month}_embedding_map.pt")) for month in release.MONTHS]
            if all(len(paths) == 1 for paths in matches):
                tensors = []
                for paths in matches:
                    ref = torch.load(paths[0], weights_only=True, map_location="cpu")
                    if isinstance(ref, dict):
                        ref = ref["embedding_map"]
                    tensors.append(ref.float().numpy())
                expected = np.stack(tensors)
                if expected.shape != array.shape:
                    raise DatasetError("E_XUANNV_ENCODER", "参考embedding维度不同，不能比较。")
                item["published_max_abs_error"] = float(np.max(np.abs(array-expected)))
                item["published_mean_abs_error"] = float(np.mean(np.abs(array-expected)))
                item["published_exact_match"] = bool(np.array_equal(array, expected))
                cosine = np.sum(array*expected, axis=1)/(norms*np.linalg.norm(expected, axis=1))
                item["published_mean_cosine_similarity"] = float(np.mean(cosine, dtype=np.float64))
            else:
                item["reference_comparison"] = "未找到唯一同名参考patch，尚不能确认数值复现。"
            results.append(item)
            if progress:
                progress("encoder", {"completed": len(results), "total": count, "patch_id": patch_id})
    metadata = list(reference.rglob("meta.json"))
    export_metadata = json.loads(metadata[0].read_text()) if len(metadata) == 1 else None
    receipt = {"manifest_sha256": release.MANIFEST_SHA256, "recipe": RECIPE,
               "generated_at": datetime.now(timezone.utc).isoformat(),
               "source_order": list(config.model.sensor_channels),
               "temporal_source_order": list(model.temporal_source_order),
               "compatibility": compatibility, "torch": torch.__version__, "device": device,
               "published_export_metadata": export_metadata,
               "production_replacement_allowed": False,
               "comparison_notice": "本次按发布代码的128像元输入运行。规范压缩包历史导出另含16像元上下文和中心裁切；官方冻结输入还有SAR张量指纹差异，缺少冻结二进制和旧导出脚本，原因尚未完全定位。仅报告实测差异，不将差异只归因于设备或上下文，不替换生产网格。向量相似度不等于下游精度。",
               "patches": results, "provenance": assets.provenance(), "formal": False}
    temp = work/"receipt.tmp"
    temp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    temp.replace(work/"receipt.json")
    return receipt
