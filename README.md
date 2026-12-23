# NIKKE RU — русский перевод GODDESS OF VICTORY: NIKKE (PC 153.6.10)

![NIKKE RU — русский перевод GODDESS OF VICTORY: NIKKE (PC 153.6.10)](docs/assets/banner.svg)

[![Release](https://img.shields.io/github/v/release/IvoryDD-dev/nikke-ru-translation?label=release&style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/IvoryDD-dev/nikke-ru-translation/total?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases)
[![Stars](https://img.shields.io/github/stars/IvoryDD-dev/nikke-ru-translation?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation/stargazers)
[![Game version](https://img.shields.io/badge/game%20version-153.6.10-blue?style=for-the-badge)](https://github.com/IvoryDD-dev/nikke-ru-translation)
[![Strings](https://img.shields.io/badge/strings-604325-brightgreen?style=for-the-badge)](#что-внутри)
[![License](https://img.shields.io/github/license/IvoryDD-dev/nikke-ru-translation?style=for-the-badge)](LICENSE)
[![Site](https://img.shields.io/badge/site-ivorydd--dev.github.io-blue?style=for-the-badge)](https://ivorydd-dev.github.io/nikke-ru-translation/)

**Скачать русификатор NIKKE / русский перевод GODDESS OF VICTORY: NIKKE (PC, версия 153.6.10)** — полный перевод текста игры: сюжет, интерфейс, персонажи, навыки, события, предметы и системные сообщения. **606 341 строка в 33 таблицах `Locale_*`** (605 427 с непустым EN; 459 609 уникальных строк; переведено 571 943 строки).

**NIKKE Russian translation / RU localization for GODDESS OF VICTORY: NIKKE (PC 153.6.10)** — full Russian text dataset (605,427 non-empty EN rows, 459,609 unique strings, 33 `Locale_*` tables; 571,943 rows translated) + Python patch builder for NKDB `.lsc`/`.lss` containers.

> Фанатский проект, не аффилирован с Shift Up Corp. / Proxima Beta. Оригинальные файлы игры в репозиторий не входят.

## Скачать

- **[Релиз v1 (скачать)](https://github.com/IvoryDD-dev/nikke-ru-translation/releases/latest)** — `nikke-ru-v1.zip` (данные перевода, патчер, документация) и `SHA256SUMS.txt`.
- Страница проекта: [ivorydd-dev.github.io/nikke-ru-translation](https://ivorydd-dev.github.io/nikke-ru-translation/).
- В репозитории: `data/nikke_ru.jsonl.gz` (перевод), `data/glossary_ru.tsv` (глоссарий), `tools/` (извлечение и сборка).

## Что внутри

- 33 таблицы `Locale_*` (`Locale_MainScenario`, `Locale_SubScenario`, `Locale_NikkeEpisode`, `Locale_Counseling`, `Locale_Event`, `Locale_Character`, `Locale_Skill`, `Locale_System`, `Locale_Item`, `Locale_Stage`, `Locale_Tutorial`, `Locale_DaveSystem` и др.);
- **605 427** строк с непустым английским текстом (606 341 строка всего), **459 609** уникальных строк; переведено **571 943** строки, остальные — имена/почты/ID/служебные нетекстовые строки;
- дополнительный набор `data/nikke_extra.jsonl.gz`: 263 русских поисковых алиаса персонажей (`CharacterSearchTable_en`), 1 691 поисковое слово навыков (`CharacterSkillSearchTable_en`) и 7 строк `AppInfo`.
- переводы хранятся в `data/nikke_ru.jsonl.gz`: `{"table", "key", "en_sha256", "ru"}` — оригинальный английский текст в публичный набор не входит, только его SHA-256;
- сохранены теги и плейсхолдеры: `<color=#00AEFF>`, `</color>`, `<word_group=10025>`, `</word_group>`, `<b>`, `{0}`, `{description_value_01}`, `{AccountData.NickName}`, `[[REDACT]]`, `[[/REDACT]]`, переносы строк и числа;
- глоссарий имён и терминов: `data/glossary_ru.tsv`.

## Как применить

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
- Проверка: каждый собранный контейнер расшифровывается заново, обновлённые строки сверяются по `Key`, `PRAGMA integrity_check = ok`.

## Ограничения

- Официальный клиент может не принять файлы без действительной подписи `.nds` (см. выше).
- Имена собственные, аббревиатуры и служебные строки без переводимого текста сохраняются как в оригинале.
- Возможны единичные стилистические шероховатости машинного перевода; структурные проверки (теги, плейсхолдеры, строки) пройдены.
- В репозитории нет `nikke.exe`, игровых файлов, оригинальных `.lsc` и ключей.

## English

**NIKKE Russian translation / RU localization for GODDESS OF VICTORY: NIKKE (PC 153.6.10).** Full Russian text dataset: 605,427 EN rows across 33 `Locale_*` tables (459,609 unique strings; 571,943 translated rows) plus Russian search aliases/keywords and AppInfo — story, UI, characters, skills, events, items and system messages. `data/nikke_ru.jsonl.gz` stores `{"table","key","en_sha256","ru"}` (no original English text, only SHA-256 hashes); `data/nikke_extra.jsonl.gz` adds search aliases/keywords and AppInfo. `tools/apply_translation.py` decrypts NKDB `.lsc`/`.lss` containers from your own clean game copy, verifies EN hashes, updates the `en` column, inserts Russian search aliases/keywords and re-encrypts/verifies the files into `build/`.

Looking for a *NIKKE русский перевод / русификатор NIKKE / Nikke RU patch*? Download the latest release. No game files, `.nds` signature bypass or anti-cheat bypass are included; modified tables target local/offline loaders or private-server setups that accept unsigned localization files. Not affiliated with Shift Up Corp. / Proxima Beta.

## Благодарности

- Формат NKDB и базовые функции чтения/записи контейнеров: [kraskaff/Nikkerus](https://github.com/kraskaff/Nikkerus) (`tools/nkdb.py`, MIT).
- Сообществу моддинга NIKKE.

## Дисклеймер

Фанатский некоммерческий перевод. Права на игру, персонажей, сюжет и оригинальные тексты принадлежат Shift Up Corp. / Proxima Beta. Используй на свой страх и риск; не используй в коммерческих целях.
