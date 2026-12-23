"""Extract English localization tables from the local NIKKE PC client into work/.

Reads only the user's own game installation; decrypts NKDB containers to raw SQLite
in work/orig_sql and exports every non-empty `en` string to work/tables/<Table>.jsonl.
"""
from __future__ import annotations

import collections
import hashlib
import json
import pathlib
import sqlite3
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import nkdb

ROOT = HERE.parent
WORK = ROOT / "work"
GAME = pathlib.Path(r"C:\NIKKE")
PATCH = GAME / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch"
SAUS = PATCH / "saus"
LSS = GAME / "NIKKE" / "game" / "nikke_Data" / "StreamingAssets" / "lss"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def map_saus_files():
    _, cat_sql = nkdb.decrypt_bytes((SAUS / "catalog.ndb").read_bytes())
    tmp = WORK / "_saus_catalog.sqlite"
    tmp.write_bytes(cat_sql)
    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    raw_dir = SAUS / "raw"
    raw_set = {p.name for p in raw_dir.iterdir() if p.is_file()}
    mapping = {}
    meta = {}
    for fid, key, h, ext, size in con.execute("SELECT file_id, key, hash, extension, size FROM files_rawtype"):
        cand1 = hashlib.md5(key.encode("utf-8")).hexdigest() + ext
        cand2 = h.hex() + ext
        path = None
        if cand1 in raw_set:
            path = raw_dir / cand1
        elif cand2 in raw_set:
            path = raw_dir / cand2
        if path:
            mapping[key] = path
            meta[key] = {"file_id": fid, "hash": h.hex() if isinstance(h, (bytes, bytearray)) else str(h), "ext": ext, "size": size, "physical": path.name}
    con.close()
    tmp.unlink(missing_ok=True)
    return mapping, meta


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Extract EN Locale_* tables from local NIKKE PC installation")
    ap.add_argument("--game-dir", default=r"C:\NIKKE", help="NIKKE root folder containing NIKKE and Unity folders")
    args = ap.parse_args()
    global GAME, PATCH, SAUS, LSS
    GAME = pathlib.Path(args.game_dir)
    PATCH = GAME / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch"
    SAUS = PATCH / "saus"
    LSS = GAME / "NIKKE" / "game" / "nikke_Data" / "StreamingAssets" / "lss"
    t0 = time.time()
    (WORK / "orig_sql").mkdir(parents=True, exist_ok=True)
    (WORK / "tables").mkdir(parents=True, exist_ok=True)

    mapping, meta = map_saus_files()
    targets = []
    for lsc in sorted(LSS.glob("Locale_*.lsc")):
        targets.append({"logical_name": lsc.name, "source": "client_lss", "path": lsc})
    for key, path in sorted(mapping.items()):
        if not (key.startswith("Locale_") or key.startswith("lss/Locale_")):
            continue
        if not (key.endswith(".lsc") or key.endswith(".lss")):
            continue
        targets.append({"logical_name": key, "source": "saus_raw", "path": path})

    table_stats = {}
    files = {}
    all_rows = []  # (table, key, en)
    for it in targets:
        key = it["logical_name"]
        raw = it["path"].read_bytes()
        fmt = "nkdb" if raw[:4] == b"NKDB" else "raw"
        if fmt == "nkdb":
            _, sql = nkdb.decrypt_bytes(raw)
        else:
            sql = raw
        if not sql.startswith(b"SQLite format 3\x00"):
            print("SKIP non-sqlite", key, len(raw)); continue
        sql_path = WORK / "orig_sql" / (pathlib.Path(key).stem + ".sqlite")
        sql_path.write_bytes(sql)
        con = sqlite3.connect(f"file:{sql_path}?mode=ro", uri=True)
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if not tables:
            print("SKIP no tables", key); con.close(); continue
        tbl = tables[0]
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')]
        if "Key" not in cols or "en" not in cols:
            print("SKIP no Key/en", key, cols); con.close(); continue
        rows = con.execute(f'SELECT Key, en FROM "{tbl}" WHERE en IS NOT NULL AND en != "" ORDER BY Key').fetchall()
        con.close()
        n_chars = 0
        with (WORK / "tables" / f"{tbl}.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
            for k, en in rows:
                if not isinstance(en, str):
                    continue
                fh.write(json.dumps({"table": tbl, "key": k, "en": en}, ensure_ascii=False) + "\n")
                all_rows.append((tbl, k, en))
                n_chars += len(en)
        files[key] = {
            "source": it["source"], "physical": it["path"].name, "format": fmt,
            "size": len(raw), "sha256": sha256_bytes(raw), "sqlite_sha256": sha256_bytes(sql),
            "table": tbl, "columns": cols,
        }
        table_stats[tbl] = {"logical_name": key, "rows": len(rows), "chars": n_chars}
        print(f"{key:40} -> {tbl:30} rows={len(rows):7} chars={n_chars:10}", flush=True)

    # unique EN strings across all tables
    uniq = {}
    idx_of = {}
    unique_rows = []
    for tbl, k, en in all_rows:
        j = idx_of.get(en)
        if j is None:
            j = len(unique_rows)
            idx_of[en] = j
            unique_rows.append(en)
    print("total rows", len(all_rows), "unique EN", len(unique_rows), "unique chars", sum(len(s) for s in unique_rows), flush=True)
    with (WORK / "unique_en.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for i, en in enumerate(unique_rows):
            fh.write(json.dumps({"idx": i, "en": en, "chars": len(en)}, ensure_ascii=False) + "\n")

    manifest = {
        "client": str(GAME),
        "client_version": "153.6.10",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tables": table_stats,
        "files": files,
        "total_rows": len(all_rows),
        "unique_en": len(unique_rows),
        "unique_chars": sum(len(s) for s in unique_rows),
    }
    (WORK / "extract_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("done in %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
