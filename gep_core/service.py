"""Service layer: the only path from agent tools to the store.

Agent submits candidate evidence → grade() picks target state → validate() runs V-01～V-06
→ store applies verdict. Snapshots are fetched by the service itself, so a snippet can only
pass V-04 if it really occurs in content we downloaded or in a bundled standard text.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import unicodedata
from pathlib import Path

from . import calculator, engine, rules
from .kb import KB, Method, build_method, load
from .store import Evidence, Store

ROOT = Path(os.environ.get("GEP_DATA", Path(__file__).resolve().parent.parent / "data"))
DOCS = Path(__file__).parent / "kb" / "docs"
XUANNV_WORKERS = threading.BoundedSemaphore(2)


_ADMIN_SUFFIX = r"(?:特别行政区|维吾尔自治区|壮族自治区|回族自治区|自治区|自治州|自治县|新区|省|市|区|县|旗)"


def norm_region(name: str) -> str:
    """北京市海淀区 / 海淀区 → 海淀, 北京市 → 北京: one key per region for state and scope matching.

    Keeps only the most specific administrative unit; parents come from meta.yaml region_parents.
    """
    name = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))
    units = [u for u in re.findall(rf".+?{_ADMIN_SUFFIX}", name)]
    last = units[-1] if units and "".join(units) == name else name
    return re.sub(rf"{_ADMIN_SUFFIX}$", "", last) or last


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, [], {}, "")}


def _finite_number(value) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _headline(res: dict) -> dict:
    """Value of a compute result: full value, labelled partial subtotal, or nothing."""
    v = res.get("value_yuan")
    if res.get("state") == "computed" and isinstance(v, float):
        return {"kind": "computed", "value": v}
    last = (res.get("steps") or [{}])[-1]
    if last.get("partial"):
        return {"kind": "partial", "value": last["partial"]["value"], "covers": last["partial"]["covers"]}
    return {"kind": "none", "value": None}


def _delta(before: dict, after: dict) -> dict | None:
    if before["value"] is None or after["value"] is None:
        return None
    d = after["value"] - before["value"]
    return {"abs": d, "rel": d / before["value"] if before["value"] else None}


class GepService:
    def __init__(self, root: Path = ROOT, kb: KB | None = None):
        root.mkdir(parents=True, exist_ok=True)
        (root / "snapshots").mkdir(exist_ok=True)
        self.root = root
        self.kb = kb or load()
        self.store = Store(root / "gep.sqlite")
        rules.REGION_PARENTS.update(self.kb.meta.get("region_parents", {}))

    # -- knowledge ---------------------------------------------------------
    def _method(self, code: str, region: str, method_id: str | None = None, year: int | None = None) -> Method:
        """KB method, with open index sets bound to members registered for region/year."""
        m = self.kb.method_for(code, region, method_id)
        if m is None:
            raise KeyError(f"科目 {code} 无可用方法" + (f"（{method_id}）" if method_id else ""))
        if year is not None and m.open_index:
            members = self.store.index_members(region, year, code, m.id)
            if members:
                return build_method(code, m.raw, members)
        return m

    def set_index_members(self, code: str, region: str, year: int, idx: str, members: list[str],
                          method_id: str | None = None, actor: str = "agent") -> dict:
        """Register concrete members (scenic spots, crops, roads, grid cells …) for an open index set."""
        region = norm_region(region)
        m = self._method(code, region, method_id)
        desc = m.raw.get("index_sets", {}).get(idx)
        if desc is None or isinstance(desc, list):
            return {"error": "E_INDEX", "message": f"{idx} 不是 {code}/{m.id} 的开放下标",
                    "open_index": m.open_index}
        members = [re.sub(r"[\s,\[\]()/+*-]", "_", unicodedata.normalize("NFKC", x).strip()) for x in members]
        if not members or len(set(members)) != len(members):
            return {"error": "E_INDEX", "message": "明细须非空且不重复"}
        self.store.set_index_members(region, year, code, m.id, idx, members, actor)
        self.store.commit()
        return self.plan(code, region, year, m.id)

    def list_subjects(self) -> list[dict]:
        out = []
        for code, reg in self.kb.meta["subjects"].items():
            s = self.kb.subjects.get(code)
            out.append({"code": code, "name": reg["name"], "group": reg["group"], "spec_code": reg.get("spec"),
                        "GB": reg.get("GB"), "DB11": reg.get("DB11"),
                        "methods": list(self.kb.methods.get(code, {})) if s else [],
                        "in_kb": s is not None})
        return out

    def method(self, code: str, region: str | None = None) -> dict:
        s = self.kb.subjects.get(code)
        if not s:
            reg = self.kb.meta["subjects"].get(code)
            return {"error": "ENOT_SUPPORTED", "message": f"科目 {code} 未录入方法", "registry": reg,
                    "spec_mapping_notes": self.kb.meta.get("spec_mapping_notes")}
        default = self.kb.method_for(code, norm_region(region)) if region else None
        methods = []
        for m in self.kb.methods[code].values():
            params = {}
            for n, p in m.params.items():
                params[n] = _clean({**p, "channels": self.kb.meta["categories"][p["category"]]["channels"]})
            methods.append(_clean({
                "id": m.id, "name": m.raw.get("name"), "standard": m.raw.get("standard"),
                "default_for": m.raw.get("default_for"), "priority_note": m.raw.get("priority_note"),
                "index_sets": m.index_sets, "params": params,
                "formulas": [{"id": c["id"], "expr": c["expr"], "unit": c.get("unit"), "ref": c.get("ref")}
                             for c in m.calc],
                "physical": m.raw.get("physical"), "value": m.raw.get("value"), "notes": m.raw.get("notes"),
                "default_here": default is not None and default.id == m.id}))
        return _clean({k: v for k, v in s.items() if k != "methods"}) | {"methods": methods}

    def table(self, table_id: str, filter_text: str = "") -> dict:
        t = self.kb.tables.get(table_id)
        if t is None:
            return {"error": "E_TABLE", "available": sorted(self.kb.tables)}
        rows = t["rows"]
        if filter_text:
            rows = [r for r in rows if any(filter_text in str(c) for c in r)]
        return {**t, "rows": rows}

    def plan(self, code: str, region: str, year: int, method_id: str | None = None) -> dict:
        region = norm_region(region)
        m = self._method(code, region, method_id, year)
        items = []
        for key, (name, spec, mem) in m.keys().items():
            st = self.store.state(region, year, key)
            items.append(_clean({
                "param_key": key, "name": spec["name"], "member": mem, "unit": spec["unit"],
                "category": spec["category"],
                "channels": self.kb.meta["categories"][spec["category"]]["channels"],
                "state": st["state"], "check_state": st["check_state"], "locked": bool(st["locked"]),
                "refs": spec.get("refs"), "table": spec.get("table"), "derive": spec.get("derive"),
                "source_hint": spec.get("source_hint"), "reused_by": self.kb.subjects_using(key)}))
        aux = [_clean({"name": n, **{k: m.params[n].get(k) for k in ("unit", "derive", "refs", "table")}})
               for n in m.auxiliary()]
        return _clean({"subject": code, "method": m.id, "method_name": m.raw.get("name"), "region": region,
                       "year": year, "open_index": m.open_index, "params": items, "auxiliary": aux})

    def search_standard(self, query: str, max_hits: int = 5) -> list[dict]:
        q = re.sub(r"\s+", "", unicodedata.normalize("NFKC", query))
        hits = []
        for f in sorted(DOCS.glob("*.txt")):
            flat = re.sub(r"\s+", "", f.read_text())
            for mm in re.finditer(re.escape(q), flat):
                hits.append({"doc": f.stem, "snapshot": str(f),
                             "context": flat[max(0, mm.start() - 120): mm.end() + 200]})
                if len(hits) >= max_hits:
                    return hits
        return hits

    def read_snapshot(self, snapshot: str, query: str = "", offset: int = 0, limit: int = 6000) -> dict:
        """Read only captured text or bundled standards, with exact copyable context."""
        path = Path(snapshot).resolve()
        allowed = (self.root / "snapshots").resolve()
        if path.suffix != ".txt" or not (path.is_relative_to(allowed) or path in set(DOCS.resolve().glob("*.txt"))):
            return {"error": "E_SOURCE", "message": "仅能读取本实例抓取的快照或标准原文"}
        if not path.is_file() or path.stat().st_size > 10_000_000:
            return {"error": "E_SOURCE", "message": "快照不存在或过大"}
        text = path.read_text()
        limit = min(max(limit, 200), 12000)
        offset = max(0, offset)
        if query:
            pos = text.find(query, offset)
            if pos < 0:
                return {"snapshot": str(path), "found": False, "chars": len(text),
                        "message": "未找到该文字，可缩短关键词或通过 offset 分页读取"}
            offset = max(0, pos - limit // 3)
        end = min(len(text), offset + limit)
        url = re.search(r"^URL:\s*(https?://\S+)", text, re.M)
        return {"snapshot": str(path), "found": True, "source_url": url.group(1) if url else None,
                "offset": offset, "next_offset": end if end < len(text) else None,
                "chars": len(text), "text": text[offset:end]}

    def calculate(self, inputs: dict, steps: list[dict], purpose: str, scope: str) -> dict:
        result = calculator.calculate(inputs, steps, purpose, scope)
        if "error" not in result:
            payload = json.dumps(result, ensure_ascii=False, sort_keys=True)
            folder = self.root / "calculations"
            folder.mkdir(exist_ok=True)
            path = folder / (hashlib.sha256(payload.encode()).hexdigest()[:24] + ".json")
            path.write_text(payload)
            result["record"] = str(path)
        return result

    def xuannv_parameters(self, region: str, year: int, class_code: str = "") -> dict:
        """Read external candidates; leave evidence and parameter state untouched."""
        from . import xuannv
        root = Path(os.environ.get("GEP_XUANNV_ROOT", self.root / "external" / "xuannv_haidian_gep"))
        result = xuannv.parameters(root, norm_region(region), year, class_code)
        if "error" not in result:
            payload = json.dumps(result, ensure_ascii=False, sort_keys=True)
            record_id = hashlib.sha256(payload.encode()).hexdigest()[:24]
            folder = self.root / "remote_sensing"
            folder.mkdir(exist_ok=True)
            (folder / (record_id + ".json")).write_text(payload)
            result["record_id"] = record_id
            for item in result["areas"]:
                item["calculation_input"]["basis"] += f" 读取记录={record_id}。"
        return result

    def analyze_xuannv(self, region: str, year: int, operation: str = "area", *,
                       geometry=None, class_code: str = "", points=None, months=None,
                       soil_inputs=None, class_codes=None, top_k: int = 10,
                       post_processed: bool = False) -> dict:
        """A bounded local worker keeps legacy ML dependencies out of the web app."""
        import shutil
        import subprocess
        import uuid
        from . import xuannv
        if norm_region(region) != "海淀":
            return {"error": "E_XUANNV_REGION", "message": "当前玄女数据只覆盖海淀区，不能用于其他地区。"}
        if type(year) is not int or not 1900 <= year <= 2100:
            return {"error": "E_XUANNV_YEAR", "message": "请提供有效的核算年份。"}
        if operation not in {"area", "predict", "similarity", "soil"}:
            return {"error": "E_XUANNV_OPERATION", "message": "请选择面积统计、模型重算、相似地块或土壤保持试算。"}
        project = Path(__file__).resolve().parents[1]
        python = Path(os.environ.get("GEP_XUANNV_PYTHON", project.parent/"gep_xuannv_env/bin/python"))
        if not python.is_file():
            return {"error": "E_XUANNV_ENV", "message": "请先按requirements-xuannv.txt安装独立推理环境。"}
        record_id = uuid.uuid4().hex[:24]
        folder = self.root / "remote_sensing" / record_id
        folder.mkdir(parents=True, exist_ok=False)
        root = Path(os.environ.get("GEP_XUANNV_ROOT", self.root/"external/xuannv_haidian_gep"))
        request = {"root": str(root.resolve()), "output": str(folder.resolve()), "year": year,
                   "operation": operation, "geometry": geometry, "class_code": class_code,
                   "points": points, "months": months, "soil_inputs": soil_inputs,
                   "class_codes": class_codes, "top_k": top_k, "post_processed": post_processed}
        env = {k: v for k, v in os.environ.items() if k in {
            "PATH", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES", "TMPDIR"}}
        env.update(OMP_NUM_THREADS="8", MKL_NUM_THREADS="8", OPENBLAS_NUM_THREADS="8")
        if not XUANNV_WORKERS.acquire(blocking=False):
            shutil.rmtree(folder)
            return {"error": "E_XUANNV_BUSY", "message": "已有遥感分析正在运行，请稍后重试。"}
        try:
            process = subprocess.run([str(python), "-I", "-B", str(project/"scripts/xuannv_worker.py")],
                                     input=json.dumps(request, allow_nan=False), capture_output=True, text=True,
                                     env=env, timeout=110, cwd=project)
            result = json.loads(process.stdout)
            if not isinstance(result, dict) or process.returncode:
                raise ValueError("worker response")
            if process.stderr:
                # Keep diagnostics when a failed request's map directory is removed.
                diagnostics = self.root / "remote_sensing" / "diagnostics"
                diagnostics.mkdir(exist_ok=True)
                (diagnostics/(record_id+".log")).write_text(process.stderr[-16000:])
        except subprocess.TimeoutExpired:
            result = {"error": "E_XUANNV_TIMEOUT", "message": "本次实时分析超时；请缩小范围，或先完成全区重算准备。"}
        except (ValueError, OSError, TypeError):
            result = {"error": "E_XUANNV_WORKER", "message": "玄女分析未完成，请检查推理环境、输入及数据文件。"}
        finally:
            XUANNV_WORKERS.release()
        if result.get("error"):
            # These are this request's own temporary outputs, never source assets.
            shutil.rmtree(folder)
            return result
        result.update(record_id=record_id, formal=False, region="海淀", requested_year=year)
        for row in result.get("areas", []):
            row["calculation_input"]["basis"] += f" 读取记录={record_id}。"
        for item in result.get("calculation", {}).get("inputs", {}).values():
            item["basis"] += f" 分析记录={record_id}。"
        if result.get("image"):
            result["image"].pop("file", None)
            result["image"]["url"] = f"/api/xuannv/records/{record_id}/map.png"
        result["record_url"] = f"/api/xuannv/records/{record_id}/record.json"
        (folder/"record.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return result

    def xuannv_status(self) -> dict:
        """Small catalog and completed verification receipt; no model invocation."""
        from . import xuannv
        root = Path(os.environ.get("GEP_XUANNV_ROOT", self.root/"external/xuannv_haidian_gep"))
        result = {"dataset": xuannv.DATASET, "source_url": xuannv.SOURCE_URL,
                  "observation_period": "2025-12至2026-05", "formal": False,
                  "notice": "跨年度遥感成果；分类质量不等同于核算参数精度。"}
        for name in ("sync_progress.json", "complete_receipt.json"):
            path = root/name
            if path.is_file():
                try:
                    meta = json.loads(path.read_text())
                    if meta.get("manifest_sha256") == xuannv.MANIFEST_SHA256:
                        result["download" if name.startswith("sync") else "verification"] = {
                            k: meta.get(k) for k in ("state", "checked_files", "total_files", "verified_bytes", "total_bytes", "updated_at")}
                except (ValueError, OSError):
                    pass
        path = root/".gep_cache/gep-xuannv-rf-588-v1/full_grid/receipt.json"
        if path.is_file():
            try:
                meta = json.loads(path.read_text())
                if meta.get("manifest_sha256") == xuannv.MANIFEST_SHA256:
                    result["reproduction"] = {k: meta.get(k) for k in ("mode", "classified_pixels", "no_embedding_pixels", "published_class_mismatches")}
            except (ValueError, OSError):
                pass
        return result

    def snapshot_url(self, url: str) -> dict:
        import httpx
        from readability import Document  # readability-lxml ships with nanobot
        proxy = os.environ.get("HTTPS_PROXY")
        r = httpx.get(url, timeout=30, follow_redirects=True, proxy=proxy,
                      headers={"User-Agent": "Mozilla/5.0 GEP-agent"})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "pdf" in ctype or url.lower().endswith(".pdf"):
            import io
            import pypdf
            text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(r.content)).pages)
        else:
            import lxml.html
            text = lxml.html.fromstring(Document(r.text).summary()).text_content()
        text = unicodedata.normalize("NFKC", text)
        payload = f"URL: {url}\n\n{text}"
        # A publisher may revise the same URL. Existing evidence must keep the
        # exact content that was read, even after a later refresh of that URL.
        path = self.root / "snapshots" / (hashlib.sha256(payload.encode()).hexdigest()[:24] + ".txt")
        path.write_text(payload)
        return {"snapshot": str(path), "chars": len(text), "preview": re.sub(r"\s+", " ", text[:1500])}

    # -- write path ------------------------------------------------------
    def submit(self, ev: Evidence, code: str, actor: str = "agent") -> dict:
        if any(v is not None and not _finite_number(v) for v in (ev.value, ev.value_low, ev.value_high)):
            return {"error": "E_VALUE", "message": "数据及上下限须为有限数值，请检查输入。"}
        ev.region = norm_region(ev.region)
        hit = self.kb.spec_for_key(code, ev.param_key)
        if hit is None:
            m = self._method(code, ev.region, None, ev.year)
            k = m.keys().get(ev.param_key)
            hit = (m, *k) if k else None
        if hit is None:
            m = self.kb.method_for(code, ev.region)
            return {"error": "E_PARAM", "message": f"{ev.param_key} 不是 {code} 的参数",
                    "valid_keys": sorted(m.keys()) if m else []}
        _, _, spec, _ = hit
        g, target, notes = rules.grade(ev, spec, ev.region)
        ev.grade = g
        verdict = rules.validate(ev, spec, self.kb, ev.region, ev.year, self.store)
        out = self.store.submit(ev, verdict, target, actor)
        self.store.commit()
        return {**out, "grade": g, "target_state": target, "grading_notes": notes,
                "rule_version": verdict["rule_version"], "rules": verdict["results"]}

    def mark_missing(self, code, region, year, key, reason, actor="agent"):
        region = norm_region(region)
        if self.kb.spec_for_key(code, key) is None and key not in self._method(code, region, None, year).keys():
            return {"error": "E_PARAM", "message": f"{key} 不是 {code} 的参数"}
        self.store.mark_missing(region, year, key, actor, reason)
        self.store.commit()
        return self.store.state(region, year, key)

    def unlock(self, region, year, key, actor, reason=None):
        region = norm_region(region)
        self.store.unlock(region, year, key, actor, reason)
        self.store.commit()
        return self.store.state(region, year, key)

    # -- user edits (not exposed to the agent) ----------------------------
    def snapshot_text(self, text: str, title: str, actor: str = "user") -> dict:
        """Store source text supplied by a person (pasted or extracted from an upload) as a snapshot."""
        text = unicodedata.normalize("NFKC", text or "").strip()
        if len(text) < 10:
            return {"error": "E_SOURCE", "message": "来源原文过短"}
        payload = f"USER-SUPPLIED: {title}\nBY: {actor}\n\n{text}"
        digest = hashlib.sha256(payload.encode()).hexdigest()[:24]
        path = self.root / "snapshots" / f"user-{digest}.txt"
        path.write_text(payload)
        self.store.audit(actor, None, None, str(path), "上传来源", "title", None, title)
        self.store.commit()
        return {"snapshot": str(path), "chars": len(text), "preview": re.sub(r"\s+", " ", text[:800])}

    def snapshot_file(self, data: bytes, filename: str, actor: str = "user") -> dict:
        """Extract text from an uploaded PDF / Word / text file and store it as a snapshot."""
        import io
        name = filename.lower()
        if not name.endswith((".pdf", ".docx", ".txt")):
            return {"error": "E_SOURCE", "message": "请上传 PDF、Word（.docx）或 UTF-8 文本（.txt）文件。"}
        try:
            if name.endswith(".pdf"):
                import pypdf
                text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(data)).pages)
            elif name.endswith(".docx"):
                import docx
                document = docx.Document(io.BytesIO(data))
                text = "\n".join(p.text for p in document.paragraphs)
                # Statistical reports often put all the useful numbers in tables.
                text += "\n" + "\n".join("\t".join(cell.text for cell in row.cells)
                                         for table in document.tables for row in table.rows)
            else:
                text = data.decode("utf-8-sig")
        except Exception:
            # Parsers raise several format-specific errors for corrupt/encrypted
            # user files. Keep those as recoverable source errors, never HTTP 500.
            return {"error": "E_SOURCE", "message": "无法读取文件。请检查文件是否完整或受密码保护；文本请保存为 UTF-8。"}
        if len(text.strip()) < 10:
            return {"error": "E_SOURCE", "message": "文件中未读到足够文字。扫描版 PDF 请先识别文字，或直接粘贴来源原文。"}
        return self.snapshot_text(text, filename, actor)

    def check_candidate(self, ev: Evidence, code: str) -> dict:
        """Dry run: grade and validate a candidate as a replacement, without writing anything."""
        if any(v is not None and not _finite_number(v) for v in (ev.value, ev.value_low, ev.value_high)):
            return {"error": "E_VALUE", "message": "数据及上下限须为有限数值，请检查输入。"}
        ev.region = norm_region(ev.region)
        hit = self.kb.spec_for_key(code, ev.param_key)
        if hit is None:
            m = self._method(code, ev.region, None, ev.year)
            k = m.keys().get(ev.param_key)
            hit = (m, *k) if k else None
        if hit is None:
            return {"error": "E_PARAM", "message": f"{ev.param_key} 不是 {code} 的参数"}
        g, target, notes = rules.grade(ev, hit[2], ev.region)
        ev.grade = g
        verdict = rules.validate(ev, hit[2], self.kb, ev.region, ev.year, self.store, replacing=True)
        return {"grade": g, "target_state": target, "grading_notes": notes, **verdict}

    def change_param(self, ev: Evidence, code: str, reason: str, actor: str) -> dict:
        """Replace a parameter value. Checks first; only a passing candidate unlocks and replaces.

        A failing candidate leaves the current accepted value and lock untouched.
        """
        if not (reason or "").strip():
            return {"error": "E_REASON", "message": "修改须填写原因"}
        ev.region = norm_region(ev.region)
        before = self.store.accepted_value(ev.region, ev.year, ev.param_key)
        pre = self.check_candidate(ev, code)
        if pre.get("error") or pre["check_state"] == "V2" or pre["target_state"] not in ("S2", "S5", "S7"):
            return {"changed": False, "reason": "候选值未通过审核，原值保持不变", **pre}
        if self.store.state(ev.region, ev.year, ev.param_key)["locked"]:
            self.store.unlock(ev.region, ev.year, ev.param_key, actor, reason)
        out = self.submit(ev, code, actor)
        after = ev.value
        impact = self.impact(ev.region, ev.year, {ev.param_key: after},
                             baseline={ev.param_key: before["value"]} if before else None)
        return {"changed": out.get("check_state") == "V1", "before": before and before["value"],
                "after": after, **out, "impact": impact}

    # -- what-if and change propagation ----------------------------------
    def what_if(self, code: str, region: str, year: int, overrides: dict[str, float],
                method_id: str | None = None) -> dict:
        """Trial calculation with overridden values. Nothing is written; results are labelled 试算."""
        region = norm_region(region)
        base = self.compute(code, region, year, method_id)
        if base.get("error"):
            return base
        trial = self.compute(code, region, year, method_id, overrides=overrides)
        if trial.get("error"):
            return trial
        result = {"trial": True, "overrides": overrides, "baseline": _headline(base), "result": _headline(trial),
                  "delta": _delta(_headline(base), _headline(trial)), "steps": trial.get("steps"),
                  "missing": trial.get("missing"),
                  **{k: trial[k] for k in ("subject", "name", "region", "year", "method", "method_name", "standard")},
                  "trace_text": engine.trace_text(trial.get("steps") or [])}
        if result["result"]["kind"] == "none":
            result["notice"] = ("缺参数，当前没有可报告的科目金额。步骤中代数化简得到的0也不是有效价值。"
                                "可补查资料、换适用方法或做有依据的辅助估算，不能将未知参数自动补0。")
        return result

    def impact(self, region: str, year: int, changes: dict[str, float],
               baseline: dict[str, float] | None = None) -> list[dict]:
        """Subjects affected by changed parameter values, with before/after headline values."""
        region = norm_region(region)
        out = []
        for code in sorted({c for k in changes for c in self.kb.subjects_using(k)}):
            # the region's default method if it uses the changed keys, else the first method that does
            default = self._method(code, region, None, year)
            cands = [default] + [self._method(code, region, mid, year) for mid in self.kb.methods[code]
                                 if mid != default.id]
            m = next((c for c in cands if set(changes) & set(c.keys())), None)
            if m is None:
                continue
            keys = set(m.keys())
            mine = {k: v for k, v in changes.items() if k in keys}
            base = {k: v for k, v in (baseline or {}).items() if k in keys}
            before = _headline(self.compute(code, region, year, m.id, overrides=base or None))
            after = _headline(self.compute(code, region, year, m.id, overrides=mine))
            out.append({"subject": code, "name": self.kb.subjects[code]["name"], "method": m.id,
                        "default_method": m.id == default.id, "params": sorted(mine),
                        "before": before, "after": after, "delta": _delta(before, after)})
        return out

    # -- read path -------------------------------------------------------
    def compute(self, code: str, region: str, year: int, method_id: str | None = None,
                overrides: dict[str, float] | None = None) -> dict:
        region = norm_region(region)
        try:
            m = self._method(code, region, method_id, year)
        except KeyError as e:
            return {"error": "ENOT_SUPPORTED", "message": str(e)}
        keys = m.keys()
        for key, value in (overrides or {}).items():
            if key not in keys:
                return {"error": "E_PARAM", "message": f"{key} 不是当前方法的计算参数，请核对参数名称和方法。",
                        "valid_keys": sorted(keys)}
            if not _finite_number(value):
                return {"error": "E_VALUE", "message": f"{key} 须填写有限数值，不能使用空值、无穷大或非数字。"}
            if keys[key][1].get("category") == "area" and value < 0:
                return {"error": "E_VALUE", "message": f"{keys[key][1]['name']}不能为负数，请核对面积。"}
        vals, prov = {}, {}
        for key in m.keys():
            ev = self.store.accepted_value(region, year, key)
            if ev is not None and ev["value"] is not None:
                vals[key] = ev["value"]
                prov[key] = {"grade": ev["grade"], "state": self.store.state(region, year, key)["state"],
                             "source": ev["source"], "evidence_id": ev["id"]}
        for key, v in (overrides or {}).items():
            if key in m.keys() and v is not None:
                vals[key] = float(v)
                prov[key] = {"grade": "试算", "source": "试算值（未审核，不计入正式结果）"}
        try:
            computed = engine.compute(self.kb, m, vals, prov)
            # Infinite inputs are rejected above; finite inputs can still overflow
            # or make a denominator zero. Never expose a plausible-looking result.
            json.dumps(computed, allow_nan=False)
        except (ValueError, TypeError, OverflowError, ZeroDivisionError):
            return {"error": "E_COMPUTE", "message": "这些数值无法得到有效计算结果，请检查除数、取值范围和单位。"}
        res = {"region": region, "year": year, **computed}
        if overrides:
            res["trial"] = True
        return res

    def graph(self, region: str, year: int) -> dict:
        region = norm_region(region)
        nodes, edges, summary, seen = [], [], {}, set()
        for g in dict.fromkeys(s["group"] for s in self.kb.meta["subjects"].values()):
            nodes.append({"id": g, "type": "group", "name": g})
        for code, reg in self.kb.meta["subjects"].items():
            edges.append({"from": reg["group"], "to": code, "type": "contain"})
            m = self.kb.method_for(code, region) and self._method(code, region, None, year)
            if m is None:
                nodes.append({"id": code, "type": "subject", "name": reg["name"], "result": "not_in_kb"})
                continue
            res = self.compute(code, region, year)
            nodes.append({"id": code, "type": "subject", "name": reg["name"], "method": m.id,
                          "done": res["done"], "result": res["state"], "value_yuan": res["value_yuan"]})
            for key, (name, spec, mem) in m.keys().items():
                if key not in seen:
                    seen.add(key)
                    st = self.store.state(region, year, key)
                    ev = self.store.evidence(st["evidence_id"]) if st["evidence_id"] else None
                    nodes.append({"id": key, "type": "param", "name": spec["name"] + (f"（{mem}）" if mem else ""),
                                  "state": st["state"], "check_state": st["check_state"],
                                  "grade": ev and ev["grade"], "value": ev and ev["value"], "unit": spec["unit"]})
                    summary[st["state"]] = summary.get(st["state"], 0) + 1
                edges.append({"from": key, "to": code,
                              "type": "reuse" if len(self.kb.subjects_using(key)) > 1 else "depend"})
        return {"region": region, "year": year, "nodes": nodes, "edges": edges, "summary": summary}

    def audit_log(self, region: str, year: int, key: str | None = None, limit: int = 50) -> list[dict]:
        region = norm_region(region)
        sql = "select * from audit where region=? and year=?" + (" and object=?" if key else "")
        args = (region, year, key) if key else (region, year)
        return [dict(r) for r in self.store.db.execute(sql + " order by id desc limit ?", (*args, limit))]
