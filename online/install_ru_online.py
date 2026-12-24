#!/usr/bin/env python3
"""NIKKE RU — online localization installer for Windows.

Installs the Russian translation into the official online PC client without
modifying any signed game data files (.lsc/.lss/.ndb):

  * builds plain-SQLite Russian databases from the user's own game copy using
    data/nikke_ru.jsonl.gz + data/nikke_extra.jsonl.gz (en_sha256 verified);
  * backs up the original sqlite3.dll;
  * installs the clean-room RU sqlite3 proxy (online/proxy/sqlite3.dll) as
    Plugins\\x86_64\\sqlite3.dll, keeps the original as sqlite3_orig.dll in
    both the plugin directory and the game root, and writes sqlite_proxy.ini;
  * stores its working files in %LOCALAPPDATA%\\NIKKE_RU.

Russian text is served for the English locale tables, so the game language
must be English. Use --restore (or run the installer again and choose
"Удалить") to put the original sqlite3.dll back.

License: MIT (see the repository LICENSE).
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

APP_NAME = "NIKKE_RU"
PTBR_PROXY_SHA256 = "9935c0aa90a934f7f8eea2242a876c3ded968d98f888bfc2f93acbe90edd474a"
DATA_FILES = ("nikke_ru.jsonl.gz", "nikke_extra.jsonl.gz")


class InstallerError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def out(msg: str = "") -> None:
    print(msg, flush=True)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    return sha256_bytes(path.read_bytes())


def base_dir() -> pathlib.Path:
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return pathlib.Path(__file__).resolve().parent.parent


def app_dir() -> pathlib.Path:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        local = str(pathlib.Path.home() / "AppData" / "Local")
    return pathlib.Path(local) / APP_NAME


def load_state(app: pathlib.Path) -> dict:
    try:
        return json.loads((app / "install_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(app: pathlib.Path, state: dict) -> None:
    app.mkdir(parents=True, exist_ok=True)
    (app / "install_state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def atomic_copy(src: pathlib.Path, dst: pathlib.Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".ru_tmp")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def looks_like_root(path: pathlib.Path) -> bool:
    try:
        return (
            (path / "NIKKE" / "game" / "nikke.exe").is_file()
            and (
                path / "NIKKE" / "game" / "nikke_Data" / "Plugins" / "x86_64" / "sqlite3.dll"
            ).is_file()
            and (
                path / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch" / "saus" / "catalog.ndb"
            ).is_file()
        )
    except OSError:
        return False


def normalize_root(value: object) -> pathlib.Path | None:
    if not value:
        return None
    s = str(value).strip().strip('"').strip("'")
    if not s:
        return None
    try:
        p = pathlib.Path(os.path.expandvars(os.path.expanduser(s))).resolve()
    except OSError:
        return None
    if p.is_file():
        p = p.parent
    for cand in [p, *p.parents]:
        if looks_like_root(cand):
            return cand
    return None


def _registry_candidates() -> list[str]:
    try:
        import winreg
    except ImportError:
        return []
    result: list[str] = []
    locations = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in locations:
        try:
            key = winreg.OpenKey(hive, subkey)
        except OSError:
            continue
        with key:
            idx = 0
            while True:
                try:
                    child_name = winreg.EnumKey(key, idx)
                except OSError:
                    break
                idx += 1
                try:
                    with winreg.OpenKey(key, child_name) as child:
                        def q(name: str):
                            try:
                                return winreg.QueryValueEx(child, name)[0]
                            except OSError:
                                return None

                        display = str(q("DisplayName") or "")
                        loc = str(q("InstallLocation") or "")
                        icon = str(q("DisplayIcon") or "")
                        uninst = str(q("UninstallString") or "")
                        blob = " ".join((display, loc, icon, uninst)).lower()
                        if "nikke" not in blob and "goddess of victory" not in blob:
                            continue
                        for raw in (loc, icon, uninst):
                            if not raw:
                                continue
                            raw = raw.split(",")[0].strip().strip('"')
                            if raw.lower().endswith(".exe"):
                                raw = str(pathlib.Path(raw).parent)
                            result.append(raw)
                except OSError:
                    continue
    return result


def auto_roots() -> list[pathlib.Path]:
    candidates: list[object] = [pathlib.Path.cwd()]
    try:
        candidates.append(pathlib.Path(sys.executable).resolve())
    except OSError:
        pass
    for env_name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(env_name)
        if val:
            candidates.append(pathlib.Path(val) / "NIKKE")
            candidates.append(pathlib.Path(val) / "Games" / "NIKKE")
    for drive in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        candidates.append(pathlib.Path(f"{drive}:\\NIKKE"))
        candidates.append(pathlib.Path(f"{drive}:\\Games\\NIKKE"))
        candidates.append(pathlib.Path(f"{drive}:\\Program Files\\NIKKE"))
    candidates.extend(_registry_candidates())
    local = os.environ.get("LOCALAPPDATA")
    if local:
        try:
            plog = pathlib.Path(local) / "com_proximabeta" / "NIKKE" / "Player.log"
            data = plog.read_bytes()[:300000].decode("utf-8", "ignore")
            for m in re.finditer(r"[A-Za-z]:[\\/][^\r\n\"'<>|]{0,200}?NIKKE", data):
                candidates.append(m.group(0))
        except OSError:
            pass
    seen: set[pathlib.Path] = set()
    found: list[pathlib.Path] = []
    for item in candidates:
        root = normalize_root(item)
        if root is not None and root not in seen:
            seen.add(root)
            found.append(root)
    return found


def select_root(args) -> pathlib.Path:
    if args.game_dir:
        root = normalize_root(args.game_dir)
        if root is None:
            raise InstallerError(
                f"Папка не похожа на установленную NIKKE: {args.game_dir}\n"
                "Укажите корневую папку, где лежат подпапки NIKKE\\game и Unity (например, C:\\NIKKE)."
            )
        return root

    found: list[pathlib.Path] = []
    state_root = normalize_root(load_state(app_dir()).get("game_root"))
    if state_root is not None:
        found.append(state_root)
    for root in auto_roots():
        if root not in found:
            found.append(root)

    if args.yes:
        if found:
            return found[0]
        raise InstallerError(
            'NIKKE не найдена автоматически. Запустите установщик с параметром --game-dir "C:\\NIKKE".'
        )

    if found:
        root = found[0]
        out(f"Найдена установка NIKKE: {root}")
        out("Нажмите Enter, чтобы использовать этот путь, или введите другой путь к папке NIKKE:")
        answer = input("> ").strip()
        if not answer:
            return root
        chosen = normalize_root(answer)
        if chosen is None:
            raise InstallerError("Указанный путь не похож на установленную NIKKE.")
        return chosen

    while True:
        answer = input(
            "Введите путь к папке установки NIKKE (например, C:\\NIKKE; пусто — выход): "
        ).strip()
        if not answer:
            raise Cancelled()
        chosen = normalize_root(answer)
        if chosen is not None:
            return chosen
        out("Не нашли там NIKKE\\game\\nikke.exe и Unity\\com_proximabeta_NIKKE. Попробуйте ещё раз.")


def is_game_running() -> bool:
    try:
        cp = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq nikke.exe", "/NH", "/FO", "CSV"],
            capture_output=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return b'"nikke.exe"' in cp.stdout.lower()


def ensure_game_closed(yes: bool) -> None:
    if not is_game_running():
        return
    if yes:
        raise InstallerError("Игра NIKKE запущена. Закройте её и повторите запуск установщика.")
    while is_game_running():
        input("Игра NIKKE сейчас запущена. Закройте её и нажмите Enter для продолжения (Ctrl+C — отмена)...")
    out("Игра закрыта, продолжаем.")


def import_nkdb():
    base = base_dir()
    tools = base / "tools"
    if tools.is_dir():
        sys.path.insert(0, str(tools))
    import nkdb  # type: ignore

    return nkdb


def prepare_payload(base: pathlib.Path, app: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    data_src = base / "data"
    proxy_src = base / "online" / "proxy" / "sqlite3.dll"
    for name in DATA_FILES:
        if not (data_src / name).is_file():
            raise InstallerError(f"В установщике отсутствует файл данных: {name}")
    if not proxy_src.is_file():
        raise InstallerError("В установщике отсутствует прокси-библиотека online/proxy/sqlite3.dll")
    app.mkdir(parents=True, exist_ok=True)
    data_dst = app / "data"
    data_dst.mkdir(exist_ok=True)
    for name in DATA_FILES:
        src = data_src / name
        dst = data_dst / name
        if (
            not dst.is_file()
            or dst.stat().st_size != src.stat().st_size
            or sha256_file(dst) != sha256_file(src)
        ):
            shutil.copy2(src, dst)
    proxy_dst = app / "proxy" / "sqlite3.dll"
    proxy_dst.parent.mkdir(exist_ok=True)
    shutil.copy2(proxy_src, proxy_dst)
    return data_dst, proxy_dst


def discover_targets(root: pathlib.Path, work_tmp: pathlib.Path, nkdb) -> dict:
    patch = root / "Unity" / "com_proximabeta_NIKKE" / "com.shiftup.patch"
    saus = patch / "saus"
    lss = root / "NIKKE" / "game" / "nikke_Data" / "StreamingAssets" / "lss"
    if not (saus / "catalog.ndb").is_file():
        raise InstallerError(f"Не найден файл игры: {saus / 'catalog.ndb'}")
    raw_dir = saus / "raw"
    if not raw_dir.is_dir():
        raise InstallerError(f"Не найдена папка {raw_dir}")
    targets: dict[str, dict] = {}
    if lss.is_dir():
        for lsc in sorted(lss.glob("Locale_*.lsc")):
            targets[lsc.stem] = {"source": "client_lss", "path": lsc, "logical": lsc.name}
        appinfo = lss / "AppInfo.lsc"
        if appinfo.is_file():
            targets["AppInfo"] = {"source": "client_lss", "path": appinfo, "logical": "AppInfo.lsc"}
    try:
        _, cat_sql = nkdb.decrypt_bytes((saus / "catalog.ndb").read_bytes())
    except Exception as exc:
        raise InstallerError(f"Не удалось расшифровать catalog.ndb: {exc}") from exc
    tmp = work_tmp / "saus_catalog.sqlite"
    tmp.write_bytes(cat_sql)
    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    try:
        raw_set = {p.name for p in raw_dir.iterdir() if p.is_file()}
        extra_tables = {
            "lss/CharacterSearchTable_en.lsc",
            "lss/CharacterSkillSearchTable_en.lsc",
        }
        for key, h, ext in con.execute("SELECT key, hash, extension FROM files_rawtype"):
            if not (
                key.startswith("Locale_")
                or key.startswith("lss/Locale_")
                or key in extra_tables
            ):
                continue
            if not (key.endswith(".lsc") or key.endswith(".lss")):
                continue
            cand1 = hashlib.md5(key.encode("utf-8")).hexdigest() + ext
            cand2 = (h.hex() if isinstance(h, (bytes, bytearray)) else str(h)) + ext
            path = raw_dir / cand1 if cand1 in raw_set else (raw_dir / cand2 if cand2 in raw_set else None)
            if path is not None:
                targets[pathlib.Path(key).stem] = {
                    "source": "saus_raw",
                    "path": path,
                    "logical": key,
                }
    finally:
        con.close()
        tmp.unlink(missing_ok=True)
    return targets


def build_translation_db(
    root: pathlib.Path, data_dir: pathlib.Path, out_db: pathlib.Path, nkdb
) -> tuple[dict, dict]:
    t0 = time.time()
    by_table: dict[str, list[dict]] = collections.defaultdict(list)
    with gzip.open(data_dir / "nikke_ru.jsonl.gz", "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rec = json.loads(line)
                by_table[rec["table"]].append(rec)
    extra: dict[str, list[dict]] = collections.defaultdict(list)
    with gzip.open(data_dir / "nikke_extra.jsonl.gz", "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rec = json.loads(line)
                extra[rec["table"]].append(rec)

    if out_db.exists():
        try:
            shutil.rmtree(out_db)
        except OSError as exc:
            raise InstallerError(
                f"Не удалось очистить папку русских баз {out_db}: {exc}\n"
                "Убедитесь, что игра закрыта."
            ) from exc
    out_db.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    map_lines: list[str] = []
    all_tables = sorted(set(by_table) | set(extra))

    with tempfile.TemporaryDirectory(prefix="nikke_ru_") as td:
        tmp = pathlib.Path(td)
        targets = discover_targets(root, tmp, nkdb)
        for table in all_tables:
            tgt = targets.get(table)
            if tgt is None:
                out(f"  {table}: нет в клиенте — пропуск")
                continue
            raw = tgt["path"].read_bytes()
            fmt = "nkdb" if raw[:4] == b"NKDB" else "raw"
            sql = nkdb.decrypt_bytes(raw)[1] if fmt == "nkdb" else raw
            sqlp = tmp / f"{table}.sqlite"
            sqlp.write_bytes(sql)
            con = sqlite3.connect(sqlp)
            dbtables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            if not dbtables:
                con.close()
                raise InstallerError(f"{table}: пустая база (нет таблиц)")
            tbl = dbtables[0]
            schema_sql = con.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()[0]
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')]
            updated = skipped = inserted = 0
            skip_detail: collections.Counter = collections.Counter()

            if table in by_table:
                if "Key" not in cols or "en" not in cols:
                    con.close()
                    raise InstallerError(f"{table}: нет колонок Key/en")
                cur_map = {k: (v or "") for k, v in con.execute(f'SELECT Key, en FROM "{tbl}"')}
                updates = []
                for rec in by_table[table]:
                    k = rec["key"]
                    if k not in cur_map:
                        skipped += 1
                        skip_detail["missing_key"] += 1
                        continue
                    cur_hash = sha256_bytes(cur_map[k].encode("utf-8"))
                    if "en_sha256" in rec and cur_hash != rec["en_sha256"]:
                        skipped += 1
                        skip_detail["en_mismatch"] += 1
                        continue
                    if "en" in rec and cur_map[k] != rec["en"]:
                        skipped += 1
                        skip_detail["en_mismatch"] += 1
                        continue
                    updates.append((rec["ru"], k))
                if updates:
                    con.execute("BEGIN")
                    con.executemany(f'UPDATE "{tbl}" SET en=? WHERE Key=?', updates)
                    con.commit()
                updated = len(updates)
            elif table == "AppInfo":
                app_rows = {r["key"]: r["ru"] for r in extra[table] if r.get("ru")}
                for k, ru in app_rows.items():
                    cur = con.execute("UPDATE AppInfo SET en=? WHERE Key=?", (ru, k))
                    if cur.rowcount == 1:
                        updated += 1
                    else:
                        skip_detail["missing_key"] += 1
                con.commit()
            elif table == "CharacterSearchTable_en":
                existing = {
                    (a or "").strip().casefold()
                    for (a,) in con.execute("SELECT Alias FROM Aliases")
                }
                added = []
                for rec in extra[table]:
                    ru = (rec.get("ru") or "").strip()
                    if not ru:
                        continue
                    if ru.casefold() in existing:
                        skipped += 1
                        skip_detail["alias_exists"] += 1
                        continue
                    existing.add(ru.casefold())
                    added.append((ru, rec["resource_id"]))
                if added:
                    con.execute("BEGIN")
                    con.executemany(
                        "INSERT INTO Aliases (Alias, ResourceId) VALUES (?, ?)", added
                    )
                    con.commit()
                inserted = len(added)
            elif table == "CharacterSkillSearchTable_en":
                existing = {
                    ((a or "").casefold(), k)
                    for a, k in con.execute("SELECT Locale, LocaleKey FROM Descriptions")
                }
                added = []
                for rec in extra[table]:
                    ru = (rec.get("ru") or "").strip()
                    if not ru:
                        continue
                    key = rec["locale_key"]
                    if (ru.casefold(), key) in existing:
                        skipped += 1
                        skip_detail["keyword_exists"] += 1
                        continue
                    existing.add((ru.casefold(), key))
                    added.append((ru, key))
                if added:
                    con.execute("BEGIN")
                    con.executemany(
                        "INSERT INTO Descriptions (Locale, LocaleKey) VALUES (?, ?)", added
                    )
                    con.commit()
                inserted = len(added)
            else:
                con.close()
                raise InstallerError(f"Неизвестная таблица в датасете: {table}")

            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            con.close()
            if integrity != "ok":
                raise InstallerError(f"{table}: integrity_check={integrity}")
            data = sqlp.read_bytes()

            m = re.match(r"CREATE TABLE\s+(.+?)\s*\(", schema_sql)
            if not m:
                raise InstallerError(f"{table}: не распознана схема таблицы")
            table_token = m.group(1)
            key = table_token + " ("
            if ("CREATE TABLE " + key).encode("utf-8") not in data:
                raise InstallerError(f"{table}: в базе не найден шаблон CREATE TABLE {key}")
            filename = f"{table}.db"
            (out_db / filename).write_bytes(data)
            if tgt["source"] == "saus_raw":
                alias_name = f"{tgt['path'].stem}.db"
                alias_path = out_db / alias_name
                try:
                    os.link(out_db / filename, alias_path)
                except OSError:
                    shutil.copy2(out_db / filename, alias_path)
            map_lines.append(f"{key}={filename}")
            results[table] = {
                "table": tbl,
                "file": filename,
                "rows_updated": updated,
                "rows_inserted": inserted,
                "rows_skipped": skipped,
                "skip_detail": dict(skip_detail),
                "source": tgt["source"],
                "source_file": tgt["path"].name,
            }
            out(
                f"  {table:28} обновлено={updated:7} добавлено={inserted:4} пропущено={skipped:3}"
            )

    map_lines.sort(key=lambda s: -len(s.split("=", 1)[0]))
    (out_db / "map.txt").write_bytes(("\r\n".join(map_lines) + "\r\n").encode("utf-8"))

    # Verify that the proxy's CREATE TABLE <map_key> lookup resolves each DB uniquely.
    ordering = [line.split("=", 1) for line in map_lines]
    for name, fname in ordering:
        buf = (out_db / fname).read_bytes()
        first = None
        for n2, f2 in ordering:
            if ("CREATE TABLE " + n2).encode("utf-8") in buf:
                first = (n2, f2)
                break
        if first != (name, fname):
            raise InstallerError(
                f"Проверка map.txt не пройдена для {name}: первое совпадение {first}"
            )

    summary = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_dir": str(root),
        "out_db": str(out_db),
        "tables": results,
        "total_updated": sum(v["rows_updated"] for v in results.values()),
        "total_inserted": sum(v["rows_inserted"] for v in results.values()),
        "total_skipped": sum(v["rows_skipped"] for v in results.values()),
        "map_entries": len(map_lines),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    return results, summary


def is_original_like(path: pathlib.Path, proxy_sha: str) -> bool:
    try:
        if not path.is_file():
            return False
        if path.stat().st_size < 500_000:
            return False
        return sha256_file(path) not in (proxy_sha, PTBR_PROXY_SHA256)
    except OSError:
        return False


def install(root: pathlib.Path, base: pathlib.Path, app: pathlib.Path, nkdb) -> tuple[dict, dict]:
    game_dir = root / "NIKKE" / "game"
    plug = game_dir / "nikke_Data" / "Plugins" / "x86_64"
    target = plug / "sqlite3.dll"
    if not target.is_file():
        raise InstallerError(f"Не найден {target}")

    data_dir, proxy_dst = prepare_payload(base, app)
    proxy_sha = sha256_file(proxy_dst)

    out("Сборка русских баз из файлов игры (обычно 15–30 секунд)...")
    out_db = app / "db"
    results, summary = build_translation_db(root, data_dir, out_db, nkdb)
    out(
        f"Базы собраны: таблиц {len(results)}, обновлено строк {summary['total_updated']}, "
        f"добавлено {summary['total_inserted']}, пропущено {summary['total_skipped']} "
        f"за {summary['elapsed_sec']} с."
    )
    with open(app / "build_report.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    backup_dir = app / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / "sqlite3.dll.orig"
    orig_source: pathlib.Path | None = None
    if is_original_like(target, proxy_sha):
        orig_source = target
    else:
        for cand in (plug / "sqlite3_orig.dll", game_dir / "sqlite3_orig.dll", backup):
            if is_original_like(cand, proxy_sha):
                orig_source = cand
                break
    if orig_source is None:
        raise InstallerError(
            "Не найден оригинальный sqlite3.dll для бэкапа (в Plugins лежит неизвестный прокси?).\n"
            "Восстановите оригинал игры и повторите установку."
        )
    if orig_source != backup:
        atomic_copy(orig_source, backup)
    orig_sha = sha256_file(backup)
    atomic_copy(backup, plug / "sqlite3_orig.dll")
    atomic_copy(backup, game_dir / "sqlite3_orig.dll")
    atomic_copy(proxy_dst, target)

    ini = plug / "sqlite_proxy.ini"
    ini_text = (
        "; NIKKE RU online localization proxy (clean-room sqlite3 proxy)\r\n"
        f"TranslationDir={out_db}\r\n"
        f"LogPath={app / 'sqlite_proxy.log'}\r\n"
    )
    ini_tmp = ini.with_name(ini.name + ".ru_tmp")
    ini_tmp.write_bytes(ini_text.encode("utf-8"))
    os.replace(ini_tmp, ini)
    try:
        (app / "sqlite_proxy.log").unlink(missing_ok=True)
    except OSError:
        pass

    if getattr(sys, "frozen", False):
        try:
            exe_src = pathlib.Path(sys.executable).resolve()
            exe_dst = (app / "NIKKE_RU_Online_Setup.exe").resolve()
            if exe_src != exe_dst:
                shutil.copy2(exe_src, exe_dst)
        except OSError as exc:
            out(f"  (не удалось сохранить копию установщика: {exc})")
        try:
            uninst = app / "uninstall.cmd"
            uninst.write_bytes(
                (
                    "@echo off\r\n"
                    "chcp 65001 >nul\r\n"
                    '"%~dp0NIKKE_RU_Online_Setup.exe" --restore --yes\r\n'
                    "pause\r\n"
                ).encode("utf-8")
            )
        except OSError:
            pass

    state = {
        "installed": True,
        "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_root": str(root),
        "game_dir": str(game_dir),
        "plugins_dir": str(plug),
        "db_dir": str(out_db),
        "proxy_sha256": proxy_sha,
        "original_sha256": orig_sha,
        "total_updated": summary["total_updated"],
        "total_inserted": summary["total_inserted"],
        "total_skipped": summary["total_skipped"],
        "tables": len(results),
    }
    save_state(app, state)
    return summary, state


def uninstall(root: pathlib.Path, app: pathlib.Path) -> None:
    game_dir = root / "NIKKE" / "game"
    plug = game_dir / "nikke_Data" / "Plugins" / "x86_64"
    target = plug / "sqlite3.dll"
    backup = app / "backup" / "sqlite3.dll.orig"
    state = load_state(app)
    if not target.parent.is_dir():
        raise InstallerError(f"Не найдена папка игры: {plug}")

    proxy_sha = str(state.get("proxy_sha256") or "")
    bundled_proxy = app / "proxy" / "sqlite3.dll"
    if not proxy_sha and bundled_proxy.is_file():
        try:
            proxy_sha = sha256_file(bundled_proxy)
        except OSError:
            proxy_sha = ""

    if target.is_file() and is_original_like(target, proxy_sha):
        # The game is already using an original sqlite3.dll (for example after
        # a game update). Keep it instead of overwriting with an older backup.
        out("sqlite3.dll уже оригинальный — файл оставлен без изменений.")
    else:
        if not backup.is_file():
            for cand in (plug / "sqlite3_orig.dll", game_dir / "sqlite3_orig.dll"):
                if is_original_like(cand, proxy_sha):
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    atomic_copy(cand, backup)
                    break
        if not backup.is_file():
            raise InstallerError(
                f"Не найден бэкап оригинального sqlite3.dll: {backup}\n"
                "Восстановите игру через лаунчер или проверьте целостность файлов."
            )
        atomic_copy(backup, target)
    removed: list[str] = []
    for p in (plug / "sqlite3_orig.dll", game_dir / "sqlite3_orig.dll", plug / "sqlite_proxy.ini"):
        try:
            if p.exists():
                p.unlink()
                removed.append(str(p))
        except OSError as exc:
            out(f"  предупреждение: не удалось удалить {p}: {exc}")
    for p in (app / "db", app / "data", app / "proxy"):
        try:
            if p.exists():
                shutil.rmtree(p)
        except OSError as exc:
            out(f"  предупреждение: не удалось удалить {p}: {exc}")
    try:
        (app / "build_report.json").unlink(missing_ok=True)
    except OSError:
        pass
    try:
        (app / "sqlite_proxy.log").unlink(missing_ok=True)
    except OSError:
        pass
    state["installed"] = False
    state["uninstalled_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_state(app, state)
    out(f"Оригинальный sqlite3.dll восстановлен: {target}")
    if target.is_file():
        out(f"SHA-256: {sha256_file(target)}")
    if removed:
        out("Удалены: " + ", ".join(removed))
    out(f"Служебные файлы: {app} (бэкап и журнал можно удалить вручную).")
    out("Готово. Игра снова в оригинальном состоянии.")


def parse_args(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(
        description="NIKKE RU — онлайн-установщик русского перевода для официального PC-клиента."
    )
    ap.add_argument("--game-dir", default="", help="Корневая папка игры (например, C:\\NIKKE)")
    ap.add_argument("--restore", action="store_true", help="Удалить русификатор и восстановить оригинал")
    ap.add_argument("--yes", action="store_true", help="Без вопросов (для автоматизации)")
    return ap.parse_args(argv)


def run(args) -> int:
    base = base_dir()
    app = app_dir()
    nkdb = import_nkdb()

    if args.restore:
        root = normalize_root(args.game_dir) if args.game_dir else None
        if root is None:
            root = normalize_root(load_state(app).get("game_root"))
        if root is None:
            root = select_root(args)
        ensure_game_closed(args.yes)
        uninstall(root, app)
        if not args.yes:
            input("Нажмите Enter, чтобы выйти...")
        return 0

    root = select_root(args)
    state = load_state(app)
    if not args.yes and state.get("installed") and normalize_root(state.get("game_root")) == root:
        out("")
        out("Русификатор уже установлен.")
        out("  1 — переустановить / обновить")
        out("  2 — удалить русификатор (восстановить оригинал)")
        out("  0 — выход")
        choice = input("Выберите действие [1]: ").strip() or "1"
        if choice == "0":
            return 0
        if choice == "2":
            ensure_game_closed(False)
            uninstall(root, app)
            input("Нажмите Enter, чтобы выйти...")
            return 0

    if not args.yes:
        out("")
        out("NIKKE RU — онлайн-установщик русского перевода")
        out(f"Игра: {root}")
        out(f"Рабочие файлы: {app}")
        out("Продолжить установку? [Enter — да / Ctrl+C — отмена]")
        input()

    ensure_game_closed(args.yes)
    t0 = time.time()
    summary, st = install(root, base, app, nkdb)
    out("")
    out("ГОТОВО! Русский перевод установлен.")
    out(
        f"Таблиц: {st['tables']}, строк переведено: {summary['total_updated']}, "
        f"добавлено: {summary['total_inserted']}, пропущено: {summary['total_skipped']}."
    )
    out(f"Установлено за {round(time.time() - t0, 1)} с.")
    out("")
    out("Запустите игру через официальный лаунчер NIKKE.")
    out("В настройках игры должен быть выбран английский язык (English) — перевод подменяет английские строки.")
    out("")
    out("Важно: установка меняет окружение онлайн-клиента (подменяет sqlite3.dll).")
    out("Это может нарушать пользовательское соглашение игры; используйте на свой страх и риск.")
    out("")
    out("Чтобы удалить русификатор, запустите установщик ещё раз и выберите «Удалить»")
    if getattr(sys, "frozen", False):
        out(f"или запустите: {app / 'uninstall.cmd'}")
    else:
        out("или выполните: python online/install_ru_online.py --restore")
    if not args.yes:
        input("\nНажмите Enter, чтобы выйти...")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = parse_args(argv)
    try:
        return run(args)
    except Cancelled:
        out("Отменено.")
        return 1
    except KeyboardInterrupt:
        out("\nОтменено.")
        return 130
    except InstallerError as exc:
        out(f"\nОШИБКА: {exc}")
        if not args.yes:
            try:
                input("Нажмите Enter, чтобы выйти...")
            except Exception:
                pass
        return 1
    except PermissionError as exc:
        out(f"\nОШИБКА ДОСТУПА: {exc}")
        out(
            "Не удалось записать файлы в папку игры. Закройте игру NIKKE и лаунчер,\n"
            "затем запустите установщик от имени администратора (правой кнопкой →\n"
            "\"Запуск от имени администратора\")."
        )
        if not args.yes:
            try:
                input("Нажмите Enter, чтобы выйти...")
            except Exception:
                pass
        return 1
    except OSError as exc:
        out(f"\nОШИБКА ФАЙЛОВОЙ СИСТЕМЫ: {exc}")
        if getattr(exc, "winerror", None) in (32, 33):
            out("Файл занят другим процессом. Закройте игру NIKKE и лаунчер и повторите попытку.")
        else:
            out("Проверьте права на папку игры (при необходимости запустите от имени администратора).")
        if not args.yes:
            try:
                input("Нажмите Enter, чтобы выйти...")
            except Exception:
                pass
        return 1
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        out(f"\nНЕПРЕДВИДЕННАЯ ОШИБКА: {exc}")
        if not args.yes:
            try:
                input("Нажмите Enter, чтобы выйти...")
            except Exception:
                pass
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
