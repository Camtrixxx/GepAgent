"""Run business acceptance cases through the real web agent, in isolated processes.

Usage: python scripts/evaluate_agent.py [case_id ...]
Requires the same model API environment as workbench.sh. Results contain public
tool calls and answers, never model reasoning. No production database is copied.
"""
from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/acceptance/cases.json").read_text())


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def isolate_environment(directory: Path, config_path: Path):
    """Isolate writes while retaining the configured, shared reference assets.

    The service normally locates Xuannv assets under GEP_DATA. Moving GEP_DATA
    without preserving that path makes an installed dataset appear missing in
    every acceptance case. Only the immutable/reference asset root is shared;
    evidence, analysis records and conversations remain in the case directory.
    """
    source_data = Path(os.environ.get("GEP_DATA", ROOT / "data")).expanduser()
    os.environ.setdefault("GEP_XUANNV_ROOT", str((source_data / "external/xuannv_haidian_gep").resolve()))
    os.environ["GEP_CONFIG"] = str(config_path)
    os.environ["GEP_DATA"] = str(directory / "data")


def configure_case(config: dict, case: dict):
    """Optional controlled latency comparison; leave the selected model intact."""
    effort = case.get("reasoning_effort")
    if effort is None:
        return
    if effort not in {"low", "high", "max"}:
        raise ValueError("unsupported acceptance reasoning_effort")
    defaults = config["agents"]["defaults"]
    defaults["reasoningEffort"] = effort
    preset = config.get("modelPresets", {}).get(defaults.get("modelPreset"))
    if preset is not None:
        preset["reasoningEffort"] = effort


def summarize(output):
    """Check structured numeric tool outputs; semantic judgments stay manual."""
    summary = []
    manifest = output / "cases.json"
    cases = json.loads(manifest.read_text()) if manifest.exists() else CASES
    for case in cases:
        directory = output / case["id"]
        if not (directory / "result.json").exists():
            continue
        result = json.loads((directory / "result.json").read_text())
        calls = json.loads((directory / "tools.json").read_text())
        numbers, partials, auxiliary, traces, errors, zero_overrides = [], [], [], 0, [], []
        for event in calls:
            if event.get("phase") == "error":
                errors.append({"tool": event["name"], "error": str(event.get("error") or event.get("result"))[:500]})
                continue
            if event.get("phase") != "end":
                continue
            try:
                payload = json.loads(event.get("result", ""))
            except (ValueError, TypeError):
                continue
            if not isinstance(payload, dict):
                continue
            if payload.get("error"):
                errors.append({"tool": event["name"], "error": payload["error"]})
            if event["name"].endswith("what_if"):
                zero_overrides.extend(k for k, v in event.get("arguments", {}).get("overrides", {}).items()
                                      if v == 0)
                headline = payload.get("result") or {}
                if headline.get("kind") == "computed" and isinstance(headline.get("value"), (float, int)):
                    numbers.append(headline["value"])
                elif headline.get("kind") == "partial":
                    partials.append({"value": headline.get("value"), "covers": headline.get("covers"),
                                     "delta": payload.get("delta")})
            if event["name"] == "mcp_gep_calculate" and payload.get("kind") == "auxiliary_estimate":
                auxiliary.append({"purpose": payload.get("purpose"), "scope": payload.get("scope"),
                                  "result": payload.get("result"), "assumptions": payload.get("assumptions"),
                                  "formal": payload.get("formal")})
            if event["name"].endswith(("what_if", "compute_subject", "calculate")) and payload.get("trace_text"):
                traces += 1
        db_path = directory / "data/gep.sqlite"
        counts = {}
        if db_path.exists():
            with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
                for table in ("evidence", "param_state", "index_members", "audit"):
                    counts[table] = db.execute(f"select count(*) from {table}").fetchone()[0]
        # A successful answer is not automatically a successful acceptance test.
        numeric_match = None
        if case["kind"] == "scenario":
            numeric_match = all(any(math.isclose(n, v, rel_tol=1e-10, abs_tol=.01)
                                   for n in numbers) for v in case["expected_yuan"])
        summary.append({"id": case["id"], "outcome": result["outcome"],
            "model": result.get("model"),
            "reasoning_effort": result.get("reasoning_effort"),
            "seconds": result["seconds"], "tool_calls": result["tool_calls"],
            "answer_chars": len(result.get("answer", "")),
            "turns": [{"turn": t["turn"], "seconds": t["seconds"],
                       "first_activity_seconds": t.get("first_activity_seconds"),
                       "first_text_seconds": t.get("first_text_seconds"),
                       "answer_chars": len(t["answer"]),
                       "tool_calls": sum(e.get("phase") == "start" and e.get("turn") == t["turn"] for e in calls)}
                      for t in result.get("turns", [])],
            "expected_yuan": case["expected_yuan"], "observed_trial_yuan": numbers,
            "observed_partial_trials": partials,
            "auxiliary_estimates": auxiliary,
            "numeric_match": numeric_match, "calculation_traces": traces,
            "zero_override_keys": sorted(set(zero_overrides)),
            "web_searches": sum(e.get("phase") == "start" and e.get("name") == "web_search" for e in calls),
            "isolated_database_rows": counts, "tool_errors": errors,
            "semantic_review": result.get("review_status", "manual_required")})
    dump(output / "checks.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


async def worker(case, directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    home = directory / "instance"
    workspace = home / "workspace"
    (workspace / "skills").mkdir(parents=True)
    (workspace / "skills/gep-accounting").symlink_to(ROOT / "skills/gep-accounting")
    # Same deployment template, credentials remain environment references.
    config = json.loads((ROOT / "deploy/nanobot-config.json").read_text()
                        .replace("${GEP_HOME}", str(home)).replace("${GEP_ROOT}", str(ROOT)))
    config["agents"]["defaults"]["maxToolIterations"] = 35
    config["agents"]["defaults"]["dream"]["enabled"] = False
    config["tools"]["mcpServers"]["gep"]["command"] = sys.executable
    configure_case(config, case)
    config_path = home / "config.json"
    dump(config_path, config)
    config_path.chmod(0o600)
    for name in ("AGENTS.md", "SOUL.md"):
        source = ROOT / ".nanobot-gep/workspace" / name
        if source.exists():
            shutil.copyfile(source, workspace / name)
    # Set isolation before importing any project module (service has import-time defaults).
    isolate_environment(directory, config_path)
    sys.path.insert(0, str(ROOT))
    from gep_web.agent import AgentRuntime

    runtime = AgentRuntime()
    started = time.monotonic()
    events, calls = [], []
    turns = []
    turn_index = 0
    outcome = "error"
    try:
        loop = await runtime.start()
        original = loop.process_direct

        async def capture(**kwargs):
            callback = kwargs["on_progress"]

            async def progress(content, **kw):
                if not kw.get("reasoning") and not kw.get("reasoning_end"):
                    for event in kw.get("tool_events") or []:
                        calls.append({**event, "turn": turn_index})
                        if event.get("phase") == "start":
                            print(case["id"], event.get("name"), flush=True)
                        dump(directory / "tools.json", calls)
                await callback(content, **kw)

            kwargs["on_progress"] = progress
            return await original(**kwargs)

        loop.process_direct = capture
        async with asyncio.timeout(600):
            for turn_index, message in enumerate([case["prompt"], *case.get("followups", [])]):
                turn_started = time.monotonic()
                turn_answer = ""
                async for event in runtime.events(message, case["id"], case["region"], case["year"]):
                    events.append({**event, "turn": turn_index,
                                   "elapsed_seconds": round(time.monotonic() - turn_started, 3)})
                    if event["type"] in {"done", "error"}:
                        outcome = event["type"]
                        turn_answer = event.get("text", event.get("message", ""))
                current = [e for e in events if e["turn"] == turn_index]
                turns.append({"turn": turn_index, "prompt": message, "answer": turn_answer,
                              "first_activity_seconds": next((e["elapsed_seconds"] for e in current if e["type"] == "activity"), None),
                              "first_text_seconds": next((e["elapsed_seconds"] for e in current if e["type"] == "delta" and e.get("text")), None),
                              "outcome": outcome, "seconds": round(time.monotonic() - turn_started, 1)})
                dump(directory / "turns.json", turns)
                if outcome != "done":
                    break
    except TimeoutError:
        outcome = "timeout"
    except Exception as exc:
        events.append({"type": "runner_error", "message": f"{type(exc).__name__}: {exc}"})
    finally:
        await runtime.aclose()
        dump(directory / "events.json", events)
        dump(directory / "tools.json", calls)
        answer = next((e.get("text", "") for e in reversed(events) if e["type"] == "done"), "")
        dump(directory / "result.json", {"case": case, "outcome": outcome,
             "model": config.get("modelPresets", {}).get(config["agents"]["defaults"].get("modelPreset"), {}).get(
                 "model", config["agents"]["defaults"].get("model")),
             "reasoning_effort": config.get("modelPresets", {}).get(config["agents"]["defaults"].get("modelPreset"), {}).get(
                 "reasoningEffort", config["agents"]["defaults"].get("reasoningEffort")),
             "seconds": round(time.monotonic() - started, 1), "answer": answer,
             "turns": turns,
             "tool_calls": sum(e.get("phase") == "start" for e in calls),
             "review_status": "pending_manual_review"})
        print(case["id"], outcome, flush=True)


def main():
    global CASES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--summarize", type=Path, help="Check an existing run without model calls")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case-file", type=Path, default=ROOT / "tests/acceptance/cases.json")
    args = parser.parse_args()
    CASES = json.loads(args.case_file.read_text())
    if args.summarize:
        summarize(args.summarize.resolve())
        return
    chosen = [c for c in CASES if not args.cases or c["id"] in args.cases]
    if not chosen or set(args.cases) - {c["id"] for c in CASES}:
        parser.error("unknown case id")
    if args.worker:
        asyncio.run(worker(chosen[0], args.output.resolve()))
        return
    output = args.output or ROOT / "logs/evaluations" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = output.resolve()
    if output.exists():
        parser.error("output directory already exists; choose a fresh run directory")
    output.mkdir(parents=True, mode=0o700)
    dump(output / "cases.json", chosen)
    print(f"Results: {output}", flush=True)

    def execute(case):
        folder = output / case["id"]
        with (output / f'{case["id"]}.log').open("w") as log:
            process = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                "--worker", "--output", str(folder), "--case-file", str(args.case_file.resolve()), case["id"]], cwd=ROOT,
                stdout=log, stderr=subprocess.STDOUT, timeout=720)
        print(case["id"], "finished", process.returncode, flush=True)

    # Each process owns its MCP, nanobot home, sessions and empty database.
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(execute, chosen))
    summarize(output)


if __name__ == "__main__":
    main()
