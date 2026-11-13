#!/usr/bin/env python3
"""Download/check the pinned Xuannv release (minimal subset or all assets).

Requires the official ModelScope SDK and an already approved local login.
The application only uses numpy; the SDK is needed for this download command.
No token arguments or credential contents are printed or saved in the project.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from gep_core import xuannv  # noqa: E402


def manifest_entries(root):
    path = root / "manifest.json"
    if xuannv.sha256(path) != xuannv.MANIFEST_SHA256:
        raise ValueError("清单版本不匹配")
    manifest = json.loads(path.read_text())
    entries = manifest["files"]
    seen = set()
    for entry in entries:
        name = entry["path"]
        path = Path(name)
        if (path.is_absolute() or ".." in path.parts or not path.parts or name in seen
                or not (root / path).resolve().is_relative_to(root)):
            raise ValueError("清单含非法或重复路径")
        if not isinstance(entry["size"], int) or entry["size"] < 0:
            raise ValueError("清单含非法大小")
        seen.add(name)
    return entries


def matches(path, entry):
    return (path.is_file() and path.stat().st_size == entry["size"]
            and xuannv.sha256(path) == entry["sha256"])


def sync_all(root, entries, download, *, check=False, workers=4):
    """Bounded independent file transfers; no archive extraction or model loading."""
    # Download executable source and useful runtime inputs first, for inspection
    # while the larger raw-input/archive assets are still transferring.
    def priority(entry):
        name = entry["path"]
        if name.startswith(("code/", "embedding_model/code/", "embedding_model/docs/")) or name.endswith(".md"):
            return 0, name
        if name.startswith(("models/", "aux/", "products/", "labels/")):
            return 1, name
        if "/checkpoints/" in name or name.endswith(("/deployment/manifest.json", "/training_data/manifest.json")):
            return 1, name
        if name.startswith("embedding/"):
            return 2, name
        if name.endswith((".tar.zst", ".tar.gz")):
            return 3, name
        return 4, name

    def run(entry):
        name = entry["path"]
        path = root / name
        if matches(path, entry):
            return
        if check:
            raise ValueError("missing_or_mismatched")
        for attempt in range(3):
            try:
                download(name)
                if not matches(path, entry):
                    raise ValueError("hash_mismatch")
                return
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    completed = size = 0
    errors = []
    started = time.monotonic()
    last = started - 10
    target_bytes = sum(e["size"] for e in entries)
    progress_path = root / "sync_progress.json"

    def progress(state):
        result = {"state": state, "manifest_sha256": xuannv.MANIFEST_SHA256,
                  "checked_files": completed, "total_files": len(entries),
                  "verified_bytes": size, "total_bytes": target_bytes,
                  "failed_files": errors, "seconds": round(time.monotonic() - started, 1),
                  "updated_at": datetime.now(timezone.utc).isoformat()}
        tmp = progress_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        tmp.replace(progress_path)
        print(json.dumps({k: v for k, v in result.items() if k != "failed_files"}), flush=True)
        return result

    progress("checking" if check else "downloading")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(run, e): e for e in sorted(entries, key=priority)}
        pending = set(futures)
        while pending:
            done, pending = wait(pending, timeout=5, return_when=FIRST_COMPLETED)
            for future in done:
                entry = futures[future]
                try:
                    future.result()
                    completed += 1
                    size += entry["size"]
                except Exception as exc:
                    # Only the error type and artifact name, never SDK request/auth details.
                    errors.append({"path": entry["path"], "error": type(exc).__name__})
            if time.monotonic() - last >= 10:
                progress("checking" if check else "downloading")
                last = time.monotonic()
    result = progress("failed" if errors else "verified")
    if not errors:
        result["files"] = entries
        tmp = root / "complete_receipt.tmp"
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        tmp.replace(root / "complete_receipt.json")
    else:
        (root / "complete_receipt.json").unlink(missing_ok=True)
    return not errors


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path(os.environ.get(
        "GEP_XUANNV_ROOT", Path(os.environ.get("GEP_DATA", PROJECT / "data")) / "external/xuannv_haidian_gep")))
    p.add_argument("--check", action="store_true", help="只在本地验证文件和面积，不联网")
    p.add_argument("--all", action="store_true", help="下载/校验清单中的全部约55GB资产")
    p.add_argument("--workers", type=int, choices=range(1, 33), default=4, help="完整同步的并发文件数（1至32，默认4）")
    args = p.parse_args()
    root = args.root.resolve()
    download = None
    if not args.check:
        try:
            from modelscope_hub.api import HubApi
        except ImportError:
            print("下载需要 ModelScope SDK：python -m pip install modelscope==1.40.3", file=sys.stderr)
            return 1
        root.mkdir(parents=True, exist_ok=True)
        api = HubApi(endpoint="https://modelscope.cn")
        expected = dict(xuannv.ROOT_FILES)
        if (root / "manifest.json").is_file() and xuannv.sha256(root / "manifest.json") == xuannv.MANIFEST_SHA256:
            expected.update({e["path"]: e for e in manifest_entries(root)})
        def download(name):
            entry = expected.get(name) or next(e for e in manifest_entries(root) if e["path"] == name)
            return Path(api.download_file(xuannv.DATASET, "dataset", name, local_dir=str(root),
                                          revision=xuannv.ROOT_FILES.get(name, {}).get("revision", xuannv.MANIFEST_REVISION),
                                          expected_sha256=entry["sha256"], file_size=entry["size"]))

        def fetch(name, digest, size=None):
            path = root / name
            if path.is_file() and xuannv.sha256(path) == digest:
                return
            downloaded = download(name)
            if xuannv.sha256(downloaded) != digest or (size is not None and downloaded.stat().st_size != size):
                raise xuannv.DatasetError("E_XUANNV_INTEGRITY", name + " 校验失败")

        try:
            fetch("manifest.json", xuannv.MANIFEST_SHA256)
            if not args.all:
                index = {f["path"]: f for f in manifest_entries(root)}
                for name in xuannv.FILES:
                    fetch(name, index[name]["sha256"], index[name]["size"])
        except Exception as exc:
            # Authentication failures may contain request details; do not echo them.
            print(f"下载未完成（{type(exc).__name__}）。请确认本机SDK登录的是已获批账号，以及网络可用。", file=sys.stderr)
            return 1
    if args.all:
        try:
            entries = manifest_entries(root) + [{"path": name, "size": e["size"], "sha256": e["sha256"]}
                                               for name, e in xuannv.ROOT_FILES.items()]
            if not sync_all(root, entries, download, check=args.check, workers=args.workers):
                return 1
        except (OSError, ValueError, KeyError) as exc:
            print(f"清单验证失败（{type(exc).__name__}）。", file=sys.stderr)
            return 1
    result = xuannv.parameters(root, "海淀", 2025)
    if result.get("error"):
        print(json.dumps(result, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({"status": "verified", "dataset": xuannv.DATASET,
                      "root": str(root), "manifest_sha256": xuannv.MANIFEST_SHA256,
                      "aoi_horizontal_hm2": result["aoi_horizontal_hm2"],
                      "areas_hm2": {a["name"]: a["horizontal_area_hm2"] for a in result["areas"]},
                      "formal": False, "notice": result["notice"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
