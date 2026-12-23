"""Mass-translate NIKKE unique EN strings with GPT-4.1-mini (Azure) + postcheck.

Env:
  NIKKE_WORKERS=10        parallel requests
  NIKKE_MAX_CHARS=1400    max total EN chars per request chunk
  NIKKE_MAX_ITEMS=28      max items per request chunk
  NIKKE_MAX_TOKENS=6000   max_tokens for completion
  NIKKE_LIMIT=0           optional limit of todo items (for testing)
Checkpoint: work/ru_gpt.jsonl (append-only JSONL, last record per idx wins).
"""
from __future__ import annotations

import collections
import json
import os
import pathlib
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, r"C:\Users\Windoof\Documents\Standardprojekt\bluearchive")
import nikke_qa as qa
import run_qa_en_v1 as ba  # Azure/OpenCode credentials & endpoints (local runtime config)

WORKERS = int(os.environ.get("NIKKE_WORKERS", "10"))
MAX_CHARS = int(os.environ.get("NIKKE_MAX_CHARS", "1400"))
MAX_ITEMS = int(os.environ.get("NIKKE_MAX_ITEMS", "28"))
MAX_TOKENS = int(os.environ.get("NIKKE_MAX_TOKENS", "6000"))
LIMIT = int(os.environ.get("NIKKE_LIMIT", "0") or "0")
OUT = ROOT / "work" / "ru_gpt.jsonl"
PROMPT = (ROOT / "tools" / "prompt_nikke_en_v1.txt").read_text(encoding="utf-8")
SID = os.environ.get("OPENCODE_SESSION_ID", "ses_nikke")
DS_API = "https://opencode.ai/inference/openai/v1/chat/completions"
DS_MODEL = "opencode-go/deepseek-v4.1-flash"

_pause_lock = threading.Lock()
_pause_until = 0.0
_stats_lock = threading.Lock()
_http429 = 0


def _wait_pause():
    while True:
        with _pause_lock:
            rem = _pause_until - time.time()
        if rem <= 0:
            return
        time.sleep(min(rem, 1.0))


def _set_pause(seconds):
    global _pause_until
    with _pause_lock:
        _pause_until = max(_pause_until, time.time() + seconds)


def _parse_items(content):
    content = (content or "").strip()
    content = re.sub(r"^```(?:json)?\s*|```$", "", content, flags=re.S).strip()
    o = json.loads(content)
    got = o.get("items", o) if isinstance(o, dict) else o
    return {it["uid"]: it.get("ru", "") for it in got if isinstance(it, dict) and "uid" in it}


def call_gpt_items(items, extra_user=None):
    uid_items = [{"uid": x["uid"], "en": x["en"]} for x in items]
    msgs = [{"role": "system", "content": PROMPT}, {"role": "user", "content": json.dumps(uid_items, ensure_ascii=False)}]
    if extra_user:
        msgs.append({"role": "user", "content": extra_user})
    body = json.dumps({"model": ba.MODEL_AZURE, "messages": msgs, "temperature": 0.2, "max_tokens": MAX_TOKENS}, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {ba.KEY_AZURE}", "Content-Type": "application/json"}
    last = None
    for attempt in range(8):
        _wait_pause()
        try:
            req = urllib.request.Request(ba.API_AZURE, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read().decode("utf-8"))
            content = (d["choices"][0]["message"].get("content") or "").strip()
            if not content:
                raise ValueError("empty content finish=" + str(d["choices"][0].get("finish_reason")))
            return _parse_items(content)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                global _http429
                with _stats_lock:
                    _http429 += 1
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = float(ra) if ra and ra.replace(".", "", 1).isdigit() else (3 + attempt * 2)
                _set_pause(wait + random.uniform(0, 1.5))
                continue
            if e.code == 400:
                raise
            time.sleep(1.5 + attempt)
        except Exception as e:
            last = e
            time.sleep(1.5 + attempt)
    raise last


def call_ds_items(items, extra_user=None):
    uid_items = [{"uid": x["uid"], "en": x["en"]} for x in items]
    msgs = [{"role": "system", "content": PROMPT}, {"role": "user", "content": json.dumps(uid_items, ensure_ascii=False)}]
    if extra_user:
        msgs.append({"role": "user", "content": extra_user})
    body = json.dumps({"model": DS_MODEL, "messages": msgs, "temperature": 0.2, "max_tokens": 8192}, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {ba._ds_token()}", "Content-Type": "application/json", "User-Agent": "opencode-cli/1.0", "x-opencode-session": SID}
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(DS_API, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.loads(r.read().decode("utf-8"))
            content = (d["choices"][0]["message"].get("content") or "").strip()
            if not content:
                raise ValueError("empty content")
            return _parse_items(content)
        except Exception as e:
            last = e
            time.sleep(2 + attempt * 2)
    raise last


def _split_call(call_fn, chunk):
    """Call provider; on HTTP 400 bisect chunk to isolate content-filtered item(s)."""
    try:
        return call_fn(chunk), None
    except urllib.error.HTTPError as e:
        if e.code == 400 and len(chunk) > 1:
            mid = len(chunk) // 2
            a, ea = _split_call(call_fn, chunk[:mid])
            b, eb = _split_call(call_fn, chunk[mid:])
            res = {}
            if a:
                res.update(a)
            if b:
                res.update(b)
            return res, (ea or eb)
        return None, e
    except Exception as e:
        return None, e


def process_chunk(chunk):
    call_fn = lambda c, extra_user=None: call_gpt_items(c, extra_user=extra_user)
    got, err = _split_call(call_fn, chunk)
    got = got or {}
    missing = [x for x in chunk if x["uid"] not in got]
    if missing and isinstance(err, urllib.error.HTTPError) and err.code == 400:
        try:
            got.update(call_ds_items(missing))
            err = None
        except Exception as e2:
            err = e2
    recs = []
    retry = []
    for x in chunk:
        if x["uid"] not in got:
            recs.append({"idx": x["idx"], "en": x["en"], "ru_raw": "", "ru": x["en"], "postcheck": "request_error", "error": str(err)[:300]})
            continue
        raw = got.get(x["uid"], "")
        final, reason = qa.post_check(x["en"], raw)
        rec = {"idx": x["idx"], "en": x["en"], "ru_raw": raw, "ru": final, "postcheck": reason}
        recs.append(rec)
        if reason not in ("ok", "nontext_preserve"):
            retry.append(x)
    if retry:
        got2 = {}
        err2 = None
        try:
            got2, err2 = _split_call(lambda c: call_gpt_items(c, extra_user="Исправь ошибки: сохрани все теги/плейсхолдеры/переносы строк 1:1; переведи каждую смысловую строку на русский без английских остатков; не добавляй теги и лишние детали. Верни JSON items для всех uid."), retry)
            got2 = got2 or {}
        except Exception as e:
            err2 = e
        for rec in recs:
            if rec["postcheck"] in ("ok", "nontext_preserve") or rec["postcheck"] == "request_error":
                continue
            x = next(y for y in chunk if y["idx"] == rec["idx"])
            raw2 = got2.get(x["uid"], "")
            if raw2:
                final2, reason2 = qa.post_check(x["en"], raw2)
                rec.update({"ru_raw": raw2, "ru": final2, "postcheck": reason2, "retried": True})
    return recs


def build_chunks(todo, max_chars, max_items):
    chunks = []
    cur = []
    cur_chars = 0
    for x in todo:
        l = len(x["en"]) + 24
        if cur and (len(cur) >= max_items or cur_chars + l > max_chars):
            chunks.append(cur)
            cur = []
            cur_chars = 0
        cur.append(x)
        cur_chars += l
    if cur:
        chunks.append(cur)
    return chunks


def main():
    items = [json.loads(l) for l in (ROOT / "work" / "unique_en.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    all_items = [{"idx": r["idx"], "uid": f"e{r['idx']}", "en": r["en"]} for r in items]
    done = {}
    if OUT.exists():
        for l in OUT.read_text(encoding="utf-8").splitlines():
            if not l.strip():
                continue
            try:
                r = json.loads(l)
                done[r["idx"]] = r
            except Exception:
                pass
    done_ok = {i for i, r in done.items() if r.get("postcheck") in ("ok", "nontext_preserve")}
    # pre-seed nontext strings (no API needed)
    seeded = 0
    with OUT.open("a", encoding="utf-8", newline="\n") as fh:
        for x in all_items:
            if x["idx"] in done or x["idx"] in done_ok:
                continue
            if qa.is_nontext(x["en"]):
                rec = {"idx": x["idx"], "en": x["en"], "ru_raw": x["en"], "ru": x["en"], "postcheck": "nontext_preserve"}
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                done_ok.add(x["idx"])
                seeded += 1
    todo = [x for x in all_items if x["idx"] not in done_ok]
    if LIMIT > 0:
        todo = todo[:LIMIT]
    chunks = build_chunks(todo, MAX_CHARS, MAX_ITEMS)
    print(f"NIKKE unique={len(all_items)} already_ok={len(done_ok)} seeded_nontext={seeded} todo={len(todo)} chunks={len(chunks)} workers={WORKERS} max_chars={MAX_CHARS} max_items={MAX_ITEMS}", flush=True)
    stats = collections.Counter()
    n = 0
    t0 = time.time()
    fh = OUT.open("a", encoding="utf-8", newline="\n")
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(process_chunk, c) for c in chunks]
        for fut in as_completed(futs):
            try:
                res = fut.result()
            except Exception as e:
                print("CHUNK FATAL", type(e).__name__, str(e)[:200], flush=True)
                continue
            for r in res:
                stats[r["postcheck"]] += 1
                n += 1
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.flush()
            if n % 500 < len(res) or n >= len(todo):
                el = time.time() - t0
                print(f"done {n}/{len(todo)} in {el:.0f}s ({n/max(el,1):.1f}/s) 429s={_http429} {dict(stats)}", flush=True)
    fh.close()
    el = time.time() - t0
    print(f"FINISHED NIKKE {dict(stats)} written={n} seconds={el:.1f} rate={n/max(el,1):.1f}/s 429s={_http429}", flush=True)


if __name__ == "__main__":
    main()
