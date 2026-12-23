"""Apply the Russian NIKKE localization dataset to a clean NIKKE PC client copy.

Datasets (default in ../data):
  nikke_ru.jsonl.gz     Locale_* tables: {"table","key","en_sha256","ru"}
  nikke_extra.jsonl.gz  CharacterSearchTable_en aliases, CharacterSkillSearchTable_en keywords, AppInfo

Decrypts NKDB containers from the user's own game installation, patches the SQLite
payloads, re-encrypts with the original template and verifies the rebuilt files.

Output layout (default: build/):
  build/lss/AppInfo.lsc, build/lss/Locale_*.lsc
  build/saus/raw/<hashed_name>.lsc

NOTE: this tool does not bypass or forge .nds Ed25519 signatures. Modified files are
intended for local/offline loaders or servers that accept modified localization tables
(e.g. a private-server setup). The official client may discard unsigned files.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import pathlib
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import nkdb

DATA = HERE.parent / "data"
EXTRA_TABLES = {"lss/CharacterSearchTable_en.lsc", "lss/CharacterSkillSearchTable_en.lsc"}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def discover_targets(game_dir: pathlib.Path, work_tmp: pathlib.Path):
    patch = game_dir / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch"
    saus = patch / "saus"
    lss = game_dir / "NIKKE" / "game" / "nikke_Data" / "StreamingAssets" / "lss"
    targets = {}
    for lsc in sorted(lss.glob("Locale_*.lsc")):
        targets[lsc.stem] = {"source": "client_lss", "path": lsc, "logical": lsc.name}
    appinfo = lss / "AppInfo.lsc"
    if appinfo.exists():
        targets["AppInfo"] = {"source": "client_lss", "path": appinfo, "logical": "AppInfo.lsc"}
    _, cat_sql = nkdb.decrypt_bytes((saus / "catalog.ndb").read_bytes())
    tmp = work_tmp / "saus_catalog.sqlite"
    tmp.write_bytes(cat_sql)
    con = __import__("sqlite3").connect(f"file:{tmp}?mode=ro", uri=True)
    raw_dir = saus / "raw"
    raw_set = {p.name for p in raw_dir.iterdir() if p.is_file()}
    for fid, key, h, ext, size in con.execute("SELECT file_id, key, hash, extension, size FROM files_rawtype"):
        if not (key.startswith("Locale_") or key.startswith("lss/Locale_") or key in EXTRA_TABLES):
            continue
        if not (key.endswith(".lsc") or key.endswith(".lss")):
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
    ap = argparse.ArgumentParser(description="Apply NIKKE RU translation data to clean Locale_*.lsc / AppInfo.lsc")
    ap.add_argument("--game-dir", default=r"C:\NIKKE")
    ap.add_argument("--data", default=str(DATA / "nikke_ru.jsonl.gz"))
    ap.add_argument("--extra", default=str(DATA / "nikke_extra.jsonl.gz"))
    ap.add_argument("--out-dir", default=str(HERE.parent / "build"))
    ap.add_argument("--tables", default="", help="comma-separated subset of Locale_* tables")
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
    extra_by_table = collections.defaultdict(list)
    if args.extra and pathlib.Path(args.extra).exists():
        with gzip.open(args.extra, "rt", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    r = json.loads(line)
                    extra_by_table[r["table"]].append(r)
    print(f"dataset tables={len(by_table)} rows={sum(len(v) for v in by_table.values())} extra_tables={len(extra_by_table)} extra_rows={sum(len(v) for v in extra_by_table.values())}", flush=True)

    results = {}
    with tempfile.TemporaryDirectory(prefix="nikke_ru_") as td:
        tmp = pathlib.Path(td)
        targets = discover_targets(game_dir, tmp)
        all_tables = sorted(set(by_table) | set(extra_by_table))
        for table in all_tables:
            tgt = targets.get(table)
            if not tgt:
                print(f"SKIP {table}: file not found in client")
                continue
            raw = tgt["path"].read_bytes()
            fmt = "nkdb" if raw[:4] == b"NKDB" else "raw"
            sql = nkdb.decrypt_bytes(raw)[1] if fmt == "nkdb" else raw
            sqlp = tmp / f"{table}.sqlite"
            sqlp.write_bytes(sql)
            con = __import__("sqlite3").connect(sqlp)
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            tbl = tables[0]
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')]
            updated = skipped = inserted = 0
            skip_detail = collections.Counter()
            if table in by_table:
                if "Key" not in cols or "en" not in cols:
                    con.close(); print(f"SKIP {table}: no Key/en columns"); continue
                recs = by_table[table]
                cur_map = {k: (v or "") for k, v in con.execute(f'SELECT Key, en FROM "{tbl}"')}
                updates = []
                for r in recs:
                    k = r["key"]
                    if k not in cur_map:
                        skipped += 1; skip_detail["missing_key"] += 1; continue
                    cur_hash = sha256_bytes(cur_map[k].encode("utf-8"))
                    if "en_sha256" in r and cur_hash != r["en_sha256"]:
                        skipped += 1; skip_detail["en_mismatch"] += 1; continue
                    if "en" in r and cur_map[k] != r["en"]:
                        skipped += 1; skip_detail["en_mismatch"] += 1; continue
                    updates.append((r["ru"], k))
                if updates:
                    con.execute("BEGIN")
                    con.executemany(f'UPDATE "{tbl}" SET en=? WHERE Key=?', updates)
                    con.commit()
                updated = len(updates)
            elif table == "AppInfo":
                app = {r["key"]: r["ru"] for r in extra_by_table[table] if r.get("ru")}
                updated = 0
                for k, ru in app.items():
                    cur = con.execute('UPDATE AppInfo SET en=? WHERE Key=?', (ru, k))
                    if cur.rowcount == 1: updated += 1
                    else: skip_detail["missing_key"] += 1
                con.commit()
            elif table == "CharacterSearchTable_en":
                existing = { (a or "").strip().casefold() for (a,) in con.execute('SELECT Alias FROM Aliases') }
                added = []
                for r in extra_by_table[table]:
                    ru = (r.get("ru") or "").strip()
                    if not ru: continue
                    if ru.casefold() in existing: skipped += 1; skip_detail["alias_exists"] += 1; continue
                    existing.add(ru.casefold()); added.append((ru, r["resource_id"]))
                if added:
                    con.execute("BEGIN"); con.executemany('INSERT INTO Aliases (Alias, ResourceId) VALUES (?, ?)', added); con.commit()
                inserted = len(added)
            elif table == "CharacterSkillSearchTable_en":
                existing = { ((a or "").casefold(), k) for a, k in con.execute('SELECT Locale, LocaleKey FROM Descriptions') }
                added = []
                for r in extra_by_table[table]:
                    ru = (r.get("ru") or "").strip()
                    if not ru: continue
                    key = r["locale_key"]
                    if (ru.casefold(), key) in existing: skipped += 1; skip_detail["keyword_exists"] += 1; continue
                    existing.add((ru.casefold(), key)); added.append((ru, key))
                if added:
                    con.execute("BEGIN"); con.executemany('INSERT INTO Descriptions (Locale, LocaleKey) VALUES (?, ?)', added); con.commit()
                inserted = len(added)
            ok_integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            con.close()
            if ok_integrity != "ok":
                raise RuntimeError(f"{table}: integrity_check failed: {ok_integrity}")
            new_sql = sqlp.read_bytes()
            if fmt == "nkdb":
                rebuilt, estats = nkdb.encrypt_bytes(new_sql, raw)
            else:
                rebuilt, estats = new_sql, {"encodedBytes": len(new_sql)}
            out_rel = (pathlib.Path("lss") / tgt["path"].name) if tgt["source"] == "client_lss" else (pathlib.Path("saus") / "raw" / tgt["path"].name)
            outp = out_dir / out_rel
            nkdb._atomic_write(outp, rebuilt, overwrite=True)
            # verify decrypt + integrity + changed rows
            vsql = nkdb.decrypt_bytes(outp.read_bytes())[1] if fmt == "nkdb" else outp.read_bytes()
            vp = tmp / f"{table}.verify.sqlite"; vp.write_bytes(vsql)
            vc = __import__("sqlite3").connect(f"file:{vp}?mode=ro", uri=True)
            if vc.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError(f"{table}: verify integrity_check failed")
            if table in by_table:
                bad = 0
                for ru, k in updates:
                    got = vc.execute(f'SELECT en FROM "{tbl}" WHERE Key=?', (k,)).fetchone()
                    if not got or got[0] != ru: bad += 1
                if bad: raise RuntimeError(f"{table}: verify failed for {bad} rows")
            elif table == "AppInfo":
                for k, ru in app.items():
                    got = vc.execute('SELECT en FROM AppInfo WHERE Key=?', (k,)).fetchone()
                    if not got or got[0] != ru: raise RuntimeError(f"AppInfo verify failed for {k}")
            vc.close()
            results[table] = {
                "logical_name": tgt["logical"], "rows_updated": updated, "rows_inserted": inserted, "rows_skipped": skipped,
                "skip_detail": dict(skip_detail), "output": out_rel.as_posix(), "output_size": len(rebuilt),
                "output_sha256": sha256_bytes(rebuilt), "template_sha256": sha256_bytes(raw), **estats,
            }
            print(f"{table:28} updated={updated:7} inserted={inserted:6} skipped={skipped:5} {dict(skip_detail) or ''} -> {out_rel.as_posix()}", flush=True)

    manifest = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": str(game_dir), "tables": results,
        "total_updated": sum(r["rows_updated"] for r in results.values()),
        "total_inserted": sum(r["rows_inserted"] for r in results.values()),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE tables={len(results)} updated={manifest['total_updated']} inserted={manifest['total_inserted']} in {manifest['elapsed_sec']}s -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
