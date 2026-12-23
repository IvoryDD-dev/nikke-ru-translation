"""Apply the Russian NIKKE localization dataset to a clean NIKKE PC client copy.

Reads data/nikke_ru.jsonl.gz ({"table","key","en","en_sha256","ru"}),
decrypts each Locale_*.lsc/.lss NKDB container from the user's own game installation,
updates the `en` column by Key (only when the current value matches the dataset `en`),
re-encrypts the container with the original header/template and verifies the result.

Output goes to --out-dir (default: build/) preserving relative layout:
  build/lss/<file>.lsc
  build/saus/raw/<hashed_name>.lsc

NOTE: this tool does not bypass or forge .nds Ed25519 signatures. Modified files are
intended for local/offline loaders or servers that accept modified localization tables
(e.g. a private server setup). The official client may discard unsigned files.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import nkdb

DEFAULT_DATA = HERE.parent / "data" / "nikke_ru.jsonl.gz"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def discover_targets(game_dir: pathlib.Path, work_tmp: pathlib.Path):
    patch = game_dir / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch"
    saus = patch / "saus"
    lss = game_dir / "NIKKE" / "game" / "nikke_Data" / "StreamingAssets" / "lss"
    targets = {}
    for lsc in sorted(lss.glob("Locale_*.lsc")):
        targets[lsc.stem] = {"source": "client_lss", "path": lsc, "logical": lsc.name}
    # map saus catalog keys -> physical raw files
    _, cat_sql = nkdb.decrypt_bytes((saus / "catalog.ndb").read_bytes())
    tmp = work_tmp / "saus_catalog.sqlite"
    tmp.write_bytes(cat_sql)
    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    raw_dir = saus / "raw"
    raw_set = {p.name for p in raw_dir.iterdir() if p.is_file()}
    for fid, key, h, ext, size in con.execute("SELECT file_id, key, hash, extension, size FROM files_rawtype"):
        if not key.startswith("Locale_") or not (key.endswith(".lsc") or key.endswith(".lss")):
            continue
        cand1 = hashlib.md5(key.encode("utf-8")).hexdigest() + ext
        cand2 = (h.hex() if isinstance(h, (bytes, bytearray)) else str(h)) + ext
        path = None
        if cand1 in raw_set:
            path = raw_dir / cand1
        elif cand2 in raw_set:
            path = raw_dir / cand2
        if path:
            targets[pathlib.Path(key).stem] = {"source": "saus_raw", "path": path, "logical": key}
    con.close()
    tmp.unlink(missing_ok=True)
    return targets


def main():
    ap = argparse.ArgumentParser(description="Apply NIKKE RU translation data to clean Locale_*.lsc files")
    ap.add_argument("--game-dir", default=r"C:\NIKKE", help="NIKKE installation root (contains NIKKE and Unity folders)")
    ap.add_argument("--data", default=str(DEFAULT_DATA), help="nikke_ru.jsonl.gz")
    ap.add_argument("--out-dir", default=str(HERE.parent / "build"), help="output directory for rebuilt files")
    ap.add_argument("--tables", default="", help="comma-separated subset of tables (Locale_...)")
    args = ap.parse_args()
    t0 = time.time()
    game_dir = pathlib.Path(args.game_dir)
    out_dir = pathlib.Path(args.out_dir)
    only = {x.strip() for x in args.tables.split(",") if x.strip()}

    by_table = collections.defaultdict(list)
    with gzip.open(args.data, "rt", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            if r["table"] in only or not only:
                by_table[r["table"]].append(r)
    print(f"dataset tables={len(by_table)} rows={sum(len(v) for v in by_table.values())}", flush=True)

    with tempfile.TemporaryDirectory(prefix="nikke_ru_") as td:
        tmp = pathlib.Path(td)
        targets = discover_targets(game_dir, tmp)
        results = {}
        for table in sorted(by_table):
            recs = by_table[table]
            tgt = targets.get(table)
            if not tgt:
                print(f"SKIP {table}: file not found in client"); continue
            raw = tgt["path"].read_bytes()
            fmt = "nkdb" if raw[:4] == b"NKDB" else "raw"
            sql = nkdb.decrypt_bytes(raw)[1] if fmt == "nkdb" else raw
            sqlp = tmp / f"{table}.sqlite"
            sqlp.write_bytes(sql)
            con = sqlite3.connect(sqlp)
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            tbl = tables[0]
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')]
            if "Key" not in cols or "en" not in cols:
                con.close(); print(f"SKIP {table}: no Key/en columns"); continue
            cur = con.execute(f'SELECT Key, en FROM "{tbl}"')
            cur_map = {k: (v or "") for k, v in cur.fetchall()}
            updates = []
            skipped = collections.Counter()
            for r in recs:
                k = r["key"]
                if k not in cur_map:
                    skipped["missing_key"] += 1; continue
                cur_hash = sha256_bytes(cur_map[k].encode("utf-8"))
                if "en_sha256" in r and cur_hash != r["en_sha256"]:
                    skipped["en_mismatch"] += 1; continue
                if "en" in r and cur_map[k] != r["en"]:
                    skipped["en_mismatch"] += 1; continue
                updates.append((r["ru"], k))
            if updates:
                con.execute("BEGIN")
                con.executemany(f'UPDATE "{tbl}" SET en=? WHERE Key=?', updates)
                con.commit()
            ok_integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            con.close()
            if ok_integrity != "ok":
                raise RuntimeError(f"{table}: integrity_check failed: {ok_integrity}")
            new_sql = sqlp.read_bytes()
            if fmt == "nkdb":
                rebuilt, estats = nkdb.encrypt_bytes(new_sql, raw)
            else:
                rebuilt, estats = new_sql, {"encodedBytes": len(new_sql)}
            if tgt["source"] == "client_lss":
                out_rel = pathlib.Path("lss") / tgt["path"].name
            else:
                out_rel = pathlib.Path("saus") / "raw" / tgt["path"].name
            outp = out_dir / out_rel
            nkdb._atomic_write(outp, rebuilt, overwrite=True)
            # verify decrypt + updated rows
            vsql = nkdb.decrypt_bytes(outp.read_bytes())[1] if fmt == "nkdb" else outp.read_bytes()
            vp = tmp / f"{table}.verify.sqlite"; vp.write_bytes(vsql)
            vc = sqlite3.connect(f"file:{vp}?mode=ro", uri=True)
            bad = 0
            for ru, k in updates[:]:
                got = vc.execute(f'SELECT en FROM "{tbl}" WHERE Key=?', (k,)).fetchone()
                if not got or got[0] != ru:
                    bad += 1
            vc.close()
            if bad:
                raise RuntimeError(f"{table}: verify failed for {bad} rows")
            results[table] = {
                "logical_name": tgt["logical"], "rows_total": len(recs), "rows_updated": len(updates),
                "skipped": dict(skipped), "output": out_rel.as_posix(), "output_size": len(rebuilt),
                "output_sha256": sha256_bytes(rebuilt), "template_sha256": sha256_bytes(raw), **estats,
            }
            print(f"{table:28} updated={len(updates):7} skipped={dict(skipped)} -> {out_rel.as_posix()} ({len(rebuilt)} bytes)", flush=True)

    manifest = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": str(game_dir),
        "tables": results,
        "total_updated": sum(r["rows_updated"] for r in results.values()),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE tables={len(results)} total_updated={manifest['total_updated']} in {manifest['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
