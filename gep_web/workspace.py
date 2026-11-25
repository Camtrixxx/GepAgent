"""Browser-owned analyses and exports; shared accounting data stays in GepService.

Public visitors need no account. Signed, HttpOnly cookies identify their workspace,
while a separate expiring maintainer credential protects shared-data changes.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

_INIT = threading.Lock()
IDENTIFIER = re.compile(r"^[a-f0-9]{32}$")


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.directory = self.root / "workbench"
        with _INIT:
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Warmup or a restored backup may have created this directory first.
            self.directory.chmod(0o700)
            self.secret = self._secret("cookie.key")
            self._secret("maintainer.token")
            self.db_path = self.directory / "workspace.sqlite"
            with self.connect() as db:
                db.executescript("""
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE IF NOT EXISTS analyses (
                      id TEXT PRIMARY KEY, owner TEXT NOT NULL, region TEXT NOT NULL,
                      year INTEGER NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL);
                    CREATE INDEX IF NOT EXISTS analysis_owner ON analyses(owner,region,year,created_at);
                    CREATE TABLE IF NOT EXISTS exports (
                      id TEXT PRIMARY KEY, owner TEXT NOT NULL, format TEXT NOT NULL,
                      created_at TEXT NOT NULL, payload TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS assets (
                      id TEXT NOT NULL, owner TEXT NOT NULL, PRIMARY KEY(id,owner));
                    CREATE TABLE IF NOT EXISTS export_analyses (
                      report_id TEXT NOT NULL, analysis_id TEXT NOT NULL, owner TEXT NOT NULL,
                      PRIMARY KEY(report_id,analysis_id,owner));
                """)
            self.db_path.chmod(0o600)

    def _secret(self, name):
        path = self.directory / name
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as out:
                out.write(secrets.token_urlsafe(36))
        path.chmod(0o600)
        return path.read_text().strip()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def admin_token(self):
        return os.environ.get("GEP_ADMIN_TOKEN", "").strip() or (self.directory / "maintainer.token").read_text().strip()

    def token_matches(self, supplied):
        expected = self.admin_token()
        return bool(expected and supplied and hmac.compare_digest(str(supplied), expected))

    def sign(self, purpose, owner):
        stamp = str(int(time.time()))
        body = f"{purpose}.{owner}.{stamp}"
        if purpose == "maintainer":
            body += "." + hashlib.sha256(self.admin_token().encode()).hexdigest()[:24]
        signature = hmac.new(self.secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{signature}"

    def verify(self, token, purpose, max_age):
        try:
            body, signature = (token or "").rsplit(".", 1)
            expected = hmac.new(self.secret.encode(), body.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                return None
            parts = body.split(".")
            if len(parts) != (4 if purpose == "maintainer" else 3):
                return None
            kind, owner, stamp = parts[:3]
            age = time.time() - int(stamp)
            if kind != purpose or not IDENTIFIER.fullmatch(owner) or not -60 <= age <= max_age:
                return None
            if purpose == "maintainer" and parts[3] != hashlib.sha256(self.admin_token().encode()).hexdigest()[:24]:
                return None
            return owner
        except (ValueError, TypeError):
            return None

    def session_key(self, owner, requested):
        # A caller-chosen session ID never grants another browser's conversation.
        return "w-" + hmac.new(self.secret.encode(), f"{owner}:{requested}".encode(), hashlib.sha256).hexdigest()[:48]

    def save_analysis(self, owner, payload, record_id=None):
        record_id = record_id or secrets.token_hex(16)
        if not IDENTIFIER.fullmatch(record_id):
            raise ValueError("invalid analysis id")
        created = datetime.now(timezone.utc).isoformat()
        data = {**payload, "id": record_id, "created_at": created}
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
        with self.connect() as db:
            db.execute("INSERT INTO analyses VALUES (?,?,?,?,?,?)",
                       (record_id, owner, data["region"], data["year"], created, raw))
        return data

    def list_analyses(self, owner, region, year):
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM analyses WHERE owner=? AND region=? AND year=? ORDER BY created_at DESC LIMIT 100",
                              (owner, region, year)).fetchall()
        keys = ("id", "title", "region", "year", "created_at", "kind", "status", "limitations", "question")
        return [{k: d[k] for k in keys if k in d} for d in (json.loads(r[0]) for r in rows)]

    def get_analysis(self, owner, record_id):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM analyses WHERE id=? AND owner=?", (record_id, owner)).fetchone()
            reports = db.execute("""SELECT e.id,e.format,e.created_at FROM exports e
                JOIN export_analyses a ON a.report_id=e.id AND a.owner=e.owner
                WHERE a.analysis_id=? AND a.owner=? ORDER BY e.created_at DESC LIMIT 10""", (record_id, owner)).fetchall()
        if row is None:
            raise KeyError(record_id)
        data = json.loads(row[0])
        data["reports"] = [{**dict(r), "download_url": f"/api/reports/{r['id']}/download"} for r in reports]
        return data

    def conversation_history(self, owner, session, region, year):
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM analyses WHERE owner=? AND region=? AND year=? ORDER BY created_at DESC LIMIT 300",
                              (owner, region, year)).fetchall()
        matches = [data for data in (json.loads(r[0]) for r in rows) if data.get("session_id") == session]
        return list(reversed(matches[:20]))

    def grant_asset(self, owner, record_id):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO assets VALUES (?,?)", (record_id, owner))

    def owns_asset(self, owner, record_id):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM assets WHERE id=? AND owner=?", (record_id, owner)).fetchone() is not None

    def save_export(self, owner, format_, payload, data):
        record_id = secrets.token_hex(16)
        created = datetime.now(timezone.utc).isoformat()
        path = self.directory / f"{record_id}.{format_}"
        # The document contains a frozen payload; a later data change cannot alter it.
        path.write_bytes(data)
        path.chmod(0o600)
        with self.connect() as db:
            db.execute("INSERT INTO exports VALUES (?,?,?,?,?)",
                       (record_id, owner, format_, created, json.dumps(payload, ensure_ascii=False, allow_nan=False)))
            db.executemany("INSERT INTO export_analyses VALUES (?,?,?)",
                           [(record_id, a["id"], owner) for a in payload.get("analyses", [])])
        return {"id": record_id, "created_at": created, "format": format_,
                "sha256": hashlib.sha256(data).hexdigest(), "download_url": f"/api/reports/{record_id}/download"}

    def get_export(self, owner, record_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM exports WHERE id=? AND owner=?", (record_id, owner)).fetchone()
        if row is None:
            raise KeyError(record_id)
        return dict(row), self.directory / f"{record_id}.{row['format']}"
