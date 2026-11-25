"""Import the checked report original without modifying accepted GEP parameters."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gep_core.results import ResultCatalog, REPORT_DATASET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="已核对版本的原始DOCX")
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("GEP_DATA", Path(__file__).resolve().parents[1]/"data")))
    parser.add_argument("--dataset", default=REPORT_DATASET)
    args = parser.parse_args()
    try:
        receipt = ResultCatalog(args.data).import_report(args.source, args.dataset)
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f"导入失败：{exc}\n")
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
