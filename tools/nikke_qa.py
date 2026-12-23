"""Post-checks for NIKKE EN->RU translations (tags, placeholders, newlines, length, leaks)."""
import difflib
import re

MARKUP_RE = re.compile(
    r"</?(?:color|word_group|b|i|u|s|size|sprite|font|material|link|style)(?:=[^>\r\n]*)?>"
    r"|\[\[/?REDACT\]\]"
    r"|\{[^{}\r\n]{1,100}\}"
    r"|\n|\t"
)
HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
CYR = re.compile(r"[А-Яа-яЁё]")
LAT_WORD = re.compile(r"[A-Za-z]{3,}")
ALLOWED_LATIN = {"URL", "OK", "SNS", "VIP", "HP", "TV", "DJ", "ID", "UI", "AI", "NPC", "PVP", "PVE", "MVP", "DPS", "BOSS", "NIKKE", "NIMPH", "SSR", "SR"}


def tokens(s):
    return MARKUP_RE.findall(s or "")


def is_nontext(s):
    s = (s or "").strip()
    if not s:
        return True
    if re.fullmatch(r"https?://\S+", s):
        return True
    if s.startswith("@") and not re.search(r"\s", s):
        return True
    if re.fullmatch(r"#[\w]+", s):
        return True
    # remove markup / placeholders and check whether any Latin letters remain
    vis = MARKUP_RE.sub("", s)
    if not re.search(r"[A-Za-z]", vis):
        return True
    return False


def _clean(s):
    s = MARKUP_RE.sub("", s or "")
    s = re.sub(r"https?://\S+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def post_check(en, raw):
    """Return (final_or_en_on_failure, reason)."""
    if is_nontext(en):
        return en, "nontext_preserve"
    if not (raw or "").strip():
        return en, "empty"
    after = raw.strip()
    if HANGUL.search(after) and not HANGUL.search(en):
        return en, "hangul"
    if tokens(en) != tokens(after):
        return en, "tag_mismatch"
    en_lines = en.split("\n")
    ru_lines = after.split("\n")
    if len(en_lines) != len(ru_lines):
        return en, "tag_mismatch"
    for el, rl in zip(en_lines, ru_lines):
        e = _clean(el)
        r = _clean(rl)
        if not e or not r:
            continue
        if CYR.search(r):
            continue
        if not re.search(r"[A-Za-z]{2,}", e):
            continue
        if difflib.SequenceMatcher(None, e.lower(), r.lower()).ratio() >= 0.85:
            return en, "untranslated_line"
    en_clean = _clean(en)
    ru_clean = _clean(after)
    src_len = max(len(en_clean), 1)
    ru_len = len(ru_clean)
    if src_len > 20 and ru_len < src_len * 0.45:
        return en, "too_short"
    if src_len > 10 and ru_len > src_len * 3.5:
        return en, "too_long"
    if ru_clean:
        src_latin = {w.lower() for w in LAT_WORD.findall(en_clean)}
        leaked = [w for w in LAT_WORD.findall(ru_clean) if w.lower() not in src_latin and w.upper() not in ALLOWED_LATIN]
        if leaked:
            return en, "latin_leak"
    if en_clean and not CYR.search(after):
        return en, "no_cyr"
    return after, "ok"
