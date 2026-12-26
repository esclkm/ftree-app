---
name: gedcom-tools
description: Безопасная работа с GEDCOM-файлом дерева (3_research/tree_data/enriched.ged) — валидация, поиск персон и дублей, добавление новых персон и связей, слияние фрагментов, экспорт для MyHeritage. Использовать, когда просят внести кого-то в дерево, поправить даты, проверить GEDCOM, слить фрагмент, найти дубли или подготовить импорт.
---

# Работа с GEDCOM дерева

> **Заметки этого дерева** вклеиваются ниже сами, при вызове навыка (нет заметок — пусто; вручную — `rodo skill-notes gedcom-tools`). Прочитать перед работой.

!`${CLAUDE_PLUGIN_ROOT}/tools/rodo skill-notes --embed gedcom-tools 2>/dev/null || rodo skill-notes --embed gedcom-tools 2>/dev/null || true`

**Главная база дерева — карточки** (`3_research/tree/`, `START_HERE.md`): новых людей и факты вносить туда (навыки
`card-rules`, `dates`), со ссылкой на источник. GEDCOM нужен, чтобы читать старые и чужие выгрузки.
`3_research/tree_data/enriched.ged` — старый исходник, из которого дерево однажды собрано.

## Чужое дерево из файла

Файл кладётся в `1_sources/others_trees/…`.

```bash
rodo import gedcom <файл.ged> --dry-run    # только показать, что будет
rodo import gedcom <файл.ged>              # пустое дерево — карточки; живое — отчёт о похожих в tree_data/import/
rodo gedcom-tool check <файл.ged>          # цел ли файл: уровни, HEAD/TRLR, битые ссылки, дубли ID
rodo gedcom-tool stats <файл.ged>          # сколько персон, семей, дат
```

Факты из выгрузки — «чужое дерево», уверенность низкая; `--create` в живом дереве заводит карточки с подозрением
`maybe_same`. Людей скрипт не сливает.

## Старый `enriched.ged`

`rodo gedcom-tool find <имя>` · `show <@ID@>` · `dupes` читают именно его; `check` и `stats` без файла — тоже.
**Руками не редактировать** (ни редактором, ни `sed`): одна сбитая строка ломает весь файл. Запись — только
`gedcom_tool.py`: `merge <фрагмент.ged>`, `backup`, `restore` (из последней копии); копии — в
`3_research/tree_data/.ged_backups/`. Во фрагменте: ID людей `@I9xxxxx@`, семей `@F9xxxxx@`; связи с уже известными
людьми не прописывать (при импорте в MyHeritage они задвоятся); у каждого человека `1 SOUR`; имя, восстановленное по
отчеству, — с пометкой в `NOTE`; UTF-8 без BOM, в шапке `1 CHAR UTF-8`; сливать один раз.

Даты — по навыку `dates`: в GEDCOM `12 FEB 1910`, `ABT 1840`, `BET 1830 AND 1850`; диапазон не сужать до `ABT`.

## Обновление дерева на MyHeritage

Свежая выгрузка с сайта → `1_sources/others_trees/myheritage/`, затем `rodo myheritage-update build` и `check` →
`3_research/tree_data/myheritage_update.ged` → Family Tree Builder, Import GEDCOM → Merge (сначала в копию проекта). После
слияния — новая выгрузка и номера новых людей в `gedcom_id` их карточек (`rodo myheritage-update lint` покажет, кому).
Старые заметки MyHeritage не удалять: новые добавлять рядом, с источником и датой.

Не вносить людей, о которых нет ни документа, ни ясного устного свидетельства.
