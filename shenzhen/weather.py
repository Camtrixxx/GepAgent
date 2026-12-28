"""Fixed public query. Only complete paired calendar months enter the model."""

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from urllib.request import urlopen

FIELD = "et0_fao_evapotranspiration"
URL = (
    "https://archive-api.open-meteo.com/v1/archive?latitude=22.55&longitude=114.05"
    "&start_date=2025-01-01&end_date=2026-11-30&daily=et0_fao_evapotranspiration"
    "&timezone=Asia%2FShanghai&models=era5"
)
SNAPSHOT = Path(__file__).with_name("weather.json")


def aggregate(data):
    if (
        data["daily_units"][FIELD] != "mm"
        or data["timezone"] != "Asia/Shanghai"
        or abs(data["latitude"] - 22.55) > 0.15
        or abs(data["longitude"] - 114.05) > 0.15
    ):
        raise ValueError("气象单位、位置或时区异常")
    day = date(2025, 1, 1)
    sums = {}
    for label, value in zip(data["daily"]["time"], data["daily"][FIELD], strict=True):
        if (
            label != day.isoformat()
            or not isinstance(value, (float, int))
            or not 0 <= value <= 30
        ):
            raise ValueError("气象日期缺失或数值异常")
        sums[label[:7]] = sums.get(label[:7], D(0)) + D(str(value))
        day += timedelta(days=1)
    if day != date(2026, 12, 1):
        raise ValueError("气象记录不完整")
    return {
        "url": URL,
        "point": [data["latitude"], data["longitude"]],
        "monthly": {key: str(v) for key, v in sums.items()},
    }


def refresh(root):
    try:
        with urlopen(URL, timeout=12) as response:
            snapshot = aggregate(json.loads(response.read(100000)))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError("公开气象查询失败或数据不完整，保留已有版本") from exc
    blob = json.dumps(snapshot, sort_keys=True).encode()
    key = hashlib.sha256(blob).hexdigest()
    (root / f"weather-{key}.json").write_bytes(blob)
    return key


def read(root, key):
    path = root / f"weather-{key}.json" if key else SNAPSHOT
    if not path.exists():
        raise ValueError("气象版本不存在，请重置或重新查询")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if key and key != digest:
        raise ValueError("气象版本校验失败")
    return dict(json.loads(raw), sha256=digest)
