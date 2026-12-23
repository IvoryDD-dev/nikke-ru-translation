"""Build patched NIKKE localization .lsc/.lss files from work/ru_gpt.jsonl.

Reads decrypted original SQLite tables (work/orig_sql/<Table>.sqlite), applies accepted
translations to the `en` column by Key, re-encrypts NKDB containers using original files
as templates, and verifies each rebuilt container by decrypting and comparing rows.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import pathlib
import re
import shutil
import sqlite3
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import nikke_qa as nqa
import nkdb

WORK = ROOT / "work"
BUILD = ROOT / "build"
CYR = re.compile(r"[А-Яа-яЁё]")


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "").strip())


def clean_len(s):
    return len(norm_ws(nqa.MARKUP_RE.sub("", s or "")))


def evaluate(en, raw):
    final, reason = nqa.post_check(en, raw)
    if reason == "ok":
        return final, "ok"
    if reason == "nontext_preserve":
        return None, "nontext_preserve"
    txt = (raw or "").strip()
    if not txt:
        return None, "empty"
    if reason in ("too_short", "too_long") and CYR.search(txt):
        src = clean_len(en)
        dst = clean_len(txt)
        ratio = dst / max(src, 1)
        if reason == "too_short" and ratio >= 0.30:
            return txt, "ok_short"
        if reason == "too_long" and ratio <= 4.5:
            return txt, "ok_long"
    if reason == "untranslated_line" and CYR.search(txt):
        return txt, "ok_untranslated_line"
    if reason in ("untranslated_line", "no_cyr") and norm_ws(txt) == norm_ws(en):
        return None, "preserve_" + reason
    return None, reason


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-build", action="store_true", help="only export accepted translations")
    args = ap.parse_args()
    t0 = time.time()
    manifest = json.loads((WORK / "extract_manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]

    unique = [json.loads(l) for l in (WORK / "unique_en.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    last = {}
    bad_lines = 0
    for l in (WORK / "ru_gpt.jsonl").read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        try:
            r = json.loads(l)
            last[r["idx"]] = r
        except Exception:
            bad_lines += 1
    print("checkpoint records:", len(last), "bad lines:", bad_lines, flush=True)

    overrides_path = WORK / "manual_overrides.json"
    overrides = json.loads(overrides_path.read_text(encoding="utf-8")) if overrides_path.exists() else {}
    en2ru = {}
    reasons = collections.Counter()
    non_ok = []
    preserved_en = set()
    for idx, r in sorted(last.items()):
        if idx >= len(unique):
            continue
        en = unique[idx]["en"]
        if str(idx) in overrides:
            new = overrides[str(idx)]
            if new != en:
                en2ru[en] = new
            reasons["manual"] += 1
            continue
        new, cat = evaluate(en, r.get("ru_raw") or "")
        reasons[cat] += 1
        if new is not None and new != en:
            en2ru[en] = new
        elif cat.startswith("preserve_") or cat in ("nontext_preserve", "unchanged"):
            preserved_en.add(en)
        else:
            non_ok.append({"idx": idx, "en": en[:240], "ru_raw": (r.get("ru_raw") or "")[:240], "reason": cat})
    # missing checkpoint idx
    have_idx = set(last)
    missing = [i for i in range(len(unique)) if i not in have_idx]
    print("evaluated:", len(last), "accepted strings:", len(en2ru), "missing:", len(missing), "non_ok:", len(non_ok), flush=True)
    print("reasons:", dict(reasons), flush=True)
    (WORK / "build_non_ok.json").write_text(json.dumps(non_ok[:5000], ensure_ascii=False, indent=1), encoding="utf-8")

    # export accepted dataset
    DATA = ROOT / "data"
    DATA.mkdir(exist_ok=True)
    rows_out = 0
    tables_stats = {}
    if not args.no_build:
        (WORK / "patched_sql").mkdir(exist_ok=True)
        (BUILD / "saus" / "raw").mkdir(parents=True, exist_ok=True)
        (BUILD / "lss").mkdir(parents=True, exist_ok=True)

    table_files = sorted((WORK / "tables").glob("*.jsonl"))
    dataset_tmp = WORK / "nikke_ru_full.jsonl"
    with dataset_tmp.open("w", encoding="utf-8", newline="\n") as df:
        for tf in table_files:
            table = tf.stem
            # find template info
            fmeta = None
            logical = None
            for lname, fm in files.items():
                if fm.get("table") == table:
                    fmeta = fm
                    logical = lname
                    break
            if fmeta is None:
                print("NO FILE META", table); continue
            # copy & patch sqlite
            src_sql = WORK / "orig_sql" / f"{table}.sqlite"
            dst_sql = WORK / "patched_sql" / f"{table}.sqlite"
            if not args.no_build:
                shutil.copy2(src_sql, dst_sql)
            con = sqlite3.connect(dst_sql) if not args.no_build else sqlite3.connect(f"file:{src_sql}?mode=ro", uri=True)
            updates = []
            table_rows = 0
            for l in tf.open(encoding="utf-8"):
                if not l.strip():
                    continue
                rec = json.loads(l)
                ru = en2ru.get(rec["en"])
                if not ru or ru == rec["en"]:
                    continue
                table_rows += 1
                updates.append((ru, rec["key"], rec["en"]))
                df.write(json.dumps({"table": table, "key": rec["key"], "en": rec["en"], "en_sha256": sha256_bytes(rec["en"].encode("utf-8")), "ru": ru}, ensure_ascii=False) + "\n")
            if not args.no_build and updates:
                con.execute("BEGIN")
                for ru, key, en in updates:
                    cur = con.execute(f'UPDATE "{table}" SET en=? WHERE Key=?', (ru, key))
                    if cur.rowcount != 1:
                        raise RuntimeError(f"{table} key {key!r}: rowcount {cur.rowcount}")
                con.commit()
                assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            if not args.no_build:
                con.close()
            rows_out += table_rows
            tables_stats[table] = {"rows_translated": table_rows, "logical_name": logical}
            if not args.no_build:
                # encrypt using original raw file as template
                if fmeta["source"] == "client_lss":
                    tmpl_path = pathlib.Path(r"C:\NIKKE\NIKKE\game\nikke_Data\StreamingAssets\lss") / fmeta["physical"]
                    out_path = BUILD / "lss" / fmeta["physical"]
                else:
                    tmpl_path = pathlib.Path(r"C:\NIKKE\Unity\com_proximabeta_NIKKE\com.shiftup.patch\saus\raw") / fmeta["physical"]
                    out_path = BUILD / "saus" / "raw" / fmeta["physical"]
                tmpl = tmpl_path.read_bytes()
                assert sha256_bytes(tmpl) == fmeta["sha256"], f"template sha mismatch {table}"
                new_sql = dst_sql.read_bytes()
                if fmeta["format"] == "nkdb":
                    rebuilt, est = nkdb.encrypt_bytes(new_sql, tmpl)
                else:
                    rebuilt, est = new_sql, {"encodedBytes": len(new_sql)}
                nkdb._atomic_write(out_path, rebuilt, overwrite=True)
                # verify by decrypt
                if fmeta["format"] == "nkdb":
                    _, vsql = nkdb.decrypt_bytes(out_path.read_bytes())
                else:
                    vsql = out_path.read_bytes()
                vp = WORK / f"_{table}.verify.sqlite"
                vp.write_bytes(vsql)
                vc = sqlite3.connect(f"file:{vp}?mode=ro", uri=True)
                n_bad = 0
                for ru, key, en in updates[:]:
                    got = vc.execute(f'SELECT en FROM "{table}" WHERE Key=?', (key,)).fetchone()
                    if not got or got[0] != ru:
                        n_bad += 1
                vc.close()
                vp.unlink(missing_ok=True)
                if n_bad:
                    raise RuntimeError(f"{table}: verification failed for {n_bad} rows")
                tables_stats[table]["output"] = str(out_path.relative_to(ROOT))
                tables_stats[table]["output_size"] = len(rebuilt)
                tables_stats[table]["output_sha256"] = sha256_bytes(rebuilt)
            print(f"{table:30} translated_rows={table_rows:7} accepted_strings={len(updates):7}", flush=True)

    if not args.no_build:
        print("built in %.1fs; rows translated=%d" % (time.time() - t0, rows_out), flush=True)
    else:
        print("dry export done in %.1fs; rows translatable=%d" % (time.time() - t0, rows_out), flush=True)
    bm = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "checkpoint_records": len(last),
        "accepted_strings": len(en2ru),
        "missing_idx": len(missing),
        "non_ok_count": len(non_ok),
        "reasons": dict(reasons),
        "rows_translated": rows_out,
        "tables": tables_stats,
    }
    (WORK / "build_manifest.json").write_text(json.dumps(bm, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
