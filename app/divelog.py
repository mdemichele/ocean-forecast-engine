"""Dive log for boat operators: what conditions were really like, next to what the app said.

Reports are kept in one SQLite file. Anyone who can open the app can read them, but adding one needs an
operator's code, which is created on the server and stored only as a hash::

    python -m app.divelog add "Aloha Dive Co"      # prints the code once
    python -m app.divelog list
    python -m app.divelog revoke "Aloha Dive Co"   # keeps their past reports

Reports never change a rating. They are the evidence for tuning the limits in ``engine/divemap.py``.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from .engine import divemap

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "dive_log.sqlite3"
MAX_AGE = timedelta(days=30)
RECENT = timedelta(hours=48)   # how long a report shows on the dive map
SITES = {s["id"]: s["name"] for s in divemap.SITES}
FIELDS = ("site", "dived_at", "call", "visibility_ft", "current", "surge", "water_temp_f", "notes")

TABLES = """
CREATE TABLE IF NOT EXISTS operators (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, code_hash TEXT NOT NULL UNIQUE, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY, operator_id INTEGER NOT NULL REFERENCES operators(id), site TEXT NOT NULL, dived_at TEXT NOT NULL,
  call TEXT NOT NULL, visibility_ft INTEGER, current TEXT NOT NULL, surge TEXT NOT NULL, water_temp_f INTEGER, notes TEXT NOT NULL,
  app TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reports_by_time ON reports (dived_at);
"""


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID  # made by the phone, so sending the same report twice saves it once
    site: str
    dived_at: AwareDatetime
    call: Literal["good", "fair", "no_go"]
    visibility_ft: int | None = Field(default=None, ge=0, le=200)
    current: Literal["none", "mild", "strong"]
    surge: Literal["none", "some", "heavy"]
    water_temp_f: int | None = Field(default=None, ge=60, le=95)
    notes: str = Field(default="", max_length=500)

    @field_validator("site")
    @classmethod
    def _known_site(cls, v: str) -> str:
        if v not in SITES:
            raise ValueError("unknown dive site")
        return v

    @field_validator("dived_at")
    @classmethod
    def _plausible_time(cls, v: datetime) -> datetime:
        now = datetime.now(timezone.utc)
        if v > now + timedelta(minutes=10):
            raise ValueError("the dive time is in the future")
        if v < now - MAX_AGE:
            raise ValueError("the dive was more than 30 days ago")
        return v.astimezone(timezone.utc)


class Conflict(Exception):
    """The report id is already used by another operator."""


@contextmanager
def _db():
    path = Path(os.environ.get("DIVE_LOG_DB") or DEFAULT_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript(TABLES)
        with con:
            yield con
    finally:
        con.close()


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash(code: str) -> str:
    # The codes are long and random, so a plain hash is enough.
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def add_operator(name: str) -> str:
    raw = "".join(secrets.choice("ABCDEFGHJKMNPQRSTVWXYZ23456789") for _ in range(16))
    code = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
    with _db() as con:
        con.execute("INSERT INTO operators (name, code_hash) VALUES (?, ?)", (name.strip(), _hash(code)))
    return code


def revoke(name: str) -> bool:
    with _db() as con:
        return con.execute("UPDATE operators SET active = 0 WHERE name = ? AND active = 1", (name.strip(),)).rowcount > 0


def operators() -> list[dict]:
    with _db() as con:
        return [dict(r) for r in con.execute(
            "SELECT o.name, o.active, COUNT(r.id) AS reports FROM operators o LEFT JOIN reports r ON r.operator_id = o.id GROUP BY o.id ORDER BY o.name")]


def operator_for(code: str | None) -> dict | None:
    if not code:
        return None
    with _db() as con:
        row = con.execute("SELECT id, name FROM operators WHERE code_hash = ? AND active = 1", (_hash(code),)).fetchone()
    return dict(row) if row else None


def _public(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "operator": row["operator"], "site_name": SITES.get(row["site"], row["site"]),
            **{k: row[k] for k in FIELDS}, "app": json.loads(row["app"]) if row["app"] else None}


_SELECT = "SELECT r.*, o.name AS operator FROM reports r JOIN operators o ON o.id = r.operator_id "


def get(report_id: str, operator_id: int) -> dict | None:
    with _db() as con:
        row = con.execute(_SELECT + "WHERE r.id = ?", (report_id,)).fetchone()
    if row and row["operator_id"] != operator_id:
        raise Conflict
    return _public(row) if row else None


def save(report: Report, operator_id: int, app: dict | None) -> dict:
    """Store a report. Sending the same id again returns the first copy unchanged."""
    v = report.model_dump()
    with _db() as con:
        con.execute(
            "INSERT OR IGNORE INTO reports (id, operator_id, site, dived_at, call, visibility_ft, current, surge, water_temp_f, notes, app, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(report.id), operator_id, v["site"], _stamp(v["dived_at"]), v["call"], v["visibility_ft"], v["current"], v["surge"],
             v["water_temp_f"], v["notes"].strip(), json.dumps(app) if app else None, _stamp(datetime.now(timezone.utc))))
    return get(str(report.id), operator_id)


def delete(report_id: str, operator_id: int) -> bool:
    with _db() as con:
        return con.execute("DELETE FROM reports WHERE id = ? AND operator_id = ?", (report_id, operator_id)).rowcount > 0


def reports(limit: int | None = 100) -> list[dict]:
    with _db() as con:
        return [_public(r) for r in con.execute(_SELECT + "ORDER BY r.dived_at DESC, r.created_at DESC LIMIT ?", (-1 if limit is None else limit,))]


def latest_by_site(now: datetime) -> dict[str, dict]:
    """The newest report at each site from the last 48 hours."""
    out: dict[str, dict] = {}
    with _db() as con:
        for r in con.execute(_SELECT + "WHERE r.dived_at >= ? ORDER BY r.dived_at DESC", (_stamp(now - RECENT),)):
            out.setdefault(r["site"], _public(r))
    return out


def score() -> dict:
    """How the app's rating compared with the operator's call, for reports that have both."""
    order = divemap.ORDER
    table = {a: {o: 0 for o in order} for a in order}
    for r in reports(None):
        if r["app"]:
            table[r["app"]["rating"]][r["call"]] += 1
    pairs = [(order.index(a), order.index(o), n) for a, row in table.items() for o, n in row.items()]
    return {"table": table, "compared": sum(n for *_, n in pairs), "matched": sum(n for a, o, n in pairs if a == o),
            "too_optimistic": sum(n for a, o, n in pairs if a < o), "too_cautious": sum(n for a, o, n in pairs if a > o)}


def to_csv() -> str:
    out = io.StringIO()
    w = csv.writer(out)
    app_fields = ("rating", "surf_ft", "wind_kn", "rain_in", "tide_ft", "visibility")
    w.writerow(["operator", *FIELDS, *(f"app_{k}" for k in app_fields)])
    for r in reports(None):
        cells = [r["operator"], *(r[k] for k in FIELDS), *((r["app"] or {}).get(k) for k in app_fields)]
        # A cell starting with one of these runs as a formula when a spreadsheet opens the file.
        w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in cells])
    return out.getvalue()


def main() -> None:
    p = argparse.ArgumentParser(description="Manage dive log operators")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("add", "revoke"):
        sub.add_parser(cmd).add_argument("name")
    sub.add_parser("list")
    a = p.parse_args()
    if a.cmd == "add":
        if not a.name.strip():
            p.error("the name is empty")
        try:
            print(f"Code for {a.name.strip()}: {add_operator(a.name)}\nIt can't be shown again. Send it to them privately.")
        except sqlite3.IntegrityError:
            p.error("that name is already used")
    elif a.cmd == "revoke":
        print("Revoked." if revoke(a.name) else "No active operator has that name.")
    else:
        for o in operators():
            print(f"{o['name']}: {o['reports']} reports{'' if o['active'] else ' (revoked)'}")


if __name__ == "__main__":
    main()
