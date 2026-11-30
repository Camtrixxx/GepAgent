"""Concurrent real API/Word/ownership checks on an isolated workbench; no model calls."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile
import argparse
import hashlib
import io
import json
import math
import statistics
import time
from urllib.parse import urlsplit

import httpx


def visit(base, index, rounds):
    records, timing = [], []
    with httpx.Client(base_url=base, trust_env=False, timeout=90) as client, httpx.Client(base_url=base, trust_env=False, timeout=90) as outsider:
        def request(method, path, **kwargs):
            started = time.monotonic()
            response = client.request(method, path, **kwargs)
            timing.append({"method": method, "path": path, "status": response.status_code,
                           "seconds": round(time.monotonic()-started, 5)})
            response.raise_for_status()
            return response

        request("GET", "/api/access")
        for turn in range(rounds):
            rows = request("GET", "/api/results", params={"region": "海淀", "year": 2025}).json()["results"]
            assert len(rows) == 21
            assert next(r for r in rows if r["indicator_id"] == "GEP")["value"] == 20594000000
            assert all(r["value"] is None for r in rows if r["indicator_id"] in {"MP-1", "MP-2", "MP-3", "MP-4"})
            original = "haidian-2025-report-v1:RS-3"
            calculation = request("POST", f"/api/results/{original}/recalculate", json={"overrides": {"carbon_price": 120}}).json()
            assert math.isclose(calculation["result"]["value"], 6946567.32, rel_tol=0, abs_tol=.001)
            analysis = calculation["analysis_id"]
            assert outsider.get(f"/api/analyses/{analysis}").status_code == 404
            report = request("POST", "/api/reports", json={"result_ids": [original], "analysis_ids": [analysis],
                "title": f"并发用户{index}第{turn}次情景简报", "format": "docx"}).json()
            downloaded = request("GET", report["download_url"]).content
            assert hashlib.sha256(downloaded).hexdigest() == report["sha256"]
            assert outsider.get(report["download_url"]).status_code == 404
            manifest = request("GET", f"/api/reports/{report['id']}/manifest").json()
            assert manifest["results"][0]["value"] == 6000000
            assert manifest["analyses"][0]["id"] == analysis
            assert math.isclose(manifest["analyses"][0]["calculations"][0]["result"]["value"], 6946567.32, rel_tol=0, abs_tol=.001)
            with ZipFile(io.BytesIO(downloaded)) as archive:
                text = archive.read("word/document.xml").decode()
                assert "694.6567" in text and "SHA256" in text and "来源" in text
            request("GET", "/api/health")
            records.append({"turn": turn, "status": "passed", "document_bytes": len(downloaded), "sha256": report["sha256"]})
    return {"visitor": index, "checks": records, "requests": timing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--users", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if urlsplit(args.base).hostname not in {"127.0.0.1", "localhost"} or urlsplit(args.base).port == 8780:
        parser.error("Use an explicitly isolated local instance, not production port 8780")
    if not 1 <= args.users <= 16 or not 1 <= args.rounds <= 10:
        parser.error("Bound test concurrency to 1–16 visitors and 1–10 rounds")
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.users) as pool:
        results = list(pool.map(lambda n: visit(args.base, n, args.rounds), range(args.users)))
    timings = sorted(r["seconds"] for user in results for r in user["requests"])
    output = {"status": "passed", "mode": "real HTTP, deterministic core, actual Word downloads, no model calls",
              "users": args.users, "rounds_each": args.rounds, "scenarios": args.users*args.rounds,
              "requests": len(timings), "seconds": round(time.monotonic()-started, 3),
              "request_latency_seconds": {"median": statistics.median(timings), "p95": timings[math.ceil(len(timings)*.95)-1], "max": max(timings)},
              "visitors": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({k:v for k,v in output.items() if k!="visitors"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
