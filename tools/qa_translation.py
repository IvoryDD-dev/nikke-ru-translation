"""Local QA for the NIKKE RU translation dataset.

Compares data/nikke_ru.jsonl.gz against the original English tables from the
user's own game copy (via tools/nkdb.py) and reports rows that are likely to
need editing: broken tags/placeholders, length anomalies, leftover Latin text,
glossary/terminology inconsistencies, calques, punctuation problems, etc.

Read-only: does not modify the dataset or game files.
License: MIT.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import pathlib
import re
import sqlite3
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import nkdb
import apply_translation as at

TOKEN_RE = re.compile(r"</?(?:color|word_group|size|b)(?:=[^<>]*)?>|\{[^{}]+\}|\[\[/?REDACT\]\]|%[sd]|\\n", re.I)
LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9'’\-]+")
CYR_RE = re.compile(r"[А-Яа-яЁё]")
EN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# Latin words that are intentionally kept in Russian game text.
ALLOWED_LATIN = {
    "NIKKE", "Nikke", "SSR", "SR", "R", "HP", "ATK", "DEF", "SP", "EVA", "AP", "EXP",
    "CPU", "ID", "LV", "Lv", "PVP", "NPC", "UI", "OK", "BFG", "STR", "BOSS", "Boss",
    "F8I", "iDoll", "P.S", "D-Wave", "D", "EX", "A", "B", "C", "S", "T", "V", "X",
    "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII",
    "Complete",  # kept below only if uppercase; see check_latin()
}

CALQUE_PATTERNS = [
    (r"\bявля(?:ет|ют)ся\b", "copula_является"),
    (r"\bосуществля", "officialese_осуществлять"),
    (r"\bкастомизац", "calque_кастомизация"),
    (r"Дарк[\s-]?Нет", "calque_даркнет"),
    (r"\bпользовател\w*\s+навыка\b", "calque_пользователь_навыка"),
    (r"большая\s+жалость", "calque_большая_жалость"),
    (r"\bПроизводительно", "calque_производительно"),
    (r"\bпо-крупному\b", "idiom_по-крупному"),
    (r"\bданн(?:ый|ая|ое|ую|ого|ому|ой|ом)\b", "officialese_данный"),
    (r"Похоже,\s+что\s+когда", "calque_похоже_что_когда"),
]

VY_RE = re.compile(r"\b(?:вы|вас|вам|ваш|ваша|ваше|ваши|вашего|вашей|ваших|вашим|вашу|вами|вы|вы)\b", re.I)
TY_RE = re.compile(r"\b(?:ты|тебя|тебе|тобой|твой|твоя|твоё|твое|твои|твоего|твоей|твоих|твоим|твою)\b", re.I)


def load_glossary(path: pathlib.Path) -> list[tuple[str, str, str]]:
    out = []
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            out.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
    return out


def ru_stems(ru: str) -> list[str]:
    words = re.findall(r"[А-Яа-яЁё]{5,}", ru)
    return [w[:4].lower() for w in words]


def check_row(en: str, ru: str, glossary: list[tuple[str, str, str]]) -> list[str]:
    issues: list[str] = []
    en_s = en or ""
    ru_s = ru or ""
    en_clean = TOKEN_RE.sub("", en_s)
    ru_clean = TOKEN_RE.sub("", ru_s)

    # 1. Structure: tags, placeholders, newlines, edge whitespace.
    if sorted(TOKEN_RE.findall(en_s)) != sorted(TOKEN_RE.findall(ru_s)):
        issues.append("token_mismatch")
    if en_s.count("\n") != ru_s.count("\n"):
        issues.append("newline_mismatch")
    if (en_s[:1].isspace(), en_s[-1:].isspace()) != (ru_s[:1].isspace(), ru_s[-1:].isspace()):
        issues.append("edge_whitespace")
    if re.search(r"[ \t]{2,}", ru_s):
        issues.append("double_space")

    # 2. Length sanity.
    if len(en_clean.strip()) >= 14:
        ratio = len(ru_clean.strip()) / max(1, len(en_clean.strip()))
        if ratio < 0.34:
            issues.append("too_short")
        elif ratio > 3.5:
            issues.append("too_long")

    # 3. Cyrillic / Latin handling.
    ru_plain = ru_clean.strip()
    if EN_WORD_RE.search(en_clean) and ru_plain and not CYR_RE.search(ru_plain):
        same_as_en = ru_plain.upper() == en_clean.strip().upper()
        short_abbr = ru_plain.isupper() and len(ru_plain) <= 8
        if not same_as_en and not short_abbr and LATIN_RE.search(ru_plain):
            issues.append("no_cyrillic")
    latin = []
    for tok in LATIN_RE.findall(ru_clean):
        if tok in ALLOWED_LATIN:
            continue
        if tok.isupper() and len(tok) <= 6:
            continue
        if len(tok) <= 1:
            continue
        latin.append(tok)
    if latin:
        issues.append("latin_leak")

    # 4. Glossary compliance (candidate signal; may have false positives).
    ru_low = ru_s.lower()
    for en_term, kind, ru_term in glossary:
        if ru_term.lower() == en_term.lower():
            continue
        pat = r"(?<![A-Za-z0-9])" + re.escape(en_term) + r"(?:s|es)?(?![A-Za-z0-9])"
        if re.search(pat, en_s, re.I):
            stems = ru_stems(ru_term)
            if stems and not all(st in ru_low for st in stems):
                issues.append("glossary:" + en_term)
                break

    # 5. Calques / officialese.
    for pat, name in CALQUE_PATTERNS:
        if re.search(pat, ru_s, re.I):
            issues.append("calque:" + name)

    # 6. Mixed TY/VY within one line (rare, but a real register glitch).
    if VY_RE.search(ru_s) and TY_RE.search(ru_s):
        issues.append("mix_vy_ty")

    # 7. Punctuation.
    if re.search(r"[ \t]+[.,;:!?](?:\s|$)", ru_s) and "..." not in ru_s:
        issues.append("space_before_punct")
    # Closing quote on a continuation line without an opening one is normal
    # when a long line was split into several rows; the same for an opening
    # quote on a line that ends with a comma. Flag only a self-contained line
    # that ends with sentence-final punctuation but has an unclosed «.
    if ru_s.count("«") > ru_s.count("»") and re.search(r"[.!?…][»\"']?\s*$", ru_s) and not ru_s.rstrip().endswith((",", "—", "-")):
        issues.append("unbalanced_quotes")
    if en_clean.count("(") == en_clean.count(")") and ru_clean.count("(") != ru_clean.count(")"):
        issues.append("unbalanced_parens")

    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game-dir", default=r"C:\NIKKE")
    ap.add_argument("--data", default=str(HERE.parent / "data" / "nikke_ru.jsonl.gz"))
    ap.add_argument("--glossary", default=str(HERE.parent / "data" / "glossary_ru.tsv"))
    ap.add_argument("--out-dir", default=str(HERE.parent / "qa"))
    ap.add_argument("--limit", type=int, default=0, help="limit rows per table for quick tests (0 = all)")
    args = ap.parse_args()

    t0 = time.time()
    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    by_table: dict[str, dict[str, str]] = collections.defaultdict(dict)
    with gzip.open(args.data, "rt", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            by_table[r["table"]][r["key"]] = r["ru"]
    print(f"dataset tables={len(by_table)} rows={sum(len(v) for v in by_table.values())}", flush=True)

    glossary = load_glossary(pathlib.Path(args.glossary))
    cand_path = out_dir / "qa_candidates.jsonl"
    summary: dict = {"rows_total": 0, "rows_flagged": 0, "by_issue": collections.Counter(), "by_table": {}, "examples": collections.defaultdict(list), "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "game_dir": args.game_dir}
    flagged_rows = []

    with tempfile.TemporaryDirectory(prefix="nikke_qa_") as td:
        tmp = pathlib.Path(td)
        targets = at.discover_targets(pathlib.Path(args.game_dir), tmp)
        print(f"game targets={len(targets)} in {time.time() - t0:.1f}s", flush=True)
        for table, tgt in sorted(targets.items()):
            if table not in by_table:
                continue
            raw = tgt["path"].read_bytes()
            sql = nkdb.decrypt_bytes(raw)[1] if raw[:4] == b"NKDB" else raw
            sqlp = tmp / f"{table}.sqlite"
            sqlp.write_bytes(sql)
            con = sqlite3.connect(sqlp)
            tbl = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")][0]
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')]
            if "Key" not in cols or "en" not in cols:
                con.close()
                continue
            ru_map = by_table[table]
            n = 0
            flagged = 0
            counts = collections.Counter()
            for key, en in con.execute(f'SELECT Key, en FROM "{tbl}"'):
                ru = ru_map.get(key)
                if ru is None:
                    continue
                n += 1
                issues = check_row(en or "", ru, glossary)
                if not issues:
                    continue
                flagged += 1
                for it in issues:
                    counts[it.split(":", 1)[0]] += 1
                flagged_rows.append({"table": table, "key": key, "issues": issues, "en": en, "ru": ru})
                for it in issues:
                    base = it.split(":", 1)[0]
                    if len(summary["examples"][base]) < 8:
                        summary["examples"][base].append({"table": table, "key": key, "en": (en or "")[:220], "ru": (ru or "")[:220]})
                if args.limit and n >= args.limit:
                    break
            con.close()
            summary["rows_total"] += n
            summary["rows_flagged"] += flagged
            summary["by_issue"].update(counts)
            summary["by_table"][table] = {"rows": n, "flagged": flagged, "by_issue": dict(counts)}
            print(f"{table}: rows={n} flagged={flagged} {dict(counts)}", flush=True)

    cb = summary["by_issue"]
    # split glossary:* and calque:* counters for readability
    detail = collections.Counter()
    for r in flagged_rows:
        for it in r["issues"]:
            detail[it] += 1
    summary["issue_detail"] = dict(detail.most_common())
    summary["by_issue"] = dict(cb.most_common())
    (out_dir / "qa_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    with cand_path.open("w", encoding="utf-8", newline="\n") as fh:
        for r in flagged_rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nTOTAL rows={summary['rows_total']} flagged={summary['rows_flagged']} ({100.0 * summary['rows_flagged'] / max(1, summary['rows_total']):.2f}%) unique={len({(r['table'], r['key']) for r in flagged_rows})}")
    print("issues:", json.dumps(summary["by_issue"], ensure_ascii=False))
    print(f"report: {out_dir / 'qa_report.json'}\ncandidates: {cand_path}\nelapsed {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
