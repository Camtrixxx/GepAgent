#!/usr/bin/env python3
"""Recompute derived Xuannv assets in the isolated inference environment."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path(os.environ.get("GEP_XUANNV_ROOT", ROOT/"data/external/xuannv_haidian_gep")))
    p.add_argument("--classify", action="store_true", help="全区RF推理、后处理，并逐像元比较发布成果")
    p.add_argument("--context", action="store_true", help="准备完整上下文特征")
    p.add_argument("--encoder", type=int, metavar="N", help="用N个真实影像patch验证编码器并比较发布embedding")
    p.add_argument("--device", default="cuda:0", help="编码器推理设备，默认cuda:0")
    args = p.parse_args()
    if not args.classify and not args.context and not args.encoder:
        p.error("choose --context, --classify or --encoder N")
    from gep_core.xuannv_spatial import Assets
    from gep_core.xuannv_inference import cache_root, context_grids, prepare_full_grid
    assets = Assets(args.root)
    directory = cache_root(assets)
    directory.mkdir(parents=True, exist_ok=True)

    def progress(stage, details):
        record = {"stage": stage, "updated_at": datetime.now(timezone.utc).isoformat(), **details}
        temp = directory/"progress.tmp"
        temp.write_text(json.dumps(record, ensure_ascii=False, indent=2))
        temp.replace(directory/"progress.json")
        print(json.dumps(record, ensure_ascii=False), flush=True)

    try:
        if args.encoder:
            from gep_core.xuannv_encoder import verify_encoder
            verify_encoder(assets, count=args.encoder, device=args.device, progress=progress)
            progress("complete", {"encoder_patches": args.encoder})
        elif args.classify:
            prepare_full_grid(assets, progress)
        else:
            context_grids(assets, build=True, progress=progress)
            progress("complete", {"context_only": True})
    except Exception as exc:
        progress("failed", {"error": type(exc).__name__, "message": str(exc)[:500]})
        raise


if __name__ == "__main__":
    main()
