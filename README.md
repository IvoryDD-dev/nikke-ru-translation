# NIKKE RU — русификатор NIKKE онлайн (русский перевод GODDESS OF VICTORY: NIKKE, PC 153.6.10)

![NIKKE RU — русификатор NIKKE онлайн для официального PC-клиента](docs/assets/banner.png)

[![Скачать NIKKE_RU_Online_Setup.exe](https://img.shields.io/badge/%D0%A1%D0%BA%D0%B0%D1%87%D0%B0%D1%82%D1%8C-NIKKE_RU_Online_Setup.exe-e11d48?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/latest/download/NIKKE_RU_Online_Setup.exe)
[![Release](https://img.shields.io/github/v/release/IvoryDD-dev/nikke-ru-translation?label=release&style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/IvoryDD-dev/nikke-ru-translation/total?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases)
[![Stars](https://img.shields.io/github/stars/IvoryDD-dev/nikke-ru-translation?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/stargazers)
[![Game version](https://img.shields.io/badge/game%20version-153.6.10-blue?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation)
[![Strings](https://img.shields.io/badge/strings-604325-brightgreen?style=for-the-badge)](#что-внутри)
[![License](https://img.shields.io/github/license/IvoryDD-dev/nikke-ru-translation?style=for-the-badge)](LICENSE)
[![Site](https://img.shields.io/badge/site-ivorydd--dev.github.io-blue?style=for-the-badge)](https://ivorydd-dev.github.io/nikke-ru-translation/)

**Русификатор NIKKE онлайн** — русский перевод GODDESS OF VICTORY: NIKKE (PC, версия 153.6.10) для официального онлайн-клиента: сюжет, интерфейс, персонажи, навыки, события, предметы и системные сообщения. **606 341 строка в 33 таблицах `Locale_*`** (605 427 с непустым EN; 459 609 уникальных строк; переведено 571 943 строки). Один EXE — скачал, запустил, играешь на русском.

**NIKKE Russian translation / RU localization for GODDESS OF VICTORY: NIKKE (PC 153.6.10)** — full Russian text dataset (605,427 non-empty EN rows, 459,609 unique strings, 33 `Locale_*` tables; 571,943 rows translated) + Python patch builder for NKDB `.lsc`/`.lss` containers.

> Фанатский проект, не аффилирован с Shift Up Corp. / Proxima Beta. Оригинальные файлы игры в репозиторий не входят.

## Скачать

- **Онлайн-установщик для PC-клиента (Windows x64, один EXE):** [`NIKKE_RU_Online_Setup.exe`](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/latest/download/NIKKE_RU_Online_Setup.exe) + `SHA256SUMS.txt` в последнем релизе — скачал, запустил, русский текст в официальном онлайн-клиенте. Подробнее: [Онлайн-установщик](#онлайн-установщик-для-pc-клиента-windows).
- **[Релиз v1 (скачать)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/tag/v1)** — `nikke-ru-v1.zip` (данные перевода, патчер, документация) и `SHA256SUMS.txt`.
- Страница проекта: [ivorydd-dev.github.io/nikke-ru-translation](https://ivorydd-dev.github.io/nikke-ru-translation/).
- В репозитории: `data/nikke_ru.jsonl.gz` (перевод), `data/glossary_ru.tsv` (глоссарий), `tools/` (извлечение и сборка), `online/` (онлайн-установщик и исходники прокси).

## Онлайн-установщик для PC-клиента (Windows)

Один файл `NIKKE_RU_Online_Setup.exe` (~54,5 МБ) — для установленной официальной PC-версии NIKKE (Windows 10/11 x64). Python и игровые файлы не требуются, готовые базы в EXE не входят.

1. Скачайте `NIKKE_RU_Online_Setup.exe` и при желании сверьте SHA-256 с `SHA256SUMS.txt` из релиза.
2. Закройте игру и лаунчер, запустите установщик.
3. Установщик сам найдёт папку игры (обычно `C:\NIKKE`), попросит подтвердить путь и установку (15–30 секунд).
4. Запустите игру через официальный лаунчер NIKKE; в настройках игры должен быть выбран английский язык (**English**) — перевод подменяет английские строки.

Что делает установщик:

- локально собирает 36 русских SQLite-баз из файлов вашей игры (расшифровывает NKDB, сверяет `en_sha256`, поэтому строки от других версий игры не портятся, а пропускаются) — готовые базы в EXE не входят;
- сохраняет оригинальный `sqlite3.dll` в `%LOCALAPPDATA%\NIKKE_RU\backup`, кладёт его копию как `sqlite3_orig.dll` рядом с прокси и в корень `NIKKE\game`;
- ставит чистый прокси `sqlite3.dll` (clean-room, MIT, исходники — `online/proxy/`; экспортирует те же 285 функций и ординалов, что и оригинал), который перенаправляет открытие английских таблиц (`lss`, `saus\raw`) на русские базы из `%LOCALAPPDATA%\NIKKE_RU\db`;
- подписанные файлы данных игры (`.lsc`, `.lss`, `.ndb`) не изменяет — заменяется только `Plugins\x86_64\sqlite3.dll` (оригинал сохраняется в бэкапе и как `sqlite3_orig.dll`).

**Удаление / восстановление:**

- запустите установщик ещё раз и выберите `2 — удалить`, либо запустите `%LOCALAPPDATA%\NIKKE_RU\uninstall.cmd`, либо `NIKKE_RU_Online_Setup.exe --restore`;
- оригинальный `sqlite3.dll` возвращается из бэкапа, добавленные `sqlite3_orig.dll`, `sqlite_proxy.ini`, `db` и служебные файлы удаляются.

**Важно:**

- Windows 10/11 x64, установленная PC-версия NIKKE; перед запуском игра и лаунчер должны быть закрыты;
- после обновления игры просто запустите установщик заново — базы пересоберутся под новые файлы;
- если игра установлена в защищённую папку (например, `Program Files`), запустите EXE от имени администратора;
- **риск:** подмена `sqlite3.dll` меняет окружение онлайн-клиента. Это может нарушать пользовательское соглашение и правила игры (включая античит), возможен бан аккаунта. Используйте только на свой страх и риск. Проект некоммерческий, не аффилирован с Shift Up Corp. / Proxima Beta; по требованию правообладателя материалы будут удалены;
- сборка EXE из исходников: `powershell -ExecutionPolicy Bypass -File online\build_exe.ps1` (нужны Python 3.10+, `pip install pyinstaller pycryptodome`).

## Что внутри

- 33 таблицы `Locale_*` (`Locale_MainScenario`, `Locale_SubScenario`, `Locale_NikkeEpisode`, `Locale_Counseling`, `Locale_Event`, `Locale_Character`, `Locale_Skill`, `Locale_System`, `Locale_Item`, `Locale_Stage`, `Locale_Tutorial`, `Locale_DaveSystem` и др.);
- **605 427** строк с непустым английским текстом (606 341 строка всего), **459 609** уникальных строк; переведено **571 943** строки, остальные — имена/почты/ID/служебные нетекстовые строки;
- дополнительный набор `data/nikke_extra.jsonl.gz`: 263 русских поисковых алиаса персонажей (`CharacterSearchTable_en`), 1 691 поисковое слово навыков (`CharacterSkillSearchTable_en`) и 7 строк `AppInfo`.
- ревизия **v1.3** (2026-12-24): 944 QA-правки, 175 строк «Арк Рейнджерс», 4835 строк `Ковчег → Арк`, 3798 строк канонизации имён и терминов (Белоснежка, Ред Худ, Эдем, Скарлет, Блан, Нуар, Алиса, Русалочка, Нойз, Хелм, Литер, Мариан, Джекал, Кафе горничных, Арена Чемпионов, Куб Гармонии, Монетный Раш, Миссилис, Тетра и др.), 6 ручных правок; `en_sha256` не менялись, см. `tools/qa_translation.py`.
- переводы хранятся в `data/nikke_ru.jsonl.gz`: `{"table", "key", "en_sha256", "ru"}` — оригинальный английский текст в публичный набор не входит, только его SHA-256;
- сохранены теги и плейсхолдеры: `<color=#00AEFF>`, `</color>`, `<word_group=10025>`, `</word_group>`, `<b>`, `{0}`, `{description_value_01}`, `{AccountData.NickName}`, `[[REDACT]]`, `[[/REDACT]]`, переносы строк и числа;
- глоссарий имён и терминов: `data/glossary_ru.tsv`.

## Как применить

Ниже — офлайн-патч файлов (собирает модифицированные `.lsc`/`.lss` для локального/приватного сервера). Для официального онлайн-клиента используйте [онлайн-установщик](#онлайн-установщик-для-pc-клиента-windows).

Нужны Python 3.10+ и `pycryptodome` (`pip install pycryptodome`), а также собственная установленная копия NIKKE PC 153.6.10.

```powershell
python tools/apply_translation.py --game-dir "C:\NIKKE" --out-dir build
```

Что делает скрипт:
1. Находит `Locale_*.lsc`/`.lss` в `StreamingAssets\lss` и в `saus\raw` (через `saus\catalog.ndb`).
2. Расшифровывает NKDB-контейнеры во временный SQLite (оригинальные файлы не изменяются).
3. Для каждой строки сверяет SHA-256 текущего `en` с `en_sha256` из набора; при несовпадении версии строка пропускается, а не портится.
4. Обновляет колонку `en` по `Key`, проверяет `PRAGMA integrity_check` и заново шифрует NKDB с исходным заголовком/сегментами.
5. Проверяет каждый собранный файл повторной расшифровкой и сверкой строк; пишет результат в `build/lss/` и `build/saus/raw/`, манифест — `build/build-manifest.json`.

Дополнительно: `--tables Locale_System,Locale_Item` (подмножество таблиц), `--data` (свой путь к `nikke_ru.jsonl.gz`), `--out-dir`.

## Важно про установку и подписи

- Оригинальные файлы игры инструмент не меняет — он собирает новые файлы в `build/`.
- Официальный клиент NIKKE 153.6.10 проверяет 96-байтные подписи `.nds` (Ed25519) рядом с `.lsc`/`.lss` и может отбрасывать изменённые таблицы. **В репозитории нет обхода подписей, античита или бинарников игры.**
- Собранные файлы рассчитаны на локальный/офлайн-загрузчик или сервер, который принимает модифицированные таблицы локализации (например, private-server окружение вроде EpinelPS). Установка = бэкап оригинальных `.lsc`/`.lss` и замена их файлами из `build/` (раскладка `build/lss/*` → `StreamingAssets/lss/`, `build/saus/raw/*` → `saus/raw/`).
- Делай бэкап перед заменой. После обновлений игры таблицы и хеши нужно пересобирать.

## Как это сделано

- Источник — только английская версия (`Locale_*.en`). Строки извлечены из собственной копии игры (`tools/extract_nikke.py`), уникальные строки переведены через **GPT-4.1-mini** с постпроверкой (теги/плейсхолдеры/переносы строк 1:1, отсутствие хангыля, проверка длины и утечек латиницы).
- Ошибочные строки добирались точечными повторами и ручными правками; сборка и шифрование NKDB — `tools/apply_translation.py` (формат NKDB: `tools/nkdb.py`).
- Проверка: каждый собранный контейнер расшифровывается заново, обновлённые строки сверяются по `Key`, `PRAGMA integrity_check = ok`. QA-ревизия v1.1: `python tools/qa_translation.py --game-dir "C:\NIKKE" --out-dir qa` — сверяет датасет с оригинальным EN из игры (теги, плейсхолдеры, глоссарий, кальки, латиница, пунктуация) и пишет `qa/qa_report.json` + `qa/qa_candidates.jsonl`.

## Ограничения

- Официальный клиент может не принять файлы без действительной подписи `.nds` (см. выше).
- Имена собственные, аббревиатуры и служебные строки без переводимого текста сохраняются как в оригинале.
- Возможны единичные стилистические шероховатости машинного перевода; структурные проверки (теги, плейсхолдеры, строки) пройдены.
- В репозитории нет `nikke.exe`, игровых файлов, оригинальных `.lsc` и ключей.

## English

**NIKKE Russian translation / RU localization for GODDESS OF VICTORY: NIKKE (PC 153.6.10).** Full Russian text dataset: 605,427 EN rows across 33 `Locale_*` tables (459,609 unique strings; 571,943 translated rows) plus Russian search aliases/keywords and AppInfo — story, UI, characters, skills, events, items and system messages. `data/nikke_ru.jsonl.gz` stores `{"table","key","en_sha256","ru"}` (no original English text, only SHA-256 hashes); `data/nikke_extra.jsonl.gz` adds search aliases/keywords and AppInfo. `tools/apply_translation.py` decrypts NKDB `.lsc`/`.lss` containers from your own clean game copy, verifies EN hashes, updates the `en` column, inserts Russian search aliases/keywords and re-encrypts/verifies the files into `build/`.

**One-click online installer (Windows x64):** download `NIKKE_RU_Online_Setup.exe` and `SHA256SUMS.txt` from the latest release, close the game and launcher, and run the EXE. It finds your game folder, builds the 36 Russian SQLite databases locally from your own game files (verifying `en_sha256`), backs up the original `sqlite3.dll`, installs the clean-room MIT proxy (`online/proxy/`, all 285 exports/ordinals compatible) and stores its working files in `%LOCALAPPDATA%\NIKKE_RU`. Select English in the game settings. Run the installer again and choose delete, or run `%LOCALAPPDATA%\NIKKE_RU\uninstall.cmd`, to restore the original DLL. No game files or prebuilt databases are included in the repository or EXE. Build the installer with `powershell -ExecutionPolicy Bypass -File online\build_exe.ps1`. **Warning:** replacing `sqlite3.dll` modifies the online client environment, may violate the game's ToS/anti-cheat rules and risks account suspension; use at your own risk. Non-commercial fan project, not affiliated with Shift Up Corp. / Proxima Beta; materials will be removed on rights holder request.

Looking for a *NIKKE русский перевод / русификатор NIKKE / Nikke RU patch*? Download the latest release. No `.nds` signature bypass or anti-cheat bypass are included; modified tables target local/offline loaders or private-server setups that accept unsigned localization files. Not affiliated with Shift Up Corp. / Proxima Beta.

## Благодарности

- Формат NKDB и базовые функции чтения/записи контейнеров: [kraskaff/Nikkerus](https://github.com/kraskaff/Nikkerus) (`tools/nkdb.py`, MIT).
- Сообществу моддинга NIKKE.

## Дисклеймер

Фанатский некоммерческий перевод. Права на игру, персонажей, сюжет и оригинальные тексты принадлежат Shift Up Corp. / Proxima Beta. Используй на свой страх и риск; не используй в коммерческих целях.
