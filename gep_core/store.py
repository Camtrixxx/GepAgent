"""Evidence store, state machine and append-only audit log (SQLite).

States S0–S8 and check states V0–V2 follow 需求说明书 V3.1 §2.3 / §4.2. Every write
goes through `submit_evidence`, which runs the rule engine before anything is persisted
as accepted; the LLM never sets state or grade directly.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

ACCEPTED = {"S2", "S5"}  # 可计入正式成果（S7 仅试算）
GRADE_OF_STATE = {"S2": {"A", "B"}, "S5": {"B"}, "S7": {"D"}}

SCHEMA = """
create table if not exists evidence (
  id integer primary key autoincrement,
  region text not null, year integer not null, param_key text not null,
  value real, value_low real, value_high real, unit text not null,
  channel text not null, grade text, source text, snippet text, snapshot text,
  data_year integer, scope text, method text, extra text,
  created_at real not null);
create table if not exists param_state (
  region text not null, year integer not null, param_key text not null,
  state text not null, check_state text not null, evidence_id integer,
  fail_streak integer not null default 0, locked integer not null default 0,
  primary key (region, year, param_key));
create table if not exists index_members (
  region text not null, year integer not null, subject text not null, method text not null,
  idx text not null, members text not null, primary key (region, year, subject, method, idx));
create table if not exists audit (
  id integer primary key autoincrement, ts real not null, actor text not null,
  region text, year integer, object text, action text, field text,
  old text, new text, rule_version text, verdict text);
create trigger if not exists audit_no_delete before delete on audit
  begin select raise(abort, 'audit log is append-only'); end;
create trigger if not exists audit_no_update before update on audit
  begin select raise(abort, 'audit log is append-only'); end;
"""


@dataclass
class Evidence:
    region: str
    year: int
    param_key: str  # e.g. "RS-5.EPP[森林]" or shared "area_km2[森林]"
    unit: str
    channel: str  # lookup | inversion | estimation
    value: float | None = None
    value_low: float | None = None
    value_high: float | None = None
    grade: str | None = None
    source: str | None = None
    snippet: str | None = None
    snapshot: str | None = None  # local path of source text snapshot
    data_year: int | None = None
    scope: str | None = None  # 区级 / 市级 / 华北 / 全国 ...
    method: str | None = None
    extra: dict = field(default_factory=dict)  # inversion: n_samples, similarity, cv_error


class Store:
    def __init__(self, path: str | Path):
        # web workers call from a thread pool; callers serialize access (see gep_web.app LOCK)
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # -- audit -----------------------------------------------------------
    def audit(self, actor, region, year, obj, action, fld=None, old=None, new=None,
              rule_version=None, verdict=None):
        self.db.execute(
            "insert into audit(ts,actor,region,year,object,action,field,old,new,rule_version,verdict)"
            " values(?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), actor, region, year, obj, action, fld,
             None if old is None else json.dumps(old, ensure_ascii=False),
             None if new is None else json.dumps(new, ensure_ascii=False), rule_version, verdict))

    # -- state -----------------------------------------------------------
    def state(self, region, year, key) -> dict:
        row = self.db.execute("select * from param_state where region=? and year=? and param_key=?",
                              (region, year, key)).fetchone()
        if row is None:
            return {"state": "S0", "check_state": "V0", "evidence_id": None, "fail_streak": 0, "locked": 0}
        return dict(row)

    def _set_state(self, region, year, key, actor, **kw):
        cur = self.state(region, year, key)
        new = {**cur, **kw}
        self.db.execute(
            "insert into param_state(region,year,param_key,state,check_state,evidence_id,fail_streak,locked)"
            " values(?,?,?,?,?,?,?,?) on conflict(region,year,param_key) do update set"
            " state=excluded.state, check_state=excluded.check_state, evidence_id=excluded.evidence_id,"
            " fail_streak=excluded.fail_streak, locked=excluded.locked",
            (region, year, key, new["state"], new["check_state"], new["evidence_id"],
             new["fail_streak"], new["locked"]))
        changed = {k: (cur.get(k), new[k]) for k in kw if cur.get(k) != new[k]}
        for k, (o, n) in changed.items():
            self.audit(actor, region, year, key, "state", k, o, n)

    def evidence(self, eid: int) -> dict | None:
        row = self.db.execute("select * from evidence where id=?", (eid,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["extra"] = json.loads(d["extra"] or "{}")
        return d

    def accepted_value(self, region, year, key):
        """Return evidence dict only if the parameter may enter formal results (S2/S5 + V1)."""
        st = self.state(region, year, key)
        if st["state"] in ACCEPTED and st["check_state"] == "V1" and st["evidence_id"]:
            return self.evidence(st["evidence_id"])
        return None

    def params(self, region, year) -> list[dict]:
        rows = self.db.execute(
            "select p.*, e.value, e.unit, e.grade, e.channel, e.source from param_state p"
            " left join evidence e on e.id=p.evidence_id where p.region=? and p.year=?",
            (region, year)).fetchall()
        return [dict(r) for r in rows]

    # -- write path ------------------------------------------------------
    def submit(self, ev: Evidence, verdict: dict, target_state: str, actor: str) -> dict:
        """Persist evidence and apply the rule-engine verdict. Called only by service layer."""
        cur = self.state(ev.region, ev.year, ev.param_key)
        if cur["locked"]:
            return {"error": "E_LOCKED", "message": "参数已锁定，须先解锁"}
        cur_eid = self.db.execute(
            "insert into evidence(region,year,param_key,value,value_low,value_high,unit,channel,grade,"
            "source,snippet,snapshot,data_year,scope,method,extra,created_at) values"
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ev.region, ev.year, ev.param_key, ev.value, ev.value_low, ev.value_high, ev.unit,
             ev.channel, ev.grade, ev.source, ev.snippet, ev.snapshot, ev.data_year, ev.scope,
             ev.method, json.dumps(ev.extra, ensure_ascii=False), time.time())).lastrowid
        self.audit(actor, ev.region, ev.year, ev.param_key, "取数", "evidence", None, asdict(ev),
                   verdict["rule_version"], verdict["check_state"])
        if verdict["check_state"] == "V1":
            self._set_state(ev.region, ev.year, ev.param_key, actor, state=target_state,
                            check_state="V1", evidence_id=cur_eid, fail_streak=0,
                            locked=1 if target_state in ACCEPTED else 0)
            return {"accepted": target_state in ACCEPTED, "state": target_state, "check_state": "V1",
                    "evidence_id": cur_eid, "locked": target_state in ACCEPTED}
        streak = cur["fail_streak"] + 1
        back = "S8" if streak >= 3 else ("S6" if ev.channel == "inversion" else "S3")
        self._set_state(ev.region, ev.year, ev.param_key, actor, state=back, check_state="V2",
                        evidence_id=cur["evidence_id"], fail_streak=streak)
        return {"accepted": False, "state": back, "check_state": "V2", "evidence_id": cur_eid,
                "failures": verdict["failures"], "error": "E_CHECK_FAILED"}

    def unlock(self, region, year, key, actor, reason=None):
        self._set_state(region, year, key, actor, locked=0, check_state="V0")
        self.audit(actor, region, year, key, "解锁", "reason", None, reason)

    def mark_missing(self, region, year, key, actor, reason):
        self._set_state(region, year, key, actor, state="S8")
        self.audit(actor, region, year, key, "缺失", "reason", None, reason)

    def index_members(self, region, year, subject, method) -> dict[str, list[str]]:
        rows = self.db.execute("select idx, members from index_members where region=? and year=?"
                               " and subject=? and method=?", (region, year, subject, method)).fetchall()
        return {r["idx"]: json.loads(r["members"]) for r in rows}

    def set_index_members(self, region, year, subject, method, idx, members, actor):
        old = self.index_members(region, year, subject, method).get(idx)
        self.db.execute("insert into index_members values(?,?,?,?,?,?) on conflict(region,year,subject,method,idx)"
                        " do update set members=excluded.members",
                        (region, year, subject, method, idx, json.dumps(members, ensure_ascii=False)))
        self.audit(actor, region, year, f"{subject}/{method}", "明细登记", idx, old, members)

    def commit(self):
        self.db.commit()
