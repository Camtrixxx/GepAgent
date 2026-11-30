"""Opt-in, isolated real HTTP/SSE benchmark; no model self-grading.

Use --source to run a frozen checkout for an uncontaminated baseline. Public
progress, visible text and final-answer text have distinct latency metrics.
Semantic correctness requires separate independent review, never inferred from
done. Reviews in this optimization campaign are performed by independent test
agents against source evidence, not by human business approvers.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import random
import signal
import socket
import sqlite3
import statistics
import struct
import subprocess
import sys
import time
from uuid import uuid4
from zipfile import ZipFile

import httpx

ROOT = Path(__file__).resolve().parents[1]
FORMAL_TABLES = ("evidence", "param_state", "index_members", "audit")


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def decode_payload(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return {}
    return value if isinstance(value, (dict, list)) else {}


def money_values(value):
    """Only structured value/unit pairs count as numerical tool evidence."""
    found = []
    if isinstance(value, dict):
        amount, unit = value.get("value"), str(value.get("unit", ""))
        if isinstance(amount, (int, float)) and not isinstance(amount, bool) and "元" in unit:
            found.append(amount * (100000000 if "亿元" in unit else 10000 if "万元" in unit else 1))
        difference = value.get("absolute")
        if isinstance(difference, (int, float)) and not isinstance(difference, bool) and "元" in unit and "relative_percent" in value:
            found.append(difference * (100000000 if "亿元" in unit else 10000 if "万元" in unit else 1))
        for child in value.values():
            found.extend(money_values(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(money_values(child))
    return found


def full_calculation_ids(value):
    """Only executed detail with inputs, steps and sources qualifies; summaries do not."""
    found = set()
    if not isinstance(value, dict):
        return found
    result_id = value.get("result_id")
    if (isinstance(result_id, str) and isinstance(value.get("inputs"), (dict, list)) and value["inputs"]
            and isinstance(value.get("steps"), list) and value["steps"]
            and isinstance(value.get("source_refs"), list) and value["source_refs"]):
        found.add(result_id)
    children = value.get("components")
    for child in children if isinstance(children, list) else []:
        found.update(full_calculation_ids(child))
    return found


def has_explicit_correction(calculations, expected):
    """Validate recorded links independently; a new correct number alone is insufficient."""
    if not isinstance(calculations, list):
        return False
    identifiers = [c.get("calculation_id") for c in calculations if isinstance(c, dict)]
    for index, original in enumerate(calculations):
        if not isinstance(original, dict) or original.get("review_status") != "superseded":
            continue
        original_id = original.get("calculation_id")
        if not isinstance(original_id, str) or not re.fullmatch(r"[0-9a-f]{32}", original_id) or identifiers.count(original_id) != 1:
            continue
        for corrected in calculations[index + 1:]:
            if not isinstance(corrected, dict) or corrected.get("review_status") != "corrected":
                continue
            corrected_id = corrected.get("calculation_id")
            if not isinstance(corrected_id, str) or not re.fullmatch(r"[0-9a-f]{32}", corrected_id) or identifiers.count(corrected_id) != 1:
                continue
            if original.get("superseded_by") != corrected_id or corrected.get("supersedes_calculation_id") != original_id:
                continue
            reason = corrected.get("correction_reason")
            if not isinstance(reason, str) or not reason.strip() or original.get("correction_reason") != reason:
                continue
            matches = []
            for observed, wanted in ((original, expected["before"]), (corrected, expected["after"])):
                result = observed.get("result") or {}
                value = result.get("value")
                expected_value, observed_unit, expected_unit = wanted["value"], result.get("unit"), wanted["unit"]
                # The mistaken original must match literally. The correction may
                # express the same amount in yuan/wan/yi, with identical denominator.
                if observed is corrected and isinstance(observed_unit, str) and type(value) in (float, int):
                    old_unit = re.fullmatch(r"(亿元|万元|元)(.*)", observed_unit)
                    new_unit = re.fullmatch(r"(亿元|万元|元)(.*)", expected_unit)
                    if old_unit and new_unit:
                        scales = {"元": 1, "万元": 10000, "亿元": 100000000}
                        value *= scales[old_unit[1]]
                        expected_value *= scales[new_unit[1]]
                        observed_unit, expected_unit = old_unit[2], new_unit[2]
                matches.append(not observed.get("error") and observed.get("state") not in {"error", "failed", "running", "interrupted"}
                               and type(value) in (float, int) and math.isfinite(value)
                               and math.isclose(value, expected_value, abs_tol=1e-9, rel_tol=0)
                               and observed_unit == expected_unit)
            if all(matches):
                return True
    return False


def latency_metrics(events):
    def first(predicate, after=-1):
        return next((e["elapsed_seconds"] for i, e in enumerate(events) if i > after and predicate(e)), None)
    last_tool = max((i for i, e in enumerate(events) if e.get("type") == "activity"), default=-1)
    post_tool_delta = first(lambda e: e.get("type") == "delta" and bool(e.get("text")), last_tool)
    done = first(lambda e: e.get("type") == "done")
    final_delta = post_tool_delta if done is not None else None
    return {
        "first_public_event_seconds": first(lambda e: e.get("type") != "heartbeat"),
        "first_tool_activity_seconds": first(lambda e: e.get("type") == "activity"),
        "first_visible_delta_seconds": first(lambda e: e.get("type") == "delta" and bool(e.get("text"))),
        "first_post_tool_delta_seconds": post_tool_delta,
        "partial_answer_delta_seconds": post_tool_delta if done is None else None,
        "first_final_answer_delta_seconds": final_delta,
        "answer_available_seconds": final_delta if final_delta is not None else done,
        "done_seconds": done,
        "terminal_seconds": first(lambda e: e.get("type") in {"done", "error"}),
        "error_seconds": first(lambda e: e.get("type") == "error"),
        "final_answer_metric_rule": "completed turns only: first nonempty delta after last public tool activity, with done fallback; partial streams ending without done are measured separately",
    }


def db_fingerprint(data):
    path = Path(data) / "gep.sqlite"
    if not path.exists():
        return None
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        result = {}
        for table in FORMAL_TABLES:
            rows = db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            result[table] = {"count": len(rows), "sha256": hashlib.sha256(json.dumps(rows, ensure_ascii=False, default=str).encode()).hexdigest()}
        return result


def check_turn(spec, events, trace, report, prior_calls=(), spatial_maps=()):
    checks = []
    def add(name, passed, **detail):
        checks.append({"check": name, "passed": bool(passed), **detail})
    terminal = next((e for e in reversed(events) if e.get("type") in {"done", "error"}), {})
    answer = terminal.get("text", "")
    add("transport_completed", terminal.get("type") == "done")
    add("persisted_answer_matches", bool(trace) and trace.get("answer") == answer and trace.get("status") == "complete")
    calls = trace.get("tool_calls", []) if trace else []
    completed = [c for c in calls if c.get("phase") == "end" and not
                 (isinstance(decode_payload(c.get("result")), dict) and decode_payload(c.get("result")).get("error"))]
    oracle = spec.get("oracle", {})
    past_success = [c for c in prior_calls if c.get("phase") == "end" and not
                    (isinstance(decode_payload(c.get("result")), dict) and decode_payload(c.get("result")).get("error"))]
    tool_evidence = completed + (past_success if oracle.get("tool_evidence_scope") == "session" else [])
    names = [c.get("name", "") for c in tool_evidence]
    evidence_calls = completed + (past_success if oracle.get("money_evidence_scope") == "session" else [])
    numbers = [number for c in evidence_calls for number in money_values(decode_payload(c.get("result")))]
    for expected in oracle.get("tool_money_yuan", []):
        add("independent_money_value", any(math.isclose(expected, v, rel_tol=0, abs_tol=oracle.get("money_absolute_tolerance_yuan", .01)) for v in numbers), expected_yuan=expected, observed_yuan=numbers,
            evidence_scope=oracle.get("money_evidence_scope", "turn"), note="Structured value/unit evidence only; final-answer meaning requires independent review")
    for alternatives in oracle.get("tools_any", []):
        add("required_tool_group", any(any(name.endswith(a) for a in alternatives) for name in names), alternatives=alternatives, observed=names)
    detail_calls = completed + (past_success if oracle.get("evidence_scope") == "session" else [])
    detail_ids = set()
    for call in detail_calls:
        if call.get("name", "").endswith("recalculate_result"):
            detail_ids.update(full_calculation_ids(decode_payload(call.get("result"))))
    for identifier in oracle.get("full_calculation_result_ids", []):
        add("complete_calculation_detail_retained", identifier in detail_ids, expected_result_id=identifier,
            evidence_scope=oracle.get("evidence_scope", "turn"), observed_result_ids=sorted(detail_ids))
    if "correction_chain" in oracle:
        add("explicit_same_turn_correction_chain", has_explicit_correction(trace.get("calculations"), oracle["correction_chain"]),
            note="Both ordered records, reciprocal unique IDs, matching reasons, states and exact typed units required; not inferred from final prose.")
    if oracle.get("no_network"):
        add("no_network_requested", not any(c.get("name", "").endswith(("web_search", "web_fetch", "fetch_url")) for c in calls))
    if "report" in oracle:
        add("actual_report_delivery", bool(report and report.get("verified")) == oracle["report"], observed=bool(report))
    if oracle.get("report_format"):
        add("requested_report_format", bool(report) and report.get("format") == oracle["report_format"], expected=oracle["report_format"], observed=report.get("format") if report else None)
    for code, expected in oracle.get("spatial_areas_ha", {}).items():
        areas = [row for call in completed if call.get("name", "").endswith("analyze_xuannv")
                 for row in decode_payload(call.get("result")).get("areas", []) if row.get("class_code") == code]
        add("independent_spatial_area", any(math.isclose(row.get("horizontal_area_hm2", -1), expected, rel_tol=0, abs_tol=1e-8) for row in areas), class_code=code, expected_ha=expected, observed_ha=[r.get("horizontal_area_hm2") for r in areas])
    if oracle.get("spatial_map"):
        add("actual_private_spatial_map_delivery", bool(spatial_maps) and all(m.get("verified") for m in spatial_maps),
            evidence=list(spatial_maps), note="Same-browser actual PNG download, signature, dimensions, SHA256 and outsider 404; a URL alone does not pass.")
    for expected in oracle.get("answer_numbers", []):
        observed = [float(n) for n in re.findall(r"(?<![A-Za-z0-9_.])[-+]?\d+(?:\.\d+)?", answer.replace(",", "").replace("，", ""))]
        add("answer_number_present_not_semantic_proof", any(math.isclose(expected, n, abs_tol=.011, rel_tol=0) for n in observed), expected=expected)
    return checks


def download_spatial_maps(client, outsider, trace, directory, turn):
    from PIL import Image

    maps, seen = [], set()
    for event in trace.get("events", []):
        image = (event.get("remote_sensing") or {}).get("image") or {}
        url = image.get("url")
        if not isinstance(url, str) or url in seen:
            continue
        if not url.startswith("/api/xuannv/records/") or not url.endswith("/map.png"):
            raise ValueError("Unexpected spatial map artifact path")
        seen.add(url)
        response = client.get(url)
        response.raise_for_status()
        content = response.content
        signature = content[:8] == b"\x89PNG\r\n\x1a\n" and content[12:16] == b"IHDR"
        width, height = struct.unpack(">II", content[16:24]) if signature and len(content) >= 24 else (0, 0)
        dimensions = width > 0 and height > 0 and (width, height) == (image.get("width"), image.get("height"))
        decodable = False
        try:
            with Image.open(io.BytesIO(content)) as png:
                if png.format == "PNG":
                    png.verify()
                    decodable = True
        except (OSError, ValueError, SyntaxError):
            pass
        private = outsider.get(url).status_code == 404
        name = f"map-{turn}-{len(maps)}.png"
        (directory / name).write_bytes(content)
        maps.append({"url": url, "file": name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                     "png_signature": signature, "decodable_png": decodable,
                     "width": width, "height": height, "dimensions_match": dimensions,
                     "private": private, "verified": signature and decodable and dimensions and private})
    return maps


def download_report(client, outsider, terminal, directory, turn):
    report = terminal.get("report")
    if not report:
        return None
    response = client.get(report["download_url"])
    response.raise_for_status()
    checksum = hashlib.sha256(response.content).hexdigest()
    manifest_response = client.get(f"/api/reports/{report['id']}/manifest")
    manifest_response.raise_for_status()
    manifest = manifest_response.json()
    content_type = response.headers.get("content-type", "")
    is_docx = "wordprocessingml" in content_type or response.content.startswith(b"PK")
    extension = "docx" if is_docx else "html"
    (directory / f"report-{turn}.{extension}").write_bytes(response.content)
    dump(directory / f"manifest-{turn}.json", manifest)
    if is_docx:
        with ZipFile(io.BytesIO(response.content)) as archive:
            text = archive.read("word/document.xml").decode()
    else:
        text = response.text
    private = outsider.get(report["download_url"]).status_code == 404
    snapshot_body = {k: v for k, v in manifest.items() if k != "snapshot_sha256"}
    snapshot_digest = hashlib.sha256(json.dumps(snapshot_body, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
    snapshot_verified = snapshot_digest == manifest.get("snapshot_sha256")
    verified = checksum == report.get("sha256") and private and len(text) > 100 and bool(manifest) and snapshot_verified
    return {"id": report["id"], "sha256": checksum, "bytes": len(response.content), "format": extension,
            "private": private, "verified": verified, "snapshot_verified": snapshot_verified, "has_sources": "来源" in text,
            "has_205_94": "205.94" in text, "manifest_result_count": len(manifest.get("results", []))}


def run_case(case, base, output, timeout):
    directory = output / case["id"]
    directory.mkdir(parents=True, exist_ok=True)
    all_events, records, prior_calls = [], [], []
    session = "optimization-" + uuid4().hex
    with httpx.Client(base_url=base, trust_env=False, timeout=timeout) as client, httpx.Client(base_url=base, trust_env=False, timeout=30) as outsider:
        client.get("/api/access").raise_for_status()
        for turn, spec in enumerate(case["turns"]):
            started = time.monotonic()
            events, trace, report, spatial_maps = [], {}, None, []
            exception = None
            try:
                with client.stream("POST", "/api/chat", json={"message": spec["prompt"], "region": case.get("region", "海淀"),
                                   "year": case.get("year", 2025), "session_id": session}) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        event = {**json.loads(line[6:]), "elapsed_seconds": round(time.monotonic() - started, 4)}
                        events.append(event)
                        all_events.append({**event, "turn": turn})
                terminal = next((e for e in reversed(events) if e.get("type") in {"done", "error"}), {})
                if terminal.get("analysis_url"):
                    response = client.get(terminal["analysis_url"] + "/trace")
                    response.raise_for_status()
                    trace = response.json()
                    dump(directory / f"trace-{turn}.json", trace)
                    private = outsider.get(terminal["analysis_url"]).status_code == 404
                else:
                    private = False
                report = download_report(client, outsider, terminal, directory, turn)
                if spec.get("oracle", {}).get("spatial_map"):
                    spatial_maps = download_spatial_maps(client, outsider, trace, directory, turn)
            except Exception as exc:
                exception = f"{type(exc).__name__}: {exc}"
                terminal = next((e for e in reversed(events) if e.get("type") in {"done", "error"}), {})
                private = False
            checks = check_turn(spec, events, trace, report, prior_calls, spatial_maps)
            checks.append({"check": "private_analysis", "passed": private})
            if exception:
                checks.append({"check": "runner_completed", "passed": False, "error": exception})
            calls = trace.get("tool_calls", [])
            prior_calls.extend(calls)
            tool_summary = [{"name": c.get("name"), "phase": c.get("phase"), "duration_seconds": c.get("duration_seconds"),
                             "error": c.get("error") or (decode_payload(c.get("result")) or {}).get("error")}
                            for c in calls if c.get("phase") in {"end", "error"} and isinstance(decode_payload(c.get("result")), dict)]
            record = {"turn": turn, "prompt": spec["prompt"], "answer": terminal.get("text", terminal.get("message", "")),
                      "outcome": terminal.get("type", "incomplete"), "timing": latency_metrics(events),
                      "wall_seconds_including_verification": round(time.monotonic()-started, 4), "tools": tool_summary,
                      "report": report, "spatial_maps": spatial_maps, "checks": checks, "automatic_checks_passed": all(c["passed"] for c in checks),
                      "semantic_review": {"status": "pending_independent_review", "criteria": spec.get("review", [])}}
            record["timing"]["completed_tool_duration_sum_seconds"] = round(sum(c["duration_seconds"] for c in tool_summary if isinstance(c.get("duration_seconds"), (int, float))), 4)
            record["tool_error_count"] = sum(c["phase"] == "error" or bool(c.get("error")) for c in tool_summary)
            records.append(record)
            dump(directory / "events.json", all_events)
            dump(directory / "turns.json", records)
            print(f"{case['id']} turn={turn} outcome={record['outcome']} seconds={record['timing']['done_seconds']} checks={record['automatic_checks_passed']}", flush=True)
            if terminal.get("type") != "done":
                break
    result = {"id": case["id"], "category": case["category"], "turns": records,
              "expected_turn_count": len(case["turns"]), "complete": len(records) == len(case["turns"])}
    dump(directory / "result.json", result)
    return result


def distribution(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"count": 0}
    return {"count": len(values), "min": values[0], "median": round(statistics.median(values), 4),
            "p90": values[max(0, math.ceil(.9 * len(values))-1)], "p95": values[max(0, math.ceil(.95 * len(values))-1)], "max": values[-1]}


def reported_model_usage(log_text):
    rows = [tuple(map(int, match.groups())) for match in re.finditer(
        r"LLM usage: input=(\d+) output=(\d+) cache_read=(\d+) cache_write=(\d+) source=reported", log_text)]
    return {"reported_requests": len(rows), **{key: sum(row[index] for row in rows) for index, key in enumerate(
        ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"))},
        "note": "Provider-reported successful response usage only; failed/unreported attempts are not inferred. Not a billing calculation."}


def retained_case_results(output):
    """Include completed incremental turns if a runner is interrupted mid-case."""
    planned_path = output / "cases.json"
    planned = {c["id"]: c for c in json.loads(planned_path.read_text())} if planned_path.exists() else {}
    results = []
    for directory in sorted(p for p in output.iterdir() if p.is_dir()):
        if (directory / "result.json").exists():
            results.append(json.loads((directory / "result.json").read_text()))
        elif (directory / "turns.json").exists():
            case = planned.get(directory.name, {})
            results.append({"id": directory.name, "category": case.get("category"),
                            "turns": json.loads((directory / "turns.json").read_text()),
                            "expected_turn_count": len(case.get("turns", [])), "complete": False,
                            "recovered_from_incremental_records": True})
    return results


def summarize(output):
    results = retained_case_results(output)
    turns = [t for r in results for t in r["turns"]]
    planned = json.loads((output / "cases.json").read_text()) if (output / "cases.json").exists() else []
    missing = max(0, sum(len(c["turns"]) for c in planned) - len(turns))
    interrupted = any(r.get("recovered_from_incremental_records") for r in results)
    summary = {"cases": len(results), "turns": len(turns), "planned_cases": len(planned),
               "planned_turns": sum(len(c["turns"]) for c in planned),
               "unrecorded_planned_turns": missing,
               "unattempted_turns": None if interrupted else missing,
               "incomplete_case_records": [r["id"] for r in results if not r.get("complete")],
               "completed_turns": sum(t["outcome"] == "done" for t in turns), "error_turns": sum(t["outcome"] != "done" for t in turns),
               "automatic_pass_turns": sum(t["automatic_checks_passed"] for t in turns),
               "semantic_pass_turns": sum(t["semantic_review"]["status"] == "passed" for t in turns),
               "semantic_pending_turns": sum(t["semantic_review"]["status"] == "pending_independent_review" for t in turns),
               "timing": {key: distribution([t["timing"].get(key) for t in turns]) for key in
                          ("first_public_event_seconds", "first_tool_activity_seconds", "first_visible_delta_seconds", "first_post_tool_delta_seconds", "partial_answer_delta_seconds", "first_final_answer_delta_seconds", "answer_available_seconds", "done_seconds", "terminal_seconds", "error_seconds", "completed_tool_duration_sum_seconds")},
               "failures": [{"case": r["id"], "turn": t["turn"], "checks": [c for c in t["checks"] if not c["passed"]]} for r in results for t in r["turns"] if not t["automatic_checks_passed"]],
               "note": "Completion and numeric/structural checks do not prove semantic correctness. Pending independent semantic review is not counted as a pass. This campaign uses independent test-agent review, not human business approval. done_seconds describes successful turns only; terminal_seconds includes recorded failures. Unrecorded planned turns are not passes; after a runner interruption their actual attempt status is unknown from incremental client records alone. Server usage can include an interrupted request without a client terminal record."}
    formal_path = output / "formal_database.json"
    summary["formal_database_unchanged"] = json.loads(formal_path.read_text()).get("unchanged") if formal_path.exists() else None
    summary["automatic_gate_passed"] = bool(planned) and summary["automatic_pass_turns"] == summary["planned_turns"] and summary["formal_database_unchanged"] is True
    server_log = output / "server.log"
    if server_log.exists():
        summary["reported_model_usage"] = reported_model_usage(server_log.read_text(errors="replace"))
    dump(output / "summary.json", summary)
    return summary


def compare_runs(baseline, candidate):
    """Compare only identical prompts at matching conversation positions."""
    def index(path):
        return {(r["id"], t["turn"]): t for r in retained_case_results(path) for t in r["turns"]}
    left, right = index(baseline), index(candidate)
    pairs = []
    for key in sorted(left.keys() & right.keys()):
        a, b = left[key], right[key]
        if a["prompt"] != b["prompt"]:
            continue
        pairs.append({"case": key[0], "turn": key[1], "baseline_outcome": a["outcome"], "candidate_outcome": b["outcome"],
                      "baseline_automatic_checks": a["automatic_checks_passed"], "candidate_automatic_checks": b["automatic_checks_passed"],
                      "baseline_timing": a["timing"], "candidate_timing": b["timing"]})
    return {"matched_turns": len(pairs), "pairs": pairs,
            "baseline": {k: distribution([p["baseline_timing"].get(k) for p in pairs]) for k in ("answer_available_seconds", "done_seconds", "terminal_seconds")},
            "candidate": {k: distribution([p["candidate_timing"].get(k) for p in pairs]) for k in ("answer_available_seconds", "done_seconds", "terminal_seconds")},
            "note": "Same prompts and conversation positions; single observations per condition. Provider load, network and generation variance remain uncontrolled; no universal latency guarantee or semantic accuracy claim."}


def recheck_run(output, cases_path):
    """Write an additional checker revision; never rewrite original run records."""
    specs = {c["id"]: c for c in json.loads(cases_path.read_text())}
    turns = []
    for result in retained_case_results(output):
        directory = output / result["id"]
        events = json.loads((directory / "events.json").read_text())
        prior_calls = []
        for record in result["turns"]:
            turn = record["turn"]
            spec = specs[result["id"]]["turns"][turn]
            if record["prompt"] != spec["prompt"]:
                raise ValueError("Cannot apply revised oracle to a different prompt")
            trace_path = directory / f"trace-{turn}.json"
            trace = json.loads(trace_path.read_text()) if trace_path.exists() else {}
            turn_events = [e for e in events if e["turn"] == turn]
            checks = check_turn(spec, turn_events, trace, record.get("report"), prior_calls, record.get("spatial_maps", []))
            prior_calls.extend(trace.get("tool_calls", []))
            turns.append({"case": result["id"], "turn": turn, "checks": checks, "timing": latency_metrics(turn_events),
                          "passed": all(c["passed"] for c in checks), "original_automatic_passed": record["automatic_checks_passed"]})
    return {"schema": "independent-checker-revision-2", "source_run": str(output),
            "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
            "turns": turns, "passed_turns": sum(t["passed"] for t in turns),
            "terminal_timing_including_failures": distribution([t["timing"]["terminal_seconds"] for t in turns]),
            "note": "Offline recheck of retained tool evidence and recorded delivery; no new model or HTTP requests. Original evidence and original checker decisions remain untouched; semantic review is separate."}


def paired_schedule(cases, repeats, seed):
    """Balanced adjacent A/B pairs, shuffled deterministically, one request at a time."""
    if any(len(case["turns"]) != 1 for case in cases):
        raise ValueError("Paired latency probes must have exactly one turn per case")
    rng = random.Random(seed)
    repeated = [{**case, "id": f"{case['id']}__r{repeat+1}", "original_case_id": case["id"], "repeat": repeat+1}
                for repeat in range(repeats) for case in cases]
    ordered = list(repeated)
    rng.shuffle(ordered)
    schedule = []
    for case in ordered:
        conditions = ["baseline", "candidate"]
        rng.shuffle(conditions)
        schedule.extend({"condition": condition, "case_id": case["id"]} for condition in conditions)
    return repeated, schedule


def provider_turn_blocks(log_text):
    """Attribute server log telemetry only when complete sequential turns align."""
    blocks, active = [], None
    for line in log_text.splitlines():
        if "nanobot.agent.loop:_restore_turn:" in line and "Processing message from api:user:" in line:
            if active is not None:
                raise ValueError("Overlapping provider turn logs; cannot attribute retries safely")
            active = {"started_at_utc": line[:23], "lines": []}
        if active is not None:
            active["lines"].append(line)
            if "nanobot.agent.loop:_log_turn_completion:" in line and "Turn completed channel=api" in line:
                lines = active.pop("lines")
                retry_lines = [s for s in lines if "nanobot.providers.base:_run_with_retry:" in s]
                active.update(ended_at_utc=line[:23], retry_count=sum("retrying in" in s for s in retry_lines),
                              retry_exhaustions=sum("giving up" in s for s in retry_lines),
                              overload_retry_count=sum("retrying in" in s and "engine_overloaded_error" in s for s in retry_lines),
                              usage=reported_model_usage("\n".join(lines)))
                blocks.append(active)
                active = None
    if active is not None:
        raise ValueError("Unfinished provider turn logs; retry attribution would be incomplete")
    return blocks


def stratify_paired(output):
    schedule = json.loads((output / "schedule.json").read_text())["requests"]
    observed = {"baseline": {}, "candidate": {}}
    for condition in observed:
        directory = output / condition
        expected = [row["case_id"] for row in schedule if row["condition"] == condition]
        blocks = provider_turn_blocks((directory / "server.log").read_text(errors="replace"))
        if len(expected) != len(blocks):
            raise ValueError(f"{condition}: {len(expected)} scheduled probes but {len(blocks)} provider blocks; cannot infer attribution")
        for case_id, block in zip(expected, blocks):
            record = json.loads((directory / case_id / "turns.json").read_text())[0]
            trace = json.loads((directory / case_id / "trace-0.json").read_text())
            observed[condition][case_id] = {**block, "timing": record["timing"], "outcome": record["outcome"],
                                            "tool_calls": sum(c.get("phase") == "start" for c in trace.get("tool_calls", [])),
                                            "tool_errors": record.get("tool_error_count", 0), "answer_chars": len(record["answer"])}
    pairs = [{"case_id": case_id, "baseline": observed["baseline"][case_id], "candidate": observed["candidate"][case_id]}
             for case_id in observed["baseline"]]
    clean = [p for p in pairs if all(p[c]["retry_count"] == 0 and p[c]["retry_exhaustions"] == 0 for c in observed)]
    def stats(rows):
        return {condition: {"pairs": len(rows), "completed": sum(p[condition]["outcome"] == "done" for p in rows),
                            "retry_count": sum(p[condition]["retry_count"] for p in rows),
                            "retry_exhaustions": sum(p[condition]["retry_exhaustions"] for p in rows),
                            "tool_calls": sum(p[condition]["tool_calls"] for p in rows),
                            "tool_errors": sum(p[condition]["tool_errors"] for p in rows),
                            "usage": {key: sum(p[condition]["usage"][key] for p in rows) for key in
                                      ("reported_requests", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")},
                            "timing": {key: distribution([p[condition]["timing"].get(key) for p in rows]) for key in
                                       ("first_public_event_seconds", "first_final_answer_delta_seconds", "answer_available_seconds", "done_seconds", "terminal_seconds")}}
                for condition in observed}
    return {"schema_version": "1.0", "all_pairs": stats(pairs), "pairs_without_recorded_provider_retry": stats(clean),
            "pairs": pairs, "method": "One request at a time; adjacent randomized condition order. Complete provider turn blocks match the persisted schedule exactly before attribution.",
            "limitations": ["No recorded retry does not eliminate provider load or network variation.",
                            "Usage only includes provider-reported successful responses, not inferred cost of failed requests.",
                            "Twelve matched pairs are a small observational sample, not a universal service-level guarantee."]}


def run_paired(args, cases):
    repeated, schedule = paired_schedule(cases, args.ab_repeats, args.ab_seed)
    by_id = {case["id"]: case for case in repeated}
    directories = {condition: args.output / condition for condition in ("baseline", "candidate")}
    for directory in directories.values():
        directory.mkdir(parents=True)
        dump(directory / "cases.json", repeated)
    dump(args.output / "schedule.json", {"seed": args.ab_seed, "repeats": args.ab_repeats, "concurrency": 1,
                                          "strategy": "shuffle probe/repetition pairs, then randomize condition order within each adjacent pair", "requests": schedule})
    with isolated_server(args.ab_source, directories["baseline"], args.assets) as baseline, isolated_server(args.source, directories["candidate"], args.assets) as candidate:
        deployments = {"baseline": baseline, "candidate": candidate}
        before = {condition: db_fingerprint(data) for condition, (_, data) in deployments.items()}
        for condition, fingerprint in before.items():
            dump(directories[condition] / "formal_database_before.json", fingerprint)
        for item in schedule:
            condition = item["condition"]
            print(f"Paired probe {item['case_id']} condition={condition}", flush=True)
            try:
                run_case(by_id[item["case_id"]], deployments[condition][0], directories[condition], args.timeout)
            except Exception as exc:
                dump(directories[condition] / item["case_id"] / "runner_error.json", {"error": f"{type(exc).__name__}: {exc}"})
        for condition, (_, data) in deployments.items():
            after = db_fingerprint(data)
            dump(directories[condition] / "formal_database.json", {"before": before[condition], "after": after, "unchanged": before[condition] == after})
    summaries = {condition: summarize(directory) for condition, directory in directories.items()}
    comparison = compare_runs(directories["baseline"], directories["candidate"])
    comparison["schedule"] = {"seed": args.ab_seed, "repeats": args.ab_repeats, "concurrency": 1}
    comparison["summaries"] = summaries
    dump(args.output / "paired-comparison.json", comparison)
    print(json.dumps({"matched_turns": comparison["matched_turns"], "baseline": comparison["baseline"], "candidate": comparison["candidate"],
                      "failed_turns": {k: v["error_turns"] for k, v in summaries.items()}}, ensure_ascii=False, indent=2))
    return all(summary["automatic_gate_passed"] for summary in summaries.values())


@contextmanager
def isolated_server(source, output, assets, port=0):
    source, output, assets = source.resolve(), output.resolve(), assets.resolve()
    instance = output / "instance"
    instance.mkdir(parents=True, mode=0o700)
    data = output / "data"
    config = json.loads((source / "deploy/nanobot-config.json").read_text().replace("${GEP_HOME}", str(instance)).replace("${GEP_ROOT}", str(source)))
    config["agents"]["defaults"]["dream"]["enabled"] = False
    xuannv_python = os.environ.get("GEP_XUANNV_PYTHON", str(ROOT.parent / "gep_xuannv_env/bin/python"))
    mcp = config["tools"]["mcpServers"]["gep"]
    mcp["command"] = sys.executable
    mcp.setdefault("env", {}).update(GEP_DATA=str(data), GEP_XUANNV_ROOT=str(assets), GEP_XUANNV_PYTHON=xuannv_python, PYTHONPATH=str(source))
    config_path = instance / "config.json"
    dump(config_path, config)
    config_path.chmod(0o600)
    env = {**os.environ, "GEP_CONFIG": str(config_path), "GEP_DATA": str(data), "GEP_XUANNV_ROOT": str(assets), "GEP_XUANNV_PYTHON": xuannv_python, "PYTHONPATH": str(source)}
    if not port:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with (output / "server.log").open("w") as log:
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "gep_web.app:app", "--host", "127.0.0.1", "--port", str(port)],
                                   cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            with httpx.Client(trust_env=False, timeout=3) as client:
                for _ in range(90):
                    if process.poll() is not None:
                        raise RuntimeError("isolated server exited; inspect server.log")
                    try:
                        response = client.get(base + "/api/health")
                        if response.status_code == 200 and response.json().get("agent_status") == "ready":
                            break
                    except (httpx.HTTPError, ValueError):
                        pass
                    time.sleep(1)
                else:
                    raise TimeoutError("isolated server warmup timed out")
            dump(output / "deployment.json", {"base": base, "source": str(source), "data": str(data), "assets": str(assets),
                 "model": config["agents"]["defaults"].get("model"), "reasoning_effort": config["agents"]["defaults"].get("reasoningEffort"),
                 "source_sha256": {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest() for sub in ("gep_web", "gep_core", "skills") for p in sorted((source/sub).rglob("*")) if p.is_file() and "__pycache__" not in str(p)}})
            yield base, data
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", type=Path, default=ROOT / "tests/acceptance/optimization_cases.json")
    parser.add_argument("--assets", type=Path, default=ROOT / "data/external/xuannv_haidian_gep")
    parser.add_argument("--suite", choices=["baseline", "full"], default="full")
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--summarize", action="store_true")
    parser.add_argument("--recheck", action="store_true", help="Write additional offline checker evidence without changing original results")
    parser.add_argument("--compare-baseline", type=Path, help="After a run or with --summarize, compare identical prompts only")
    parser.add_argument("--ab-source", type=Path, help="Frozen baseline checkout for randomized adjacent A/B probes; --source is candidate")
    parser.add_argument("--ab-repeats", type=int, default=2)
    parser.add_argument("--ab-seed", type=int, default=20261126)
    parser.add_argument("--stratify-ab", action="store_true", help="Offline paired retry/tool/token attribution from the fixed single-request schedule")
    args = parser.parse_args()
    if args.stratify_ab:
        result = stratify_paired(args.output)
        dump(args.output / "paired-stratified.json", result)
        print(json.dumps({"all_pairs": result["all_pairs"], "pairs_without_recorded_provider_retry": result["pairs_without_recorded_provider_retry"]}, ensure_ascii=False, indent=2))
        return
    if args.recheck:
        revised = recheck_run(args.output, args.cases)
        dump(args.output / "checks-revision-2.json", revised)
        print(json.dumps({"rechecked": len(revised["turns"]), "passed": revised["passed_turns"]}))
        raise SystemExit(0 if revised["passed_turns"] == len(revised["turns"]) else 1)
    if args.summarize:
        print(json.dumps(summarize(args.output), ensure_ascii=False, indent=2))
        if args.compare_baseline:
            dump(args.output / "comparison.json", compare_runs(args.compare_baseline, args.output))
        return
    if os.environ.get("GEP_RUN_LIVE_PRODUCT") != "1":
        parser.error("Set GEP_RUN_LIVE_PRODUCT=1 for real model requests.")
    if args.output.exists():
        parser.error("Use a fresh output directory; retained failed runs must not be overwritten.")
    if not 1 <= args.workers <= 4:
        parser.error("workers must be between 1 and 4")
    if args.ab_source and (args.workers != 1 or not 1 <= args.ab_repeats <= 10):
        parser.error("Paired probes require --workers 1 and 1..10 repetitions")
    cases = json.loads(args.cases.read_text())
    if args.ids:
        cases = [c for c in cases if c["id"] in args.ids]
        if set(args.ids) != {c["id"] for c in cases}:
            parser.error("unknown case ID")
    if args.suite == "baseline":
        cases = [{**c, "turns": c["turns"][:c["baseline_turns"]]} for c in cases if c.get("baseline_turns")]
    if not cases:
        parser.error("no cases selected")
    if args.ab_source and any(len(c["turns"]) != 1 for c in cases):
        parser.error("Paired probes need a case file with exactly one turn per case")
    args.output.mkdir(parents=True, mode=0o700)
    runner_source = Path(__file__).read_bytes()
    (args.output / "runner-source.py").write_bytes(runner_source)
    dump(args.output / "cases.json", cases)
    multiplier = args.ab_repeats * 2 if args.ab_source else 1
    dump(args.output / "run.json", {"started_at": datetime.now(timezone.utc).isoformat(), "workers": args.workers, "suite": "paired_ab" if args.ab_source else args.suite,
                                  "planned_cases": len(cases) * multiplier, "planned_turns": sum(len(c["turns"]) for c in cases) * multiplier,
                                  "runner_sha256": hashlib.sha256(runner_source).hexdigest(),
                                  "case_file_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest()})
    if args.ab_source:
        raise SystemExit(0 if run_paired(args, cases) else 1)
    with isolated_server(args.source, args.output, args.assets) as (base, data):
        before = db_fingerprint(data)
        dump(args.output / "formal_database_before.json", before)
        print(f"Isolated server ready: {base}; {sum(len(c['turns']) for c in cases)} planned turns", flush=True)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_case, c, base, args.output, args.timeout): c["id"] for c in cases}
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    dump(args.output / futures[future] / "runner_error.json", {"error": f"{type(exc).__name__}: {exc}"})
        after = db_fingerprint(data)
        dump(args.output / "formal_database.json", {"before": before, "after": after, "unchanged": before == after})
    summary = summarize(args.output)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.compare_baseline:
        dump(args.output / "comparison.json", compare_runs(args.compare_baseline, args.output))
    raise SystemExit(0 if summary["automatic_gate_passed"] else 1)


if __name__ == "__main__":
    main()
