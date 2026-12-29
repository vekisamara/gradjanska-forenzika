#!/usr/bin/env python3
"""Read-only comparison of a pre-migration CFI-AQM data tree and its copy."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

TABLES = ("acquisition", "sample_revision", "observation", "sample_acquisition", "event")

def connect_readonly(path: Path):
    return sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)

def db_rows(path: Path, table: str):
    c=connect_readonly(path/"aqm.sqlite3")
    info=c.execute(f"PRAGMA table_info({table})").fetchall()
    if not info:
        c.close(); raise ValueError(f"missing database table: {table}")
    columns=[x[1] for x in info]
    pk=[x[1] for x in sorted((x for x in info if x[5]),key=lambda x:x[5])]
    if not pk:
        c.close(); raise ValueError(f"table has no primary key: {table}")
    rows=c.execute(f"SELECT * FROM {table}").fetchall(); c.close()
    indexes=[columns.index(name) for name in pk]
    return {tuple(row[i] for i in indexes):tuple(row) for row in rows}

def raw_inventory(path: Path):
    root=path/"raw"
    if not root.exists(): return {}
    result={}
    for item in root.rglob("*.json"):
        if item.is_symlink() or not item.is_file():
            result[str(item.relative_to(path))]=None
        else:
            result[str(item.relative_to(path))]=hashlib.sha256(item.read_bytes()).hexdigest()
    return result

def integrity(path: Path):
    c=connect_readonly(path/"aqm.sqlite3")
    result=c.execute("PRAGMA integrity_check").fetchone()[0]; c.close()
    return result

def compare_migrations(source: Path, target: Path):
    table_results={}; preserved=True
    for table in TABLES:
        old=db_rows(source,table); new=db_rows(target,table)
        missing=[key for key,row in old.items() if key not in new or new[key]!=row]
        table_results[table]={"source_rows":len(old),"target_rows":len(new),"preserved_rows":len(old)-len(missing),"missing_or_changed":len(missing)}
        preserved &= not missing
    old_raw=raw_inventory(source); new_raw=raw_inventory(target)
    missing_raw=[name for name,digest in old_raw.items() if new_raw.get(name)!=digest]
    source_integrity=integrity(source); target_integrity=integrity(target)
    ok=preserved and not missing_raw and source_integrity=="ok" and target_integrity=="ok"
    return {"ok":ok,"database_integrity":{"source":source_integrity,"target":target_integrity},"tables":table_results,"raw":{"source_blobs":len(old_raw),"target_blobs":len(new_raw),"source_blobs_preserved":len(old_raw)-len(missing_raw),"missing_or_changed":len(missing_raw)},"new_target_rows_and_blobs_allowed":True}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True,help="old CFI-AQM data directory")
    parser.add_argument("--target",type=Path,required=True,help="migrated CFI-AQM data directory")
    args=parser.parse_args(argv)
    result=compare_migrations(args.source,args.target)
    print(json.dumps(result,indent=2,sort_keys=True))
    return 0 if result["ok"] else 1

if __name__=="__main__": raise SystemExit(main())
