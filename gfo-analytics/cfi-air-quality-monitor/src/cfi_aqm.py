#!/usr/bin/env python3
"""CFI Air Quality Monitor P0 collector (stdlib only)."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email.utils
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "0.2.0"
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
    CREATE TABLE IF NOT EXISTS source_control(source_id TEXT PRIMARY KEY, not_before_utc TEXT, last_http_status INTEGER, updated_at_utc TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS sample_lookup ON sample_revision(station_id,period,source_time_raw);
    """)
    return c

def append_event(c, aid, event_type, detail):
    c.execute("INSERT INTO event VALUES(?,?,?,?,?)", (str(uuid.uuid4()), utcnow(), aid, event_type, json.dumps(detail, ensure_ascii=False, sort_keys=True)))

def fsync_dir(path: Path):
    fd=os.open(path,os.O_RDONLY | getattr(os,"O_DIRECTORY",0))
    try: os.fsync(fd)
    finally: os.close(fd)

def atomic_bytes(path: Path, body: bytes, mode=0o600, no_replace=False):
    """Write a same-directory temporary file, fsync it, then atomically publish."""
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.parent/f".{path.name}.{uuid.uuid4().hex}.tmp"
    fd=None
    try:
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,mode)
        view=memoryview(body)
        while view:
            n=os.write(fd,view)
            if n<=0: raise OSError("short write made no progress")
            view=view[n:]
        os.fsync(fd); os.close(fd); fd=None
        if no_replace:
            try: os.link(tmp,path)
            except FileExistsError: return False
        else: os.replace(tmp,path)
        parent=path.parent
        for _ in range(3):
            if parent.exists(): fsync_dir(parent)
            parent=parent.parent
        return True
    finally:
        if fd is not None: os.close(fd)
        try: tmp.unlink()
        except FileNotFoundError: pass

def write_json_atomic(path: Path, value):
    body=(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode("utf-8")
    atomic_bytes(path,body)
    return hashlib.sha256(body).hexdigest()

def retry_after_seconds(headers, now=None):
    value=headers.get("Retry-After") if headers else None
    if not value: return None
    try: return max(0,int(value.strip()))
    except (ValueError,AttributeError): pass
    try:
        when=email.utils.parsedate_to_datetime(value)
        if when.tzinfo is None: when=when.replace(tzinfo=dt.timezone.utc)
        now=now or dt.datetime.now(dt.timezone.utc)
        return max(0,int((when-now).total_seconds()))
    except (TypeError,ValueError,OverflowError): return None

def collect(data: Path, db: Path, url=URL, opener=None, timeout=25):
    data.mkdir(parents=True,exist_ok=True)
    lock_fd=os.open(data/".collector.lock",os.O_CREAT|os.O_RDWR,0o600)
    try:
        try: fcntl.flock(lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return {"acquisition_id":None,"validation":"overlap_skipped","http_status":None,"sha256":None,"stations":0,"samples":0,"error":"collector_already_running"}
        aid = str(uuid.uuid4()); requested = utcnow(); completed = requested
        status = None; ctype = None; raw = None; digest = None; raw_path = None; validation = "fetch_error"; error = None; rows=[]; retry_seconds=None
        c=connect(db)
        control=c.execute("SELECT not_before_utc FROM source_control WHERE source_id=?",(SOURCE_ID,)).fetchone()
        c.close()
        usage=shutil.disk_usage(data)
        low_disk=usage.free<1_073_741_824 or (usage.total and usage.free/usage.total<0.05)
        if low_disk:
            validation="storage_error"; error="low_disk_space:collection_paused"
        elif control and control[0] and dt.datetime.fromisoformat(control[0])>dt.datetime.now(dt.timezone.utc):
            validation="rate_limited"
            retry_seconds=max(0,int((dt.datetime.fromisoformat(control[0])-dt.datetime.now(dt.timezone.utc)).total_seconds()))
            error=f"request_deferred_retry_after:{retry_seconds}s"
        else:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "CFI-AQM/0.2 (+public civic monitoring; contact via project repository)", "Accept": "application/json"})
                response = (opener or urllib.request.urlopen)(req, timeout=timeout)
                with response:
                    status = getattr(response, "status", 200); ctype = response.headers.get("Content-Type")
                    raw = response.read(2_000_001)
                if len(raw) > 2_000_000: raise ValueError("response_too_large")
                digest = hashlib.sha256(raw).hexdigest()
                target = data / "raw" / digest[:2] / f"{digest}.json"
                if target.exists() or target.is_symlink():
                    if target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest: raise IOError("existing RAW blob hash mismatch")
                else:
                    atomic_bytes(target,raw,mode=0o600,no_replace=True)
                if not target.is_file() or target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest: raise IOError("RAW post-write hash mismatch")
                raw_path=str(target.relative_to(data)); rows=parse_payload(raw); validation="valid"
            except urllib.error.HTTPError as e:
                status=e.code; error=f"http_error:{e.code}"
                if e.code==429:
                    validation="rate_limited"; retry_seconds=retry_after_seconds(e.headers)
                    if retry_seconds is None: retry_seconds=300
            except Exception as e:
                error=f"{type(e).__name__}:{e}"
                if raw is not None and raw_path is None: validation="storage_error"
                elif raw is not None and validation=="fetch_error": validation="invalid_payload"
        completed=utcnow(); c=connect(db)
        try:
            with c:
                c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(aid,SOURCE_ID,requested,completed,status,ctype,len(raw) if raw is not None else None,digest,raw_path,VERSION,validation,error))
                append_event(c,aid,"acquisition_completed" if validation=="valid" else "acquisition_failed",{"status":status,"validation":validation,"error":error,"sha256":digest,"retry_after_seconds":retry_seconds})
                not_before=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=retry_seconds)).isoformat(timespec="seconds") if validation=="rate_limited" and retry_seconds is not None else None
                c.execute("INSERT INTO source_control VALUES(?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET not_before_utc=excluded.not_before_utc,last_http_status=excluded.last_http_status,updated_at_utc=excluded.updated_at_utc",(SOURCE_ID,not_before,status,completed))
                if validation=="valid":
                    for station_id,name,period,source_time,cells in rows:
                        row_digest=hashlib.sha256(json.dumps([name,period,source_time,cells],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
                        c.execute("INSERT OR IGNORE INTO sample_revision(station_id,period,source_time_raw,payload_digest,parser_version,first_seen_utc) VALUES(?,?,?,?,?,?)",(station_id,period,source_time,row_digest,VERSION,completed))
                        sid=c.execute("SELECT sample_id FROM sample_revision WHERE station_id=? AND period=? AND source_time_raw IS ? AND payload_digest=?",(station_id,period,source_time,row_digest)).fetchone()[0]
                        c.execute("INSERT OR IGNORE INTO sample_acquisition VALUES(?,?)",(sid,aid))
                        for field,val in zip(FIELDS,cells): c.execute("INSERT OR IGNORE INTO observation VALUES(?,?,?,?,?)",(sid,field,None if val is None else str(val),parse_number(val),UNITS.get(field)))
            return {"acquisition_id":aid,"validation":validation,"http_status":status,"sha256":digest,"stations":3 if validation=="valid" else 0,"samples":len(rows) if validation=="valid" else 0,"retry_after_seconds":retry_seconds,"error":error}
        finally: c.close()
    finally: os.close(lock_fd)

def verify(data: Path, db: Path):
    c=connect(db); errors=[]; checked=0; referenced={}
    for digest,rel in c.execute("SELECT DISTINCT sha256,raw_path FROM acquisition WHERE raw_path IS NOT NULL"):
        referenced[rel]=digest
    c.close(); present=set()
    raw_root=data/"raw"
    if raw_root.exists():
        for p in raw_root.rglob("*.json"):
            rel=str(p.relative_to(data)); present.add(rel); checked+=1
            if p.is_symlink() or not p.is_file(): errors.append({"path":rel,"issue":"not_regular_file"}); continue
            digest=hashlib.sha256(p.read_bytes()).hexdigest()
            if p.stem!=digest or p.parent.name!=digest[:2]: errors.append({"path":rel,"issue":"filename_hash_mismatch"})
            if rel in referenced and referenced[rel]!=digest: errors.append({"path":rel,"issue":"database_hash_mismatch"})
            if rel not in referenced: errors.append({"path":rel,"issue":"unreferenced_blob"})
    for rel in set(referenced)-present: errors.append({"path":rel,"issue":"missing_blob"})
    return {"checked":checked,"referenced":len(referenced),"errors":errors,"ok":not errors}

def status(db: Path, data: Path|None=None):
    c=connect(db)
    attempts=c.execute("SELECT COUNT(*),SUM(validation_status='valid'),SUM(validation_status!='valid') FROM acquisition").fetchone()
    latest=c.execute("SELECT MAX(completed_at_utc) FROM acquisition WHERE validation_status='valid'").fetchone()[0]
    last_attempt=c.execute("SELECT validation_status,completed_at_utc,error FROM acquisition ORDER BY rowid DESC LIMIT 1").fetchone()
    failure_streak=0
    for (result,) in c.execute("SELECT validation_status FROM acquisition ORDER BY rowid DESC"):
        if result=="valid": break
        failure_streak+=1
    items=c.execute("SELECT station_id,period,source_time_raw,first_seen_utc FROM sample_revision ORDER BY station_id,period,sample_id DESC").fetchall(); c.close()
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
    if last_attempt and last_attempt[0]!="valid": warnings.append(f"acquisition_interrupted:{last_attempt[0]}")
    if failure_streak: warnings.append(f"consecutive_failed_attempts:{failure_streak}")
    disk=None
    if data is not None:
        data.mkdir(parents=True,exist_ok=True); usage=shutil.disk_usage(data)
        disk={"free_bytes":usage.free,"total_bytes":usage.total,"free_fraction":usage.free/usage.total if usage.total else 0}
        if usage.free < 1_073_741_824 or (usage.total and usage.free/usage.total<0.05): warnings.append("low_disk_space")
    return {"attempts":attempts[0] or 0,"successes":attempts[1] or 0,"failures":attempts[2] or 0,"failure_streak":failure_streak,"last_attempt":last_attempt,"latest_success_utc":latest,"latest_by_station_period":newest,"disk":disk,"warnings":warnings}

def export_csv(db: Path, out: Path):
    c=connect(db); rows=c.execute("SELECT r.station_id,r.period,r.source_time_raw,o.field,o.raw_value,o.numeric_value,o.unit,r.payload_digest FROM sample_revision r JOIN observation o USING(sample_id) ORDER BY r.first_seen_utc,r.station_id,r.period,o.field").fetchall(); c.close()
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["station_id","period","source_time_raw","field","raw_value","numeric_value","unit","payload_digest"]); w.writerows(rows)
    return len(rows)

def coverage(db: Path, day: str|None=None):
    c=connect(db)
    stations={sid:{"periods":{}} for sid in STATIONS.values()}
    if day:
        start=f"{day}T00:00:00"; end=(dt.date.fromisoformat(day)+dt.timedelta(days=1)).isoformat()+"T00:00:00"
        rows=c.execute("SELECT r.station_id,r.period,COUNT(DISTINCT r.sample_id),COUNT(DISTINCT r.source_time_raw),MIN(r.source_time_raw),MAX(r.source_time_raw),COUNT(DISTINCT sa.acquisition_id) FROM sample_revision r JOIN sample_acquisition sa USING(sample_id) JOIN acquisition a USING(acquisition_id) WHERE a.completed_at_utc>=? AND a.completed_at_utc<? GROUP BY r.station_id,r.period ORDER BY r.station_id,r.period",(start,end)).fetchall()
    else:
        rows=c.execute("SELECT r.station_id,r.period,COUNT(DISTINCT r.sample_id),COUNT(DISTINCT r.source_time_raw),MIN(r.source_time_raw),MAX(r.source_time_raw),COUNT(DISTINCT sa.acquisition_id) FROM sample_revision r LEFT JOIN sample_acquisition sa USING(sample_id) GROUP BY r.station_id,r.period ORDER BY r.station_id,r.period").fetchall()
    c.close()
    for sid,period,samples,timestamps,first,last,links in rows:
        stations.setdefault(sid,{"periods":{}})["periods"][period]={"normalized_revisions":samples,"distinct_source_timestamps":timestamps,"first_source_time_raw":first,"last_source_time_raw":last,"acquisition_links":links}
    return {"generated_at_utc":utcnow(),"source_id":SOURCE_ID,"utc_date":day,"stations":stations}

def daily(data: Path, db: Path, day: str|None=None):
    today=dt.datetime.now(dt.timezone.utc).date()
    day=day or (today-dt.timedelta(days=1)).isoformat()
    try: dt.date.fromisoformat(day)
    except ValueError as e: raise ValueError("date must use YYYY-MM-DD") from e
    cov=coverage(db,day); coverage_path=data/"reports"/f"coverage_{day}.json"; coverage_hash=write_json_atomic(coverage_path,cov)
    c=connect(db); start=f"{day}T00:00:00"; end=(dt.date.fromisoformat(day)+dt.timedelta(days=1)).isoformat()+"T00:00:00"
    acquisitions=[dict(zip(("acquisition_id","requested_at_utc","completed_at_utc","http_status","validation_status","byte_count","sha256","raw_path","error"),row)) for row in c.execute("SELECT acquisition_id,requested_at_utc,completed_at_utc,http_status,validation_status,byte_count,sha256,raw_path,error FROM acquisition WHERE completed_at_utc>=? AND completed_at_utc<? ORDER BY completed_at_utc",(start,end)).fetchall()]
    c.close(); inventory=[]; root=data/"raw"
    if root.exists():
        for p in sorted(root.rglob("*.json")):
            if p.is_file() and not p.is_symlink(): inventory.append({"path":str(p.relative_to(data)),"size_bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
    manifest={"schema_version":"1","utc_date":day,"day_status":"complete" if dt.date.fromisoformat(day)<today else "in_progress","generated_at_utc":utcnow(),"source_id":SOURCE_ID,"acquisitions":acquisitions,"raw_archive":{"blob_count":len(inventory),"blobs":inventory},"coverage_path":str(coverage_path.relative_to(data)),"coverage_sha256":coverage_hash}
    path=data/"manifests"/f"{day}.json"; manifest_hash=write_json_atomic(path,manifest)
    return {"manifest_path":str(path),"manifest_sha256":manifest_hash,"coverage_path":str(coverage_path),"coverage_sha256":coverage_hash,"acquisitions_today":len(acquisitions),"raw_blobs":len(inventory)}

def main(argv=None):
    p=argparse.ArgumentParser(); p.add_argument("--data",type=Path,default=Path.home()/".local/share/cfi-aqm"); p.add_argument("--db",type=Path); sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("collect"); sub.add_parser("status"); sub.add_parser("verify"); sub.add_parser("coverage"); day=sub.add_parser("daily"); day.add_argument("--date")
    ex=sub.add_parser("export"); ex.add_argument("path",type=Path)
    a=p.parse_args(argv); db=a.db or a.data/"aqm.sqlite3"
    if a.cmd=="collect": result=collect(a.data,db)
    elif a.cmd=="status": result=status(db,a.data)
    elif a.cmd=="verify": result=verify(a.data,db)
    elif a.cmd=="coverage": result=coverage(db)
    elif a.cmd=="daily": result=daily(a.data,db,a.date)
    else: result={"rows":export_csv(db,a.path)}
    print(json.dumps(result,ensure_ascii=False,indent=2)); return 0 if result.get("validation","valid") in ("valid","overlap_skipped") and result.get("ok",True) else 1
if __name__=="__main__": raise SystemExit(main())
