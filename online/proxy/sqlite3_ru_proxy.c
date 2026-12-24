/*
 * NIKKE RU localization sqlite3 proxy (clean-room implementation)
 *
 * A drop-in proxy for the game's custom sqlite3.dll. It exports the same
 * function set as the original library, forwards all calls to the original
 * (loaded as sqlite3_orig.dll), and redirects sqlite3_open/open16/open_v2
 * calls to translated plain-SQLite databases located in TranslationDir.
 *
 * Configuration file (next to this DLL): sqlite_proxy.ini
 *   ; comment
 *   TranslationDir=C:\path\to\ru\db
 *   LogPath=C:\path\to\sqlite_proxy.log
 *
 * TranslationDir may contain plain-SQLite databases named <stem>.db, where
 * <stem> is the file name (without extension) passed by the game, including
 * hashed files in saus\raw opened as "ndb:...\<hash>.lsc".
 *
 * License: MIT
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define PROXY_MAX_PATH 4096
#define PROXY_MAX_MAP 256
#define PROXY_MAX_KEY 160
#define PROXY_MAX_VAL 512
#define PROXY_LOG_BUF 4096

typedef void sqlite3;
typedef long long sqlite3_int64;
typedef unsigned long long sqlite3_uint64;

typedef int (__cdecl *fn_open)(const char *, sqlite3 **);
typedef int (__cdecl *fn_open_v2)(const char *, sqlite3 **, int, const char *);
typedef int (__cdecl *fn_open16)(const void *, sqlite3 **);
typedef int (__cdecl *fn_deserialize)(sqlite3 *, const char *, unsigned char *,
                                      sqlite3_int64, sqlite3_int64, unsigned int);
typedef void *(__cdecl *fn_malloc64)(sqlite3_uint64);
typedef void (__cdecl *fn_free)(void *);

typedef struct {
    char key[PROXY_MAX_KEY];
    char val[PROXY_MAX_VAL];
} map_entry;

static HMODULE g_self;
static HMODULE g_orig;
static fn_open g_open;
static fn_open_v2 g_open_v2;
static fn_open16 g_open16;
static fn_deserialize g_deserialize;
static fn_malloc64 g_malloc64;
static fn_free g_free;
static int g_orig_ok;

static INIT_ONCE g_init_once = INIT_ONCE_STATIC_INIT;
static SRWLOCK g_log_lock = SRWLOCK_INIT;

static char g_dir_utf8[PROXY_MAX_PATH];
static char g_translation_dir[PROXY_MAX_PATH];
static char g_log_path[PROXY_MAX_PATH];
static int g_translation_ok;
static map_entry g_map[PROXY_MAX_MAP];
static int g_map_count;

static int path_sep(char c) { return c == '\\' || c == '/'; }

static int u8_to_w(const char *s, wchar_t *out, int cch) {
    int n;
    if (!s || !out || cch <= 0) return 0;
    n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s, -1, out, cch);
    if (n == 0) n = MultiByteToWideChar(CP_ACP, 0, s, -1, out, cch);
    return n;
}

static int w_to_u8(const wchar_t *s, char *out, int cb) {
    if (!s || !out || cb <= 0) return 0;
    return WideCharToMultiByte(CP_UTF8, 0, s, -1, out, cb, NULL, NULL);
}

static unsigned char *read_file_alloc(const wchar_t *wpath, size_t *out_len) {
    HANDLE h;
    LARGE_INTEGER li;
    size_t sz, got = 0;
    unsigned char *buf = NULL;

    h = CreateFileW(wpath, GENERIC_READ,
                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    if (!GetFileSizeEx(h, &li) || li.QuadPart < 0 || li.QuadPart > 0x40000000LL) {
        CloseHandle(h);
        return NULL;
    }
    sz = (size_t)li.QuadPart;
    buf = (unsigned char *)malloc(sz + 1);
    if (!buf) {
        CloseHandle(h);
        return NULL;
    }
    while (got < sz) {
        DWORD want = (DWORD)((sz - got) > 0x10000000u ? 0x10000000u : (sz - got));
        DWORD rd = 0;
        if (!ReadFile(h, buf + got, want, &rd, NULL)) {
            free(buf);
            CloseHandle(h);
            return NULL;
        }
        if (rd == 0) break;
        got += rd;
    }
    CloseHandle(h);
    if (got != sz) {
        free(buf);
        return NULL;
    }
    buf[sz] = 0;
    if (out_len) *out_len = sz;
    return buf;
}

static unsigned char *read_file_malloc64(const wchar_t *wpath, sqlite3_int64 *out_len) {
    HANDLE h;
    LARGE_INTEGER li;
    sqlite3_int64 sz, got = 0;
    unsigned char *buf;

    h = CreateFileW(wpath, GENERIC_READ,
                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    if (!GetFileSizeEx(h, &li) || li.QuadPart <= 0 || li.QuadPart > 0x7fffffffLL) {
        CloseHandle(h);
        return NULL;
    }
    sz = (sqlite3_int64)li.QuadPart;
    buf = (unsigned char *)g_malloc64((sqlite3_uint64)sz);
    if (!buf) {
        CloseHandle(h);
        return NULL;
    }
    while (got < sz) {
        DWORD want = (DWORD)((sz - got) > 0x10000000LL ? 0x10000000u : (DWORD)(sz - got));
        DWORD rd = 0;
        if (!ReadFile(h, buf + got, want, &rd, NULL) || rd == 0) {
            g_free(buf);
            CloseHandle(h);
            return NULL;
        }
        got += rd;
    }
    CloseHandle(h);
    if (out_len) *out_len = sz;
    return buf;
}

static void log_line(const char *fmt, ...) {
    char msg[PROXY_LOG_BUF];
    char line[PROXY_LOG_BUF + 160];
    wchar_t wlog[PROXY_MAX_PATH];
    SYSTEMTIME st;
    va_list ap;
    int n;
    HANDLE h;
    DWORD wrote = 0;

    if (g_log_path[0] == '\0') return;
    va_start(ap, fmt);
    _vsnprintf(msg, sizeof(msg) - 1, fmt, ap);
    va_end(ap);
    msg[sizeof(msg) - 1] = '\0';
    GetLocalTime(&st);
    n = snprintf(line, sizeof(line), "%04u-%02u-%02u %02u:%02u:%02u %s\r\n",
                 (unsigned)st.wYear, (unsigned)st.wMonth, (unsigned)st.wDay,
                 (unsigned)st.wHour, (unsigned)st.wMinute, (unsigned)st.wSecond, msg);
    if (n <= 0) return;
    if ((size_t)n >= sizeof(line)) n = (int)sizeof(line) - 1;
    if (!u8_to_w(g_log_path, wlog, PROXY_MAX_PATH)) return;
    AcquireSRWLockExclusive(&g_log_lock);
    h = CreateFileW(wlog, FILE_APPEND_DATA,
                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                    NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) {
        WriteFile(h, line, (DWORD)n, &wrote, NULL);
        CloseHandle(h);
    }
    ReleaseSRWLockExclusive(&g_log_lock);
}

static char *trim_inplace(char *s) {
    char *e;
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') s++;
    e = s + strlen(s);
    while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r' || e[-1] == '\n')) *--e = '\0';
    return s;
}

static int streq_ci(const char *a, const char *b) {
    while (*a && *b) {
        unsigned char ca = (unsigned char)*a++;
        unsigned char cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb - 'A' + 'a');
        if (ca != cb) return 0;
    }
    return *a == '\0' && *b == '\0';
}

static int starts_ci(const char *s, const char *prefix) {
    while (*prefix) {
        unsigned char ca = (unsigned char)*s++;
        unsigned char cb = (unsigned char)*prefix++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb - 'A' + 'a');
        if (ca != cb) return 0;
    }
    return 1;
}

static void copy_bounded(char *dst, size_t dstsz, const char *src) {
    if (dstsz == 0) return;
    if (!src) {
        dst[0] = '\0';
        return;
    }
    strncpy(dst, src, dstsz - 1);
    dst[dstsz - 1] = '\0';
}

static void parse_ini_text(char *text) {
    char *p = text;
    if ((unsigned char)p[0] == 0xEF && (unsigned char)p[1] == 0xBB && (unsigned char)p[2] == 0xBF)
        p += 3;
    while (*p) {
        char *nl = strchr(p, '\n');
        char *line;
        char *eq;
        char *key;
        char *val;
        if (nl) *nl = '\0';
        line = trim_inplace(p);
        p = nl ? nl + 1 : p + strlen(p);
        if (*line == '\0' || *line == ';' || *line == '#' || *line == '[') continue;
        eq = strchr(line, '=');
        if (!eq) continue;
        *eq = '\0';
        key = trim_inplace(line);
        val = trim_inplace(eq + 1);
        if ((val[0] == '"' && val[strlen(val) - 1] == '"' && strlen(val) >= 2) ||
            (val[0] == '\'' && val[strlen(val) - 1] == '\'' && strlen(val) >= 2)) {
            val[strlen(val) - 1] = '\0';
            val++;
        }
        if (streq_ci(key, "TranslationDir")) copy_bounded(g_translation_dir, sizeof(g_translation_dir), val);
        else if (streq_ci(key, "LogPath")) copy_bounded(g_log_path, sizeof(g_log_path), val);
    }
}

static void load_map_file(void) {
    char mpath[PROXY_MAX_PATH];
    wchar_t wpath[PROXY_MAX_PATH];
    unsigned char *buf;
    size_t len = 0;
    char *p, *end;

    if (snprintf(mpath, sizeof(mpath), "%s\\map.txt", g_translation_dir) >= (int)sizeof(mpath))
        return;
    if (!u8_to_w(mpath, wpath, PROXY_MAX_PATH)) return;
    buf = read_file_alloc(wpath, &len);
    if (!buf) return;
    p = (char *)buf;
    end = p + len;
    while (p < end && g_map_count < PROXY_MAX_MAP) {
        char *nl = (char *)memchr(p, '\n', (size_t)(end - p));
        char *line;
        char *eq;
        char *k;
        char *v;
        size_t kl, vl;
        if (nl) *nl = '\0';
        line = trim_inplace(p);
        p = nl ? nl + 1 : end;
        if (*line == '\0' || *line == ';' || *line == '#') continue;
        eq = strchr(line, '=');
        if (!eq) continue;
        *eq = '\0';
        k = trim_inplace(line);
        v = trim_inplace(eq + 1);
        kl = strlen(k);
        vl = strlen(v);
        if (kl == 0 || kl >= PROXY_MAX_KEY || vl == 0 || vl >= PROXY_MAX_VAL) continue;
        if (strchr(v, '/') || strchr(v, '\\') || strchr(v, ':') || strstr(v, "..")) continue;
        memcpy(g_map[g_map_count].key, k, kl + 1);
        memcpy(g_map[g_map_count].val, v, vl + 1);
        g_map_count++;
    }
    free(buf);
}

static void load_original(void) {
    wchar_t wdir[PROXY_MAX_PATH];
    wchar_t wpath[PROXY_MAX_PATH];
    wchar_t wloaded[PROXY_MAX_PATH];

    g_orig = GetModuleHandleW(L"sqlite3_orig.dll");
    if (!g_orig) {
        if (g_dir_utf8[0] && u8_to_w(g_dir_utf8, wdir, PROXY_MAX_PATH) &&
            swprintf(wpath, PROXY_MAX_PATH, L"%s\\sqlite3_orig.dll", wdir) > 0) {
            g_orig = LoadLibraryW(wpath);
        }
        if (!g_orig) g_orig = LoadLibraryW(L"sqlite3_orig.dll");
    }
    if (!g_orig) {
        log_line("proxy: ERROR: could not load sqlite3_orig.dll");
        return;
    }
    g_open = (fn_open)(void *)GetProcAddress(g_orig, "sqlite3_open");
    g_open_v2 = (fn_open_v2)(void *)GetProcAddress(g_orig, "sqlite3_open_v2");
    g_open16 = (fn_open16)(void *)GetProcAddress(g_orig, "sqlite3_open16");
    g_deserialize = (fn_deserialize)(void *)GetProcAddress(g_orig, "sqlite3_deserialize");
    g_malloc64 = (fn_malloc64)(void *)GetProcAddress(g_orig, "sqlite3_malloc64");
    g_free = (fn_free)(void *)GetProcAddress(g_orig, "sqlite3_free");
    if (!g_open || !g_open_v2 || !g_open16) {
        log_line("proxy: ERROR: sqlite3_orig.dll misses open exports (open=%p open_v2=%p open16=%p)",
                 (void *)g_open, (void *)g_open_v2, (void *)g_open16);
        return;
    }
    g_orig_ok = 1;
    if (GetModuleFileNameW(g_orig, wloaded, PROXY_MAX_PATH) > 0) {
        char u8loaded[PROXY_MAX_PATH];
        if (w_to_u8(wloaded, u8loaded, sizeof(u8loaded)))
            log_line("orig loaded: %s", u8loaded);
    }
}

static BOOL CALLBACK init_once_cb(PINIT_ONCE once, PVOID param, PVOID *ctx) {
    wchar_t wmod[PROXY_MAX_PATH];
    wchar_t wini[PROXY_MAX_PATH];
    DWORD n;
    (void)once;
    (void)param;
    (void)ctx;

    wmod[0] = L'\0';
    n = GetModuleFileNameW(g_self, wmod, PROXY_MAX_PATH);
    if (n > 0 && n < PROXY_MAX_PATH) {
        wchar_t *slash = wcsrchr(wmod, L'\\');
        if (slash) *slash = L'\0';
        if (wmod[0] == L'\0') { wmod[0] = L'.'; wmod[1] = L'\0'; }
        if (!w_to_u8(wmod, g_dir_utf8, sizeof(g_dir_utf8))) g_dir_utf8[0] = '\0';
        if (swprintf(wini, PROXY_MAX_PATH, L"%s\\sqlite_proxy.ini", wmod) > 0) {
            size_t len = 0;
            unsigned char *buf = read_file_alloc(wini, &len);
            if (buf) {
                parse_ini_text((char *)buf);
                free(buf);
            }
        }
    }

    if (g_translation_dir[0]) {
        size_t l = strlen(g_translation_dir);
        while (l > 1 && path_sep(g_translation_dir[l - 1]) &&
               !(l == 3 && g_translation_dir[1] == ':')) {
            g_translation_dir[--l] = '\0';
        }
        if (l > 1) {
            wchar_t wtd[PROXY_MAX_PATH];
            if (u8_to_w(g_translation_dir, wtd, PROXY_MAX_PATH)) {
                DWORD attr = GetFileAttributesW(wtd);
                if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) {
                    g_translation_ok = 1;
                    load_map_file();
                }
            }
        }
    }
    load_original();
    log_line("ru proxy em %s | orig=%p open_v2=%p deserialize=%p | map=%d | TranslationDir=%s | translation_ok=%d",
             g_dir_utf8[0] ? g_dir_utf8 : "(unknown)", (void *)g_orig,
             (void *)g_open_v2, (void *)g_deserialize, g_map_count,
             g_translation_dir[0] ? g_translation_dir : "(none)", g_translation_ok);
    return TRUE;
}

static void ensure_init(void) {
    InitOnceExecuteOnce(&g_init_once, init_once_cb, NULL, NULL);
}

static int remap_path(const char *path, char *out, size_t outsz) {
    const char *p;
    const char *base;
    const char *dot;
    size_t blen, slen, i;
    int n;
    wchar_t wcand[PROXY_MAX_PATH];
    DWORD attr;

    if (!g_translation_ok || !path || !*path) return 0;
    if (path[0] == ':') return 0;
    if (starts_ci(path, "file:")) return 0;
    p = path;
    if (starts_ci(p, "ndb:")) p += 4;
    if (!*p) return 0;
    base = p;
    for (; *p; ++p) {
        if (path_sep(*p)) base = p + 1;
    }
    blen = strlen(base);
    if (blen == 0 || blen > 255) return 0;
    dot = strrchr(base, '.');
    slen = dot ? (size_t)(dot - base) : blen;
    if (slen == 0 || slen > 200) return 0;
    for (i = 0; i < slen; ++i) {
        unsigned char c = (unsigned char)base[i];
        if (c < 0x20 || c == '<' || c == '>' || c == ':' || c == '"' ||
            c == '/' || c == '\\' || c == '|' || c == '?' || c == '*')
            return 0;
    }
    n = snprintf(out, outsz, "%s\\%.*s.db", g_translation_dir, (int)slen, base);
    if (n <= 0 || (size_t)n >= outsz) return 0;
    if (!u8_to_w(out, wcand, PROXY_MAX_PATH)) return 0;
    attr = GetFileAttributesW(wcand);
    if (attr == INVALID_FILE_ATTRIBUTES || (attr & FILE_ATTRIBUTE_DIRECTORY)) return 0;
    return 1;
}

int sqlite3_open(const char *filename, sqlite3 **ppDb) {
    char cand[PROXY_MAX_PATH];
    ensure_init();
    if (!g_orig_ok || !g_open) {
        log_line("open: sqlite3_orig not ready (%s)", filename ? filename : "(null)");
        return 14;
    }
    log_line("open: %s", filename ? filename : "(null)");
    if (remap_path(filename, cand, sizeof(cand))) {
        log_line("open remap: %s -> %s", filename, cand);
        return g_open(cand, ppDb);
    }
    return g_open(filename, ppDb);
}

int sqlite3_open_v2(const char *filename, sqlite3 **ppDb, int flags, const char *zVfs) {
    char cand[PROXY_MAX_PATH];
    ensure_init();
    if (!g_orig_ok || !g_open_v2) {
        log_line("open_v2: sqlite3_orig not ready (%s)", filename ? filename : "(null)");
        return 14;
    }
    log_line("open_v2: %s | vfs=%s | flags=%x", filename ? filename : "(null)",
             zVfs ? zVfs : "(null)", (unsigned int)flags);
    if (remap_path(filename, cand, sizeof(cand))) {
        log_line("open_v2 remap: %s -> %s", filename, cand);
        return g_open_v2(cand, ppDb, flags, zVfs);
    }
    return g_open_v2(filename, ppDb, flags, zVfs);
}

int sqlite3_open16(const void *filename, sqlite3 **ppDb) {
    const wchar_t *ws = (const wchar_t *)filename;
    char u8[PROXY_MAX_PATH * 3];
    char cand[PROXY_MAX_PATH];
    wchar_t wcand[PROXY_MAX_PATH];

    ensure_init();
    if (!g_orig_ok || !g_open16) {
        log_line("open16: sqlite3_orig not ready");
        return 14;
    }
    if (!ws || !*ws) return g_open16(filename, ppDb);
    if (!w_to_u8(ws, u8, sizeof(u8))) return g_open16(filename, ppDb);
    log_line("open16: %s", u8);
    if (remap_path(u8, cand, sizeof(cand)) && u8_to_w(cand, wcand, PROXY_MAX_PATH)) {
        log_line("open16 remap: %s -> %s", u8, cand);
        return g_open16(wcand, ppDb);
    }
    return g_open16(filename, ppDb);
}

static const unsigned char *find_bytes(const unsigned char *hay, size_t hlen,
                                       const unsigned char *needle, size_t nlen) {
    size_t i;
    if (nlen == 0 || nlen > hlen) return NULL;
    for (i = 0; i + nlen <= hlen; ++i) {
        if (hay[i] == needle[0] && memcmp(hay + i, needle, nlen) == 0) return hay + i;
    }
    return NULL;
}

int sqlite3_deserialize(sqlite3 *db, const char *zSchema, unsigned char *pData,
                        sqlite3_int64 szDb, sqlite3_int64 szBuf, unsigned int mFlags) {
    ensure_init();
    if (!g_orig_ok || !g_deserialize) {
        log_line("deserialize: sqlite3_orig not ready");
        return 14;
    }
    if (g_translation_ok && g_map_count > 0 && pData && szDb >= 16 && szDb <= 0x7fffffffLL &&
        memcmp(pData, "SQLite format 3\0", 16) == 0 && g_malloc64 && g_free) {
        int i;
        for (i = 0; i < g_map_count; ++i) {
            char needle[PROXY_MAX_KEY + 32];
            int nlen;
            const unsigned char *hit;
            wchar_t wpath[PROXY_MAX_PATH];
            char fpath[PROXY_MAX_PATH];
            sqlite3_int64 flen = 0;
            unsigned char *fdata;

            nlen = snprintf(needle, sizeof(needle), "CREATE TABLE %s", g_map[i].key);
            if (nlen <= 0 || (size_t)nlen >= sizeof(needle)) continue;
            hit = find_bytes(pData, (size_t)szDb, (const unsigned char *)needle, (size_t)nlen);
            if (!hit) continue;
            if (snprintf(fpath, sizeof(fpath), "%s\\%s", g_translation_dir, g_map[i].val) >=
                (int)sizeof(fpath))
                continue;
            if (!u8_to_w(fpath, wpath, PROXY_MAX_PATH)) continue;
            fdata = read_file_malloc64(wpath, &flen);
            if (!fdata) continue;
            if (mFlags & 1u) g_free(pData);
            log_line("deserialize swap -> %s (%lld B)", fpath, (long long)flen);
            return g_deserialize(db, zSchema, fdata, flen, flen, (mFlags & 4u) | 3u);
        }
    }
    return g_deserialize(db, zSchema, pData, szDb, szBuf, mFlags);
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = hinst;
        DisableThreadLibraryCalls(hinst);
    }
    return TRUE;
}
