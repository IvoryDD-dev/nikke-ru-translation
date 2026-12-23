"""Pack internal full dataset into public data/nikke_ru.jsonl.gz (EN replaced by sha256) + manifest."""
from __future__ import annotations

import collections
import gzip
import hashlib
import json
import pathlib
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
DATA = ROOT / "data"


def sha256_file(p, chunk=1024 * 1024):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(chunk), b""):
            h.update(c)
    return h.hexdigest()


def main():
    full = WORK / "nikke_ru_full.jsonl"
    if not full.exists():
        raise SystemExit("run build_nikke.py first: missing work/nikke_ru_full.jsonl")
    DATA.mkdir(exist_ok=True)
    out = DATA / "nikke_ru.jsonl.gz"
    per_table = collections.Counter()
    total = 0
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as fh:
        with full.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                h = hashlib.sha256(r["en"].encode("utf-8")).hexdigest()
                if h != r["en_sha256"]:
                    raise RuntimeError(f"hash mismatch for {r['table']} {r['key']}")
                rec = {"table": r["table"], "key": r["key"], "en_sha256": h, "ru": r["ru"]}
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                per_table[r["table"]] += 1
                total += 1
    ext = json.loads((WORK / "extract_manifest.json").read_text(encoding="utf-8"))
    bm = json.loads((WORK / "build_manifest.json").read_text(encoding="utf-8")) if (WORK / "build_manifest.json").exists() else {}
    manifest = {
        "project": "NIKKE RU",
        "version": "v1",
        "game": "GODDESS OF VICTORY: NIKKE (PC)",
        "game_version": "153.6.10",
        "source_language": "EN",
        "generated_at": time.strftime("%Y-%m-%d"),
        "dataset": {
            "file": "nikke_ru.jsonl.gz",
            "format": '{"table","key","en_sha256","ru"}',
            "rows": total,
            "size": out.stat().st_size,
            "sha256": sha256_file(out),
            "tables": dict(sorted(per_table.items())),
        },
        "source_extract": {"total_en_rows": ext["total_rows"], "unique_en_strings": ext["unique_en"]},
        "accepted": {"unique_strings": bm.get("accepted_strings"), "reasons": bm.get("reasons")},
        "staged_build": {
            "rows_translated": bm.get("rows_translated"),
            "tables": {k: {kk: v.get(kk) for kk in ("rows_translated", "output", "output_size", "output_sha256")} for k, v in (bm.get("tables") or {}).items()},
        },
        "notes": [
            "Dataset stores no original English text; only SHA-256 hashes of original EN strings.",
            "apply_translation.py decrypts NKDB Locale_*.lsc/.lss from your own game, verifies EN hashes and re-encrypts.",
            "No .nds signature bypass or anti-cheat bypass is included; modified tables need a loader that accepts unsigned files.",
            "SQLCipher-like keys and game files are not included.",
        ],
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"packed rows={total} size={out.stat().st_size} sha256={manifest['dataset']['sha256']}")


if __name__ == "__main__":
    main()
