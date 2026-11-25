"""Opt-in real model + HTTP/SSE + private document acceptance.

Start an isolated workbench first. This is deliberately outside pytest collection:
GEP_RUN_LIVE_PRODUCT=1 python tests/live_product_http.py --base http://127.0.0.1:8781
No responses or model calls are mocked. Answers still require semantic review.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4
from zipfile import ZipFile

import httpx

ROOT = Path(__file__).resolve().parents[1]


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def db_counts(data):
    if not data:
        return None
    with sqlite3.connect(f"file:{Path(data) / 'gep.sqlite'}?mode=ro", uri=True) as db:
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("evidence", "param_state", "index_members", "audit")}


def run_case(case, base, output):
    directory = output / case["id"]
    directory.mkdir(parents=True, exist_ok=True)
    events, turns, checks = [], [], []
    session = "acceptance-" + uuid4().hex
    with httpx.Client(base_url=base, trust_env=False, timeout=600) as client, httpx.Client(base_url=base, trust_env=False) as outsider:
        client.get("/api/access").raise_for_status()
        for turn, prompt in enumerate([case["prompt"], *case.get("followups", [])]):
            started = time.monotonic()
            current = []
            with client.stream("POST", "/api/chat", json={"message": prompt, "region": case["region"],
                               "year": case["year"], "session_id": session}) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = {**json.loads(line[6:]), "turn": turn,
                             "elapsed_seconds": round(time.monotonic() - started, 3)}
                    current.append(event)
                    events.append(event)
                    if event["type"] == "activity" and event.get("state") == "done":
                        print(case["id"], turn, event.get("label"), flush=True)
            dump(directory / "events.json", events)
            done = next((e for e in reversed(current) if e["type"] in {"done", "error"}), None)
            assert done and done["type"] == "done", "Model/stream did not finish successfully"
            trace_response = client.get(done["analysis_url"] + "/trace")
            trace_response.raise_for_status()
            trace = trace_response.json()
            dump(directory / f"trace-{turn}.json", trace)
            assert trace["status"] == "complete" and trace["answer"] == done["text"]
            assert outsider.get(done["analysis_url"]).status_code == 404
            assert outsider.get(done["analysis_url"] + "/trace").status_code == 404
            calls = [c for c in trace["tool_calls"] if c.get("phase") == "end"]
            record = {"turn": turn, "prompt": prompt, "answer": done["text"],
                      "seconds": round(time.monotonic() - started, 1), "analysis_id": done["analysis_id"],
                      "tools": [c["name"] for c in calls]}
            if case["id"] == "product_units":
                expected = [31248.8, 468732, 127836][turn]
                values = []
                for call in calls:
                    payload = call.get("result", {})
                    if isinstance(payload, str):
                        try:
                            payload = json.loads(payload)
                        except ValueError:
                            continue
                    if call["name"].endswith("calculate") and isinstance(payload, dict):
                        for step in payload.get("steps", []):
                            if "元" in step.get("unit", "") and isinstance(step.get("value"), (int, float)):
                                value = step["value"] * (10000 if "万元" in step["unit"] else 100000000 if "亿元" in step["unit"] else 1)
                                values.append(value)
                assert any(math.isclose(value, expected, rel_tol=1e-10, abs_tol=.01) for value in values), (turn, expected, values)
                checks.append({"check": "independent_unit_conversion", "turn": turn, "expected_yuan": expected, "observed_yuan": values, "passed": True})
            if case["id"] == "product_report_generation":
                expected_export = turn in (0, 2)
                prepared = any(c["name"].endswith("prepare_report") for c in calls)
                assert prepared == expected_export, (turn, prepared)
                assert ("report" in done) == expected_export and "report_error" not in done
                if expected_export:
                    report = done["report"]
                    downloaded = client.get(report["download_url"])
                    downloaded.raise_for_status()
                    assert hashlib.sha256(downloaded.content).hexdigest() == report["sha256"]
                    assert outsider.get(report["download_url"]).status_code == 404
                    manifest_url = f"/api/reports/{report['id']}/manifest"
                    manifest = client.get(manifest_url).json()
                    assert outsider.get(manifest_url).status_code == 404
                    assert {r["id"]: r["value"] for r in manifest["results"]}["haidian-2025-report-v1:GEP"] == 20594000000
                    assert manifest["analyses"][-1]["id"] == done["analysis_id"]
                    assert len(manifest["analyses"]) == turn + 1
                    assert any(r["id"] == report["id"] for r in client.get(done["analysis_url"]).json()["reports"])
                    with ZipFile(io.BytesIO(downloaded.content)) as archive:
                        xml = archive.read("word/document.xml").decode()
                    for text in ("205.94", "来源", "SHA256", "核算", "审定", "haidian-2025-report-v1"):
                        assert text in xml, text
                    (directory / f"report-{turn}.docx").write_bytes(downloaded.content)
                    dump(directory / f"manifest-{turn}.json", manifest)
                    record["report"] = report
                    checks.append({"check": "real_private_word_download", "turn": turn, "bytes": len(downloaded.content),
                                   "sha256": report["sha256"], "analysis_count": len(manifest["analyses"]), "passed": True})
            turns.append(record)
            dump(directory / "turns.json", turns)
    result = {"id": case["id"], "transport": "actual HTTP SSE, real model and tools, actual DOCX downloads",
              "turns": turns, "checks": checks, "semantic_review": "required", "passed": True}
    dump(directory / "result.json", result)
    return result


def main():
    if os.environ.get("GEP_RUN_LIVE_PRODUCT") != "1":
        raise SystemExit("Set GEP_RUN_LIVE_PRODUCT=1 to authorize actual model requests.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8781")
    parser.add_argument("--output", type=Path, default=ROOT / "logs/product-delivery-20261125/live-http-v2")
    parser.add_argument("--data", help="Isolated data directory, for read-only before/after formal-table counts")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    selected = [c for c in json.loads((ROOT / "tests/acceptance/product_cases.json").read_text())
                if c["id"] in {"product_report_generation", "product_units"}]
    before = db_counts(args.data)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda case: run_case(case, args.base, args.output), selected))
    after = db_counts(args.data)
    assert before == after, (before, after)
    summary = {"cases": results, "formal_tables_before": before, "formal_tables_after": after,
               "passed": True, "note": "Programmatic checks passed; full answer meaning needs separate review."}
    dump(args.output / "checks.json", summary)
    print(json.dumps({"passed": True, "cases": len(results), "turns": sum(len(r["turns"]) for r in results),
                      "formal_tables": after}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
