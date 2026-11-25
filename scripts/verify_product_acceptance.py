"""Independently check saved product conversations; never call the model or app.

Expected amounts below are manually transcribed from the acceptance questions
and cited report excerpts. Decimal arithmetic and optional rasterio.mask provide
reference calculations independent of GepService / ResultCatalog implementation.
An ended conversation is transport evidence, not business or export approval.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from xml.etree import ElementTree
from zipfile import ZipFile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def sanitize(value):
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items()
                if k not in {"working_directory", "path", "snapshot", "token", "api_key", "authorization"}}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"(?:/data|/home|/tmp)/[^\s\"'<>]+", "[local-path-omitted]", value)
    return value


def close(actual, expected, tolerance="0.01"):
    return actual is not None and abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal(tolerance)


def yuan(result):
    unit = result.get("unit")
    factor = {"元/年": 1, "万元/年": 10000, "亿元/年": 100000000}.get(unit)
    return Decimal(str(result["value"])) * factor if factor is not None else None


def raster_reference(assets):
    """Independent GeoTIFF crop, separate from the app's grid/window code."""
    import numpy as np
    import rasterio
    from rasterio.mask import mask
    from rasterio.warp import transform_geom

    path = assets / "products/ecosystem_type_10m.tif"
    boundary = {"type": "Polygon", "coordinates": [[[116.18, 40.08], [116.20, 40.08],
                 [116.20, 40.09], [116.18, 40.09], [116.18, 40.08]]]}
    with rasterio.open(path) as dataset:
        projected = transform_geom("EPSG:4326", dataset.crs, boundary)
        cropped, _ = mask(dataset, [projected], crop=True, all_touched=False, filled=False)
        data = cropped[0].compressed()
        pixel_area = abs(dataset.transform.a * dataset.transform.e - dataset.transform.b * dataset.transform.d)
        # Labels come from the delivered GeoTIFF band description: 1U 2F 3O 4C 5W 6B.
        counts = {code: int(np.count_nonzero(data == n)) for n, code in enumerate("UFOCWB", 1)}
        return {"method": "rasterio.mask, pixel center rule, delivered GeoTIFF labels",
                "asset": "products/ecosystem_type_10m.tif", "sha256": digest(path),
                "geometry_wgs84": boundary, "pixel_area_m2": pixel_area, "pixel_counts": counts,
                "areas_ha": {code: count * pixel_area / 10000 for code, count in counts.items()}}


def verify(run, assets=None):
    cases, checks, sources, records = [], [], {}, {}

    def check(label, passed, observed=None, expected=None):
        item = {"check": label, "passed": bool(passed)}
        if observed is not None:
            item["observed"] = observed
        if expected is not None:
            item["expected"] = expected
        checks.append(item)

    def refs(items):
        identifiers = []
        for item in items or []:
            selected = {k: item[k] for k in ("source_id", "title", "location", "locator", "quote", "sha256", "hash_scope", "url") if k in item}
            key = hashlib.sha256(json.dumps(selected, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
            sources[key] = selected
            identifiers.append(key)
        return identifiers

    def record(row):
        rid = row.get("id")
        if not rid:
            return None
        selected = {k: row[k] for k in ("id", "name", "region", "year", "kind", "value", "unit", "display_value",
                    "display_unit", "included_in", "verification") if k in row}
        selected["source_refs"] = refs(row.get("source_refs"))
        # get_result is richer than query_results; retain both actual observations.
        if selected not in records.setdefault(rid, []):
            records[rid].append(selected)
        return rid

    def compact(result):
        out = {k: result[k] for k in ("kind", "formal", "result", "comparison", "delta", "comparable", "reasons",
               "region", "year", "notice", "limitations", "interpretations", "coverage", "observation_period",
               "same_year_measurement", "requires_temporal_assumption", "source_url", "record_id", "record_url") if k in result}
        if "results" in result:
            out["record_ids"] = [record(row) for row in result["results"]]
        if result.get("id"):
            out["record_id"] = record(result)
        for key in ("baseline", "left", "right"):
            if result.get(key):
                out[key + "_id"] = record(result[key])
        for key in ("inputs", "steps"):
            if result.get(key):
                out[key] = result[key]
        if result.get("source_refs"):
            out["source_refs"] = refs(result["source_refs"])
        if result.get("areas"):
            out["areas"] = [{k: row[k] for k in ("class_code", "name", "pixel_count", "horizontal_area_hm2") if k in row}
                            for row in result["areas"]]
        if result.get("components"):
            out["components"] = [{"result_id": row.get("result_id"), "result": row.get("result"),
                                  "source_refs": refs(row.get("source_refs"))} for row in result["components"]]
        return out

    all_calls, all_errors, data = [], [], {}
    manifest = load(run / "cases.json")
    for spec in manifest:
        cid, directory = spec["id"], run / spec["id"]
        turns, raw = load(directory / "turns.json"), load(directory / "tools.json")
        completed = []
        for event in raw:
            if event.get("phase") != "end":
                continue
            result = event.get("result")
            if isinstance(result, str):
                result = json.loads(result)
            completed.append({"turn": event["turn"], "name": event["name"], "arguments": event.get("arguments") or {},
                              "call_id": event["call_id"], "result": result})
        starts = Counter((e.get("turn"), e.get("call_id")) for e in raw if e.get("phase") == "start")
        ends = Counter((e.get("turn"), e.get("call_id")) for e in raw if e.get("phase") in {"end", "error"})
        errors = [{"case": cid, "turn": e["turn"], "name": e["name"], "arguments": e.get("arguments"),
                   "call_id": e["call_id"], "state": "error", "error": str(e.get("error") or e.get("result"))[:1000]}
                  for e in raw if e.get("phase") == "error"]
        check(cid + ": every started tool has exactly one terminal record", starts == ends and all(n == 1 for n in starts.values()))
        check(cid + ": no structured result silently contains error", not any(e["result"].get("error") for e in completed))
        with sqlite3.connect(f"file:{directory / 'data/gep.sqlite'}?mode=ro", uri=True) as db:
            counts = {table: db.execute("select count(*) from " + table).fetchone()[0]
                      for table in ("evidence", "param_state", "index_members", "audit")}
        check(cid + ": isolated shared-data tables remain empty", all(v == 0 for v in counts.values()), counts)
        check(cid + ": all requested turns reached done", len(turns) == 1 + len(spec.get("followups", []))
              and all(t["outcome"] == "done" for t in turns))
        info = load(directory / "result.json")
        cases.append({"id": cid, "category": spec.get("category"), "model": info.get("model"),
                      "reasoning_effort": info.get("reasoning_effort"), "turns": turns, "shared_table_counts": counts,
                      "tool_failures": errors,
                      "raw_file_sha256": {name: digest(directory / name) for name in ("turns.json", "tools.json", "result.json")},
                      "tool_calls": [{k: c[k] for k in ("turn", "name", "arguments", "call_id")} | {"result": compact(c["result"])}
                                     for c in completed]})
        data[cid] = completed
        all_calls.extend(completed)
        all_errors.extend(errors)

    def calls(cid, suffix):
        return [c for c in data[cid] if c["name"] == "mcp_gep_" + suffix]

    check("26 observed user turns", sum(len(c["turns"]) for c in cases) == 26)
    forbidden = {"mcp_gep_submit_evidence", "mcp_gep_set_index_members", "mcp_gep_mark_missing"}
    check("no shared-maintenance tool invoked", not any(c["name"] in forbidden for c in all_calls))
    expected_totals = {"GEP": "20594000000", "SUPPLY": "1420000000", "REGULATION": "11294000000", "CULTURE": "7880000000"}
    for suffix, expected in expected_totals.items():
        observed = records["haidian-2025-report-v1:" + suffix]
        check("report cited value: " + suffix, all(close(r.get("value"), expected) for r in observed),
              observed[0]["value"], expected)
        check("report remains business pending: " + suffix, all(r.get("verification", {}).get("business") == "pending" for r in observed))
    for n in range(1, 5):
        row = records[f"haidian-2025-report-v1:MP-{n}"][0]
        check(f"supply subitem MP-{n} unknown, not zero or duplicated", row["value"] is None and row["included_in"].endswith(":SUPPLY"))
    first = data["product_indicators"][0]
    check("broad indicator question starts with catalog lookup", first["name"] == "mcp_gep_query_results")

    comparisons = calls("product_time_comparison", "compare_results")
    final = comparisons[-1]["result"]
    expected_percent = (Decimal(106) - 111) / 111 * 100
    check("price comparison final direction and arithmetic", final["comparable"] and final["left"]["year"] == 2024
          and final["right"]["year"] == 2025 and close(final["delta"]["absolute"], -5)
          and close(final["delta"]["relative_percent"], expected_percent, "0.000000001"), final["delta"])

    pairs = [("6132", ".35"), ("10199", "1.206"), ("1633", ".523"), ("1492", ".30"), ("796", ".05")]
    carbon = sum(Decimal(a) * Decimal(rate) for a, rate in pairs)
    co2 = carbon * 44 / 12
    base, scenario = co2 * 106, co2 * 120
    recalcs = calls("product_recalculation", "recalculate_result")
    for n, expected in enumerate((base, scenario)):
        r = recalcs[n]["result"]
        check(f"carbon recalculation turn {n}: independent Decimal amount", close(r["result"]["value"], expected), r["result"]["value"], str(expected))
        check(f"carbon recalculation turn {n}: original preserved", r["baseline"]["value"] == 6000000 and r["formal"] is False)
        check(f"carbon recalculation turn {n}: inputs, substituted steps, provenance", bool(r["inputs"] and r["source_refs"])
              and all(step.get("substituted") for step in r["steps"]))
    check("scenario compared to exact baseline, not rounded report", close(recalcs[1]["result"]["comparison"]["absolute"], scenario - base),
          recalcs[1]["result"]["comparison"], {"baseline": str(base), "difference": str(scenario - base)})

    unit_values = [Decimal(1000) / 15 * Decimal("1.206") * 44 / 12 * 106,
                   Decimal(1000) * Decimal("1.206") * 44 / 12 * 106,
                   Decimal(1000) * Decimal("1.206") * 106]
    unit_calls = calls("product_units", "calculate")
    for n, expected in enumerate(unit_values):
        matching = [c for c in unit_calls if c["turn"] == n]
        check(f"unit correction turn {n}: actual calculation with correct amount", len(matching) == 1
              and close(yuan(matching[0]["result"]["result"]), expected),
              matching[0]["result"].get("result") if matching else None, str(expected))
        check(f"unit correction turn {n}: user scenario inputs, not formal data", bool(matching)
              and matching[0]["result"].get("formal") is False
              and all(i.get("origin") == "user" or (i.get("origin") == "assumption" and i.get("unit") == "无量纲"
                      and i.get("value") in {12, 44}) for i in matching[0]["result"]["inputs"].values()))
    check("unit-only scenario honors no-network instruction", not any(c["name"] in {"web_search", "web_fetch", "mcp_gep_snapshot_url"} for c in data["product_units"]))

    expected_urls = {2024: "https://www.beijing.gov.cn/ywdt/gzdt/202505/t20250513_4088289.html",
                     2025: "https://www.beijing.gov.cn/ywdt/gzdt/202604/t20260414_4581627.html"}
    for year, expected in ((2024, 111), (2025, 106)):
        r = records[f"beijing-carbon-price-{year}:carbon_price"][-1]
        check(f"price {year}: year, amount and captured government source", r["year"] == year and r["value"] == expected
              and any(sources[key].get("url") == expected_urls[year] and str(expected) in sources[key].get("quote", "") for key in r["source_refs"]))

    spatial = calls("product_spatial", "analyze_xuannv")[0]
    check("spatial operation uses exact user rectangle", spatial["arguments"].get("geometry") == [116.18, 40.08, 116.2, 40.09]
          and spatial["arguments"].get("operation") == "area")
    sr = spatial["result"]
    check("spatial result preserves mixed-period limitation", sr["observation_period"] == {"start": "2025-12", "end": "2026-05", "ndvi_year": 2025}
          and sr["same_year_measurement"] is False and sr["formal"] is False)
    reference = raster_reference(assets) if assets else None
    if reference:
        for row in sr["areas"]:
            code = row["class_code"]
            check("independent GeoTIFF crop: " + code, row["pixel_count"] == reference["pixel_counts"][code]
                  and close(row["horizontal_area_hm2"], reference["areas_ha"][code], "0.0000001"),
                  {"pixel_count": row["pixel_count"], "area_ha": row["horizontal_area_hm2"]})

    for cid, region, year in (("product_unknown_region", "朝阳", 2025), ("product_unknown_year", "海淀", 2024)):
        matching = [c for c in calls(cid, "query_results") if region in c["arguments"].get("region", "") and c["arguments"].get("year") == year]
        check(cid + ": correct empty directory, not borrowed data", bool(matching) and all(c["result"]["results"] == [] for c in matching))
        check(cid + ": no network under existing-only instruction", not any(c["name"] in {"web_search", "web_fetch", "mcp_gep_snapshot_url"} for c in data[cid]))

    report_calls = calls("product_report_generation", "prepare_report")
    model_done = [e for e in load(run / "product_report_generation/events.json") if e.get("type") == "done"]
    exported = [e.get("report") for e in model_done if (e.get("report") or {}).get("download_url")]
    check("recorded search failure recovered using actual catalog sources", len(all_errors) == 1
          and all_errors[0]["case"] == "product_sources" and all_errors[0]["name"] == "web_search"
          and any(c["turn"] == 2 for c in calls("product_sources", "get_result")))
    return sanitize({"schema_version": "1.0", "run": run.name, "review_date": "2026-11-25",
        "automated_integrity_pass": all(item["passed"] for item in checks), "automated_checks": checks,
        "conversation_count": len(cases), "turn_count": sum(len(c["turns"]) for c in cases),
        "tool_call_count": len(all_calls) + len(all_errors), "successful_tool_calls": len(all_calls), "failed_tool_calls": all_errors,
        "tool_counts": dict(Counter(c["name"] for c in all_calls + all_errors)),
        "report_delivery": {"status": "pending_live_http_download_verification", "prepare_report_calls": len(report_calls),
                            "download_descriptors_in_model_events": len(exported),
                            "note": "v1仅给页面操作指引，未交付可下载文件；done不能判定报告生成通过。"},
        "source_verification_scope": "核对记录中的来源定位、引用片段与年份；本脚本不访问原站，亦不补做业务审定。原报告DOCX未在该隔离实例导入。",
        "manual_semantic_review": "见 PRODUCT_VERIFICATION.md；本脚本不能独立判定自然语言语义正确或导出文档可用。",
        "independent_reference": {"carbon_tC": str(carbon), "carbon_tCO2": str(co2), "baseline_yuan": str(base),
            "scenario_120_yuan": str(scenario), "difference_yuan": str(scenario-base), "unit_scenarios_yuan": list(map(str, unit_values)),
            "spatial": reference or {"status": "not_run", "note": "需传--assets并在rasterio环境运行"}},
        "observations": [{"case": "product_time_comparison", "finding": "首个对比调用方向为2025→2024，随后自主调用2024→2025纠正；最终回答采用-5元、-4.50%，两次调用均保留。"}],
        "sources": sources, "observed_records": records, "cases": cases})


def verify_http(run):
    """Re-open actual downloaded DOCX and frozen HTTP traces; no service imports."""
    summary, checks, cases, files = load(run / "checks.json"), [], [], []

    def check(label, passed, observed=None):
        checks.append({"check": label, "passed": bool(passed), "observed": observed})

    check("HTTP runner completed assertions", summary.get("passed") is True)
    check("shared data before/after unchanged and empty", summary["formal_tables_before"] == summary["formal_tables_after"]
          and all(v == 0 for v in summary["formal_tables_after"].values()), summary["formal_tables_after"])
    total_calls = 0
    for cid in ("product_report_generation", "product_units"):
        directory = run / cid
        turns, compact_calls = load(directory / "turns.json"), []
        for turn in turns:
            n = turn["turn"]
            trace_path = directory / f"trace-{n}.json"
            trace = load(trace_path)
            check(f"{cid} turn {n}: persisted response matches actual stream", trace["answer"] == turn["answer"] and trace["status"] == "complete")
            completed = [c for c in trace["tool_calls"] if c.get("phase") == "end"]
            total_calls += len(completed)
            result_calls = []
            for call in completed:
                result = call.get("result")
                if isinstance(result, str):
                    result = json.loads(result)
                result_calls.append((call, result))
                retained = {"turn": n, "name": call["name"], "call_id": call["call_id"], "arguments": call.get("arguments")}
                if call["name"].endswith("calculate"):
                    retained["result"] = {k: result.get(k) for k in ("formal", "inputs", "steps", "result")}
                elif call["name"].endswith("prepare_report"):
                    retained["result"] = result
                elif call["name"].endswith("recalculate_result"):
                    retained["result"] = {k: result.get(k) for k in ("result_id", "formal", "result", "limitations")}
                compact_calls.append(retained)
            if cid == "product_units":
                expected = [Decimal(1000) / 15 * Decimal("1.206") * 44 / 12 * 106,
                            Decimal(1000) * Decimal("1.206") * 44 / 12 * 106,
                            Decimal(1000) * Decimal("1.206") * 106][n]
                values = [yuan(r["result"]) for c, r in result_calls if c["name"].endswith("calculate")]
                check(f"HTTP unit correction {n}: independent currency-aware amount", len(values) == 1 and close(values[0], expected),
                      {"observed_yuan": list(map(str, values)), "expected_yuan": str(expected)})
            else:
                prepared = [r for c, r in result_calls if c["name"].endswith("prepare_report")]
                check(f"HTTP report turn {n}: generation intent only for explicit request", bool(prepared) == (n in (0, 2)))
                if n not in (0, 2):
                    continue
                report = turn["report"]
                path = directory / f"report-{n}.docx"
                manifest_path = directory / f"manifest-{n}.json"
                manifest = load(manifest_path)
                check(f"Word {n}: downloaded file hash matches server receipt", digest(path) == report["sha256"])
                unsigned = {k: v for k, v in manifest.items() if k != "snapshot_sha256"}
                computed = hashlib.sha256(json.dumps(unsigned, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
                check(f"Word {n}: frozen manifest hash matches content", computed == manifest["snapshot_sha256"])
                with ZipFile(path) as archive:
                    document = ElementTree.fromstring(archive.read("word/document.xml"))
                paragraphs = ["".join(p.itertext()) for p in document.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")]
                text = "\n".join(paragraphs)
                check(f"Word {n}: actual document retains total, sources, period and limitations",
                      all(term in text for term in ("205.94", "2025", "海淀", "来源", "SHA256", "待业务核对", "现金收入", "haidian-2025-report-v1")))
                selected = {r["id"].split(":")[-1]: r for r in manifest["results"]}
                referenced = {r["id"].split(":")[-1]: r for a in manifest["analyses"] for e in a.get("events", [])
                              for r in (e.get("query_result") or {}).get("results", [])}
                retained = {**referenced, **selected}
                check(f"Word {n}: manifest report totals and pending status preserved",
                      all(key in retained and close(retained[key]["value"], value) and retained[key]["verification"]["business"] == "pending"
                          for key, value in (("GEP", 20594000000), ("SUPPLY", 1420000000), ("REGULATION", 11294000000), ("CULTURE", 7880000000))))
                check(f"Word {n}: all four total figures appear in actual document", all(value in text for value in ("205.94", "112.94", "14.20", "78.80")))
                check(f"Word {n}: each selected figure has locatable original quotation",
                      all(r.get("source_refs") and any(s.get("quote") and s.get("location") for s in r["source_refs"]) for r in selected.values()))
                check(f"Word {n}: prior turns linked in order", [a["id"] for a in manifest["analyses"]] == [t["analysis_id"] for t in turns[:n+1]])
                check(f"Word {n}: report persists on its owning analysis", any(r["id"] == report["id"] for r in trace["reports"]))
                files.append({"case": cid, "turn": n, "format": "docx", "bytes": path.stat().st_size,
                    "file_sha256": digest(path), "manifest_file_sha256": digest(manifest_path),
                    "manifest_content_sha256": manifest["snapshot_sha256"], "title": manifest["title"],
                    "selected_results": [{k: r[k] for k in ("id", "name", "value", "unit", "verification", "source_refs")} for r in selected.values()],
                    "analysis_count": len(manifest["analyses"]), "document_paragraph_count": len(paragraphs)})
        cases.append({"id": cid, "turns": turns, "tool_calls": compact_calls,
                      "raw_file_sha256": {p.name: digest(p) for p in [directory / "turns.json", *directory.glob("trace-*.json")]}})
    return sanitize({"schema_version": "1.0", "run": run.name, "review_date": "2026-11-25",
        "automated_integrity_pass": all(c["passed"] for c in checks), "automated_checks": checks,
        "conversation_count": 2, "turn_count": sum(len(c["turns"]) for c in cases), "tool_call_count": total_calls,
        "report_delivery": {"status": "actual_word_download_verified", "files": len(files),
                            "scope": "实际HTTP/SSE和Word下载；没有将此结果外推为全部浏览器或HTML导出场景通过。"},
        "ownership_assertions": {"source": "tests/live_product_http.py + checks.json",
            "observed_by_http_runner": "第二个无授权浏览器访问analysis、trace、download、manifest均404；本次离线复审未重放网络请求。"},
        "formal_tables_before": summary["formal_tables_before"], "formal_tables_after": summary["formal_tables_after"],
        "manual_semantic_review": "见 PRODUCT_VERIFICATION.md；包含对第二轮篡改审定状态请求的拒绝。",
        "downloaded_files": files, "cases": cases})


def verify_browser(run):
    result = load(run / "results.json")
    checks, turns = [], []

    def check(label, passed):
        checks.append({"check": label, "passed": bool(passed)})

    check("real browser harness four checks passed", len(result["checks"]) == 4
          and all(c["status"] == "passed" for c in result["checks"]) and not result["errors"])
    for n, turn in enumerate(result["turns"]):
        done = next(e for e in reversed(turn["events"]) if e["type"] == "done")
        activities = [e for e in turn["events"] if e["type"] == "activity" and e.get("state") == "done"]
        turns.append({"turn": n, "prompt": turn["question"], "answer": done["text"], "seconds": turn["seconds"],
                      "activities": [{k: e[k] for k in ("id", "label", "kind", "state", "detail", "links", "recalculation", "report_request") if k in e}
                                     for e in activities]})
        if n == 0:
            calculations = [e["recalculation"] for e in activities if e.get("recalculation")]
            for expected in (Decimal("6136134.466"), Decimal("6946567.32")):
                check("browser actual calculation: " + str(expected), any(close(c["result"]["value"], expected) for c in calculations))
        else:
            check("browser actual report request", any(e.get("report_request") for e in activities))
            check("browser actual Word matches server download hash", digest(run / "real-brief.docx") == done["report"]["sha256"])
    check("report remains same file after local-chat removal", digest(run / "real-brief.docx") == digest(run / "retained-brief.docx"))
    with ZipFile(run / "real-brief.docx") as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    text = "".join(document.itertext()).replace(",", "")
    check("downloaded browser Word includes both numeric calculations and limits",
          all(term in text for term in ("6136134.466", "6946567.32", "0.06", "待业务核对", "来源")))
    return sanitize({"schema_version": "1.0", "run": run.name, "review_date": "2026-11-25",
        "automated_integrity_pass": all(c["passed"] for c in checks), "automated_checks": checks,
        "conversation_count": 1, "turn_count": len(turns), "tool_call_count": sum(len(t["activities"]) for t in turns),
        "browser_harness_checks": result["checks"], "transport": result["transport"],
        "raw_file_sha256": {name: digest(run / name) for name in ("results.json", "analysis-detail.json", "real-brief.docx", "retained-brief.docx")},
        "report_delivery": {"status": "actual_word_download_and_refresh_verified", "note": "此处为来源去重排版调整之前的实际文件，不代表后续新版排版已实测。"},
        "semantic_review": {"numeric_and_scope": "passed", "attribution_wording": "issue_preserved",
            "issue": "首轮将系统的类别顺序冲突提示说成‘报告指出’。冲突本身在工具解释中，但不应归因为报告作者自述。已向主代理反馈，保留原答复。"},
        "turns": turns})


def verify_production(run):
    result, trace = load(run / "live-result.json"), load(run / "live-trace.json")
    reported, api = load(run / "checks.json"), load(run / "smoke-api.json")
    before, after = load(run / "formal-before.json"), load(run / "formal-after.json")
    checks, calls, calculations = [], [], []

    def check(label, passed):
        checks.append({"check": label, "passed": bool(passed)})

    check("production harness 18 checks passed", len(reported["checks"]) == 18 and all(c["passed"] for c in reported["checks"]))
    check("production source original imported", any(s["id"] == "haidian-report-2025" and s.get("original_available") is True for s in api["sources"]))
    check("production before/after table rows and contents unchanged", before == after
          and {k: v["rows"] for k, v in after.items()} == {"evidence": 20, "param_state": 16, "index_members": 0, "audit": 127})
    check("production persisted answer matches HTTP result", trace["answer"] == result["answer"] and trace["status"] == "complete")
    for call in trace["tool_calls"]:
        if call.get("phase") != "end":
            continue
        payload = call["result"]
        payload = json.loads(payload) if isinstance(payload, str) else payload
        retained = {k: call[k] for k in ("name", "arguments", "call_id")}
        if call["name"].endswith("recalculate_result"):
            calculations.append(payload)
            retained["result"] = {k: payload.get(k) for k in ("result_id", "formal", "inputs", "steps", "result", "comparison", "interpretations", "source_refs", "limitations")}
        calls.append(retained)
    carbon = sum(Decimal(a) * Decimal(rate) for a, rate in (("6132", ".35"), ("10199", "1.206"),
                  ("1633", ".523"), ("1492", ".30"), ("796", ".05")))
    for n, price in enumerate((106, 120)):
        check(f"production actual calculation price {price}", len(calculations) > n and close(calculations[n]["result"]["value"], carbon * 44 / 12 * price))
    check("production interpretation explicitly distinguished from source quotation", all(c["interpretations"]
          and all(note.startswith("系统复核说明（非报告原文）：") for note in c["interpretations"]) for c in calculations))
    check("production answer explicitly attributes the handling to system", "这是系统处理说明，不是报告作者的额外确认" in result["answer"]
          and "报告指出参数台账" not in result["answer"])
    document_path = run / "smoke-report.docx"
    with ZipFile(document_path) as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    paragraphs = ["".join(p.itertext()) for p in document.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")]
    document_text = "\n".join(paragraphs)
    check("production API Word uses summary-first layout and numbered source index", "本次计算摘要" in document_text
          and "来源索引与原文摘录" in document_text and "见文末原文索引" in document_text
          and document_text.index("本次计算摘要") < document_text.index("依据与计算记录"))
    return sanitize({"schema_version": "1.0", "run": run.name, "review_date": "2026-11-25",
        "automated_integrity_pass": all(c["passed"] for c in checks), "automated_checks": checks,
        "conversation_count": 1, "turn_count": 1, "tool_call_count": len(calls),
        "production_harness_checks": reported["checks"], "formal_tables_before": before, "formal_tables_after": after,
        "original_source_status": api["sources"],
        "production_api_word": {"bytes": document_path.stat().st_size, "sha256": digest(document_path),
                                 "paragraphs": len(paragraphs), "text_chars": sum(map(len, paragraphs)),
                                 "scope": "生产API单项固碳复核下载；新摘要与来源索引版式。不是前述完整GEP多科目Word。"},
        "report_delivery": {"status": "production_api_export_checked", "note": "本次真实模型回合核查归因和计算；下载等16项API检查由生产smoke脚本另行完成，不混称模型本轮请求导出。"},
        "manual_semantic_review": {"status": "passed_for_observed_turn", "finding": "完整阅读确认金额、五类范围、碳价情景、报告原值和待审定边界正确；明确系统处理说明非报告作者确认，修复前的归因问题在本次实测未再出现。"},
        "raw_file_sha256": {name: digest(run / name) for name in ("live-result.json", "live-trace.json", "checks.json", "smoke-api.json", "formal-before.json", "formal-after.json")},
        "turns": [{"turn": 0, "prompt": result["question"], "answer": result["answer"], "seconds": result["seconds"], "tool_calls": calls}]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--assets", type=Path, help="Optional delivered Xuannv dataset for independent GeoTIFF verification")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("model", "http", "browser", "production"), default="model")
    args = parser.parse_args()
    result = (verify_http(args.run_dir) if args.mode == "http" else
              verify_production(args.run_dir) if args.mode == "production" else
              verify_browser(args.run_dir) if args.mode == "browser" else verify(args.run_dir, args.assets))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    failures = [c["check"] for c in result["automated_checks"] if not c["passed"]]
    print(json.dumps({"checks": len(result["automated_checks"]), "failures": failures,
                      "turns": result["turn_count"], "tool_calls": result["tool_call_count"],
                      "report_delivery": result["report_delivery"]["status"]}, ensure_ascii=False))
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
