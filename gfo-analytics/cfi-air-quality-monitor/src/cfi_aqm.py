#!/usr/bin/env python3
"""CFI Air Quality Monitor P0 collector (stdlib only)."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "0.1.0"
SOURCE_ID = "bl-city-blaq"
URL = "https://www.banjaluka.rs.ba/wp-admin/admin-ajax.php?action=blaq_read"
STATIONS = {"Борик": "bl-borik", "Центар": "bl-centar", "Паприковац": "bl-paprikovac"}
PERIODS = ("current", "previous_hour", "previous_day")
FIELDS = ("CO", "O3", "SO2", "NO2", "NO", "PM2.5", "PM10", "soot", "noise", "temperature", "humidity", "pressure", "wind_speed", "wind_direction")
UNITS = {"O3": "µg/m³", "SO2": "µg/m³", "NO2": "µg/m³", "PM2.5": "µg/m³", "PM10": "µg/m³"}

def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def parse_number(raw):
    if raw is None or raw == "": return None
    try:
        return float(str(raw).replace(",", "."))
    except (ValueError, TypeError):
        return None

def classify_local_time(value: str, timezone="Europe/Sarajevo"):
    """Classify a naive source clock label; never invent UTC for ambiguity."""
    try:
        local = dt.datetime.strptime(value, "%d-%m-%Y %H:%M:%S")
    except (TypeError, ValueError):
        return {"status": "unparsed", "utc": None}
    zone = ZoneInfo(timezone)
    candidates = []
    for fold in (0, 1):
        aware = local.replace(tzinfo=zone, fold=fold)
        back = aware.astimezone(dt.timezone.utc).astimezone(zone).replace(tzinfo=None)
        if back == local:
            stamp = aware.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
            if stamp not in candidates: candidates.append(stamp)
    if not candidates: return {"status": "nonexistent_local_time", "utc": None}
    if len(candidates) > 1: return {"status": "ambiguous_local_time", "utc": None}
    return {"status": "unambiguous_local_time", "utc": candidates[0]}

def parse_payload(raw: bytes):
    """Validate observed structure, preserving unknown/missing cells explicitly."""
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("ok") is not True or not isinstance(obj.get("stations"), list):
        raise ValueError("schema_mismatch: expected root ok=true and stations array")
    found = set()
    rows = []
    for station in obj["stations"]:
        name = station.get("name") if isinstance(station, dict) else None
        if name not in STATIONS:
            raise ValueError(f"schema_mismatch: unknown station {name!r}")
        found.add(name)
        series = station.get("series")
        if not isinstance(series, list) or len(series) != 3:
            raise ValueError(f"schema_mismatch: {name} expected 3 periods")
        for period, sample in zip(PERIODS, series):
            cells = sample.get("cells") if isinstance(sample, dict) else None
            if not isinstance(cells, list) or len(cells) != 14:
                raise ValueError(f"schema_mismatch: {name}/{period} expected 14 cells")
            rows.append((STATIONS[name], name, period, sample.get("time"), cells))
    if found != set(STATIONS):
        raise ValueError(f"schema_mismatch: station set mismatch {sorted(found)}")
    return rows

def connect(db: Path):
    db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(db, timeout=20)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS acquisition(acquisition_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, requested_at_utc TEXT NOT NULL, completed_at_utc TEXT NOT NULL, http_status INTEGER, content_type TEXT, byte_count INTEGER, sha256 TEXT, raw_path TEXT, collector_version TEXT NOT NULL, validation_status TEXT NOT NULL, error TEXT);
    CREATE TABLE IF NOT EXISTS sample_revision(sample_id INTEGER PRIMARY KEY, station_id TEXT NOT NULL, period TEXT NOT NULL, source_time_raw TEXT, payload_digest TEXT NOT NULL, parser_version TEXT NOT NULL, first_seen_utc TEXT NOT NULL, UNIQUE(station_id,period,source_time_raw,payload_digest));
    CREATE TABLE IF NOT EXISTS observation(sample_id INTEGER NOT NULL REFERENCES sample_revision(sample_id), field TEXT NOT NULL, raw_value TEXT, numeric_value REAL, unit TEXT, PRIMARY KEY(sample_id,field));
    CREATE TABLE IF NOT EXISTS sample_acquisition(sample_id INTEGER NOT NULL REFERENCES sample_revision(sample_id), acquisition_id TEXT NOT NULL REFERENCES acquisition(acquisition_id), PRIMARY KEY(sample_id,acquisition_id));
    CREATE TABLE IF NOT EXISTS event(event_id TEXT PRIMARY KEY, occurred_at_utc TEXT NOT NULL, acquisition_id TEXT NOT NULL, event_type TEXT NOT NULL, detail_json TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS sample_lookup ON sample_revision(station_id,period,source_time_raw);
    """)
    return c

def append_event(c, aid, event_type, detail):
    c.execute("INSERT INTO event VALUES(?,?,?,?,?)", (str(uuid.uuid4()), utcnow(), aid, event_type, json.dumps(detail, ensure_ascii=False, sort_keys=True)))

def collect(data: Path, db: Path, url=URL, opener=None, timeout=25):
    aid = str(uuid.uuid4()); requested = utcnow(); completed = requested
    status = None; ctype = None; raw = None; digest = None; raw_path = None; validation = "fetch_error"; error = None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "CFI-AQM/0.1 (+public civic monitoring; contact via project repository)", "Accept": "application/json"})
        response = (opener or urllib.request.urlopen)(req, timeout=timeout)
        with response:
            status = getattr(response, "status", 200); ctype = response.headers.get("Content-Type")
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000: raise ValueError("response_too_large")
        digest = hashlib.sha256(raw).hexdigest()
        target = data / "raw" / digest[:2] / f"{digest}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest: raise IOError("existing RAW blob hash mismatch")
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(raw); f.flush(); os.fsync(f.fileno())
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest: raise IOError("RAW post-write hash mismatch")
        raw_path = str(target.relative_to(data))
        rows = parse_payload(raw); validation = "valid"
    except urllib.error.HTTPError as e:
        status = e.code; error = f"http_error:{e.code}"
    except Exception as e:
        error = f"{type(e).__name__}:{e}"
        if raw is not None and validation == "fetch_error": validation = "invalid_payload"
    completed = utcnow()
    c = connect(db)
    try:
        with c:
            c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (aid,SOURCE_ID,requested,completed,status,ctype,len(raw) if raw is not None else None,digest,raw_path,VERSION,validation,error))
            append_event(c, aid, "acquisition_completed" if validation == "valid" else "acquisition_failed", {"status":status,"validation":validation,"error":error,"sha256":digest})
            if validation == "valid":
                for station_id, name, period, source_time, cells in rows:
                    row_digest = hashlib.sha256(json.dumps([name,period,source_time,cells],ensure_ascii=False,separators=(",",":" )).encode()).hexdigest()
                    c.execute("INSERT OR IGNORE INTO sample_revision(station_id,period,source_time_raw,payload_digest,parser_version,first_seen_utc) VALUES(?,?,?,?,?,?)",(station_id,period,source_time,row_digest,VERSION,completed))
                    sid = c.execute("SELECT sample_id FROM sample_revision WHERE station_id=? AND period=? AND source_time_raw IS ? AND payload_digest=?",(station_id,period,source_time,row_digest)).fetchone()[0]
                    c.execute("INSERT OR IGNORE INTO sample_acquisition VALUES(?,?)",(sid,aid))
                    for field, val in zip(FIELDS,cells):
                        c.execute("INSERT OR IGNORE INTO observation VALUES(?,?,?,?,?)",(sid,field,None if val is None else str(val),parse_number(val),UNITS.get(field)))
        return {"acquisition_id":aid,"validation":validation,"http_status":status,"sha256":digest,"stations":3 if validation=="valid" else 0,"samples":len(rows) if validation=="valid" else 0,"error":error}
    finally: c.close()

def verify(data: Path, db: Path):
    c=connect(db); errors=[]; checked=0
    for digest, rel in c.execute("SELECT DISTINCT sha256,raw_path FROM acquisition WHERE raw_path IS NOT NULL"):
        p=data/rel; checked+=1
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest: errors.append(str(rel))
    c.close(); return {"checked":checked,"errors":errors,"ok":not errors}

def status(db: Path):
    c=connect(db)
    attempts=c.execute("SELECT COUNT(*),SUM(validation_status='valid'),SUM(validation_status!='valid') FROM acquisition").fetchone()
    latest=c.execute("SELECT MAX(completed_at_utc) FROM acquisition WHERE validation_status='valid'").fetchone()[0]
    items=c.execute("SELECT station_id,period,source_time_raw,first_seen_utc FROM sample_revision ORDER BY station_id,period,first_seen_utc DESC").fetchall(); c.close()
    newest={}
    for st,per,tm,seen in items: newest.setdefault(st,{})[per]={"source_time":tm,"first_seen_utc":seen}
    warnings=[]
    if latest:
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(latest)).total_seconds()
        if age > 900: warnings.append("stale_success_over_15_minutes")
    for station_id, periods in newest.items():
        current=periods.get("current",{}).get("source_time")
        classified=classify_local_time(current) if current else {"status":"unparsed","utc":None}
        if classified["utc"]:
            age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(classified["utc"])).total_seconds()
            if age > 900: warnings.append(f"stale_current_measurement_over_15_minutes:{station_id}")
        elif current:
            warnings.append(f"current_measurement_time_{classified['status']}:{station_id}")
    return {"attempts":attempts[0] or 0,"successes":attempts[1] or 0,"failures":attempts[2] or 0,"latest_success_utc":latest,"latest_by_station_period":newest,"warnings":warnings}

def export_csv(db: Path, out: Path):
    c=connect(db); rows=c.execute("SELECT r.station_id,r.period,r.source_time_raw,o.field,o.raw_value,o.numeric_value,o.unit,r.payload_digest FROM sample_revision r JOIN observation o USING(sample_id) ORDER BY r.first_seen_utc,r.station_id,r.period,o.field").fetchall(); c.close()
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["station_id","period","source_time_raw","field","raw_value","numeric_value","unit","payload_digest"]); w.writerows(rows)
    return len(rows)

def main(argv=None):
    p=argparse.ArgumentParser(); p.add_argument("--data",type=Path,default=Path.home()/".local/share/cfi-aqm"); p.add_argument("--db",type=Path); sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("collect"); sub.add_parser("status"); sub.add_parser("verify"); ex=sub.add_parser("export"); ex.add_argument("path",type=Path)
    a=p.parse_args(argv); db=a.db or a.data/"aqm.sqlite3"
    if a.cmd=="collect": result=collect(a.data,db)
    elif a.cmd=="status": result=status(db)
    elif a.cmd=="verify": result=verify(a.data,db)
    else: result={"rows":export_csv(db,a.path)}
    print(json.dumps(result,ensure_ascii=False,indent=2)); return 0 if result.get("validation","valid")=="valid" and result.get("ok",True) else 1
if __name__=="__main__": raise SystemExit(main())
