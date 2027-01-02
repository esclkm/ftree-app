#!/usr/bin/env python3
"""Всё, что известно о снимке: строка описи (00_ОПИСЬ*.md рядом со снимками) и метки внутри jpg.

Сайт показывает это в окне просмотра фото человека: подпись, все колонки строки описи («Кто», «Где и когда»…),
из какой описи строка и что записано в самом файле (описание, дата, место, ключевые слова).

Строку описи снимок находит двумя путями:
  1. имя файла названо в строке — `Анна-Ковальчик_с-дочерью_1933.jpg` (оригинал или копия, в любой колонке);
  2. копия из присылки — имя кончается на «_присылка-2026-11-28-архив-37»: опись в папке присылки
     1_sources/family/messages/2026-11-28_…, строка № 37 в разделе, где есть слово «архив» (у присылки с одной
     таблицей — «_присылка-2026-11-23-13», без слова).
Длинное имя в описи бывает сокращено: `Анна-Ковальчик_с-дочерью_…-11.jpg`. Оно тоже находит снимок, если подходит строка только одна.

    tools/py tools/scripts/photo_info.py "<имя снимка.jpg>" [...]   # что найдено о снимке
    tools/py tools/scripts/photo_info.py --missing                    # фото из карточек людей, о которых описи нет
"""
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import paths

IMG = r"\.(?:jpe?g|png|webp)"
CHAR = r"[^\s`|\[\]()«»„“\"']"
NAME = re.compile(rf"((?:{CHAR}|\({CHAR}*\))+{IMG})", re.I)  # скобки — только парой внутри имени: «Анна(предп)_1930.jpg», но не «(Анна.jpg)»
PRESYLKA = re.compile(r"присылка-(\d{4}-\d{2}-\d{2})(?:-([^\W\d_]+))?-(\d+)$", re.I)
# колонки, что не показываем посетителю: номер строки и имена файлов
SKIP = ("№", "#", "файл", "оригинал", "кадр", "вырезк", "копи", "снимок")
CAPTION = ("подпись", "что")


def N(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


# чей альбом и кто передал — строкой в шапке описи; нет её — коллекция называется заголовком описи
COLLECTION = re.compile(r"^\*\*Коллекция:\*\*\s*(\S.*)$")


@functools.cache
def rows() -> list[dict]:
    """Все строки таблиц описей: {"inv", "line" (номер строки файла, с нуля), "title", "collection", "section", "header", "cells"}."""
    out = []
    invs = [p for base in (paths.SOURCES, paths.TRANSCRIPTS) if base.exists() for p in base.rglob("00_ОПИСЬ*.md")]
    for inv in sorted(invs):
        title, section, header, coll = inv.stem, "", None, ""
        for i, line in enumerate(N(inv.read_text(encoding="utf-8")).split("\n")):
            if line.startswith("# "):
                title = line[2:].strip()
            if not coll and header is None and (m := COLLECTION.match(line)):
                coll = m[1].strip()
            if line.startswith("#"):
                section, header = line.lstrip("#").strip(), None
                continue
            if not line.startswith("|"):
                header = None if not line.strip() else header
                continue
            if re.fullmatch(r"[\s|:-]+", line):
                continue
            cells = _cells(line)
            if header is None:
                header = cells
                continue
            out.append({"inv": inv, "line": i, "title": title, "collection": coll or title, "section": section, "header": header, "cells": cells})
    return out


@functools.cache
def _index():
    by_name, by_num = {}, {}
    for r in rows():
        for c in r["cells"]:
            for m in NAME.findall(c):
                by_name.setdefault(N(Path(m).name), r)
        date = re.match(r"\d{4}-\d{2}-\d{2}", r["inv"].parent.name)
        if date and r["header"][0].strip() in ("№", "#") and (num := re.match(r"\d+", r["cells"][0])):
            by_num.setdefault((date[0], int(num[0])), []).append(r)
    # сокращённые имена: «начало_…-11.jpg» → (образец, строка); начало короче восьми букв («…-07.jpg») подошло бы к чужому снимку
    short = [(re.compile(".+".join(map(re.escape, name.split("…"))), re.I), r)
             for name, r in by_name.items() if "…" in name and len(name.partition("…")[0]) >= 8]
    return by_name, by_num, short


def row_for(name: str) -> dict | None:
    """Строка описи о снимке или None."""
    by_name, by_num, cut = _index()
    name = N(Path(name).name)
    if name in by_name:
        return by_name[name]
    short = {id(r): r for rx, r in cut if rx.fullmatch(name)}
    if len(short) == 1:
        return next(iter(short.values()))
    m = PRESYLKA.search(Path(name).stem)
    if not m:
        return None
    hits = by_num.get((m[1], int(m[3])), [])
    if m[2]:
        hits = [r for r in hits if m[2].lower()[:4] in r["section"].lower()]
    return hits[0] if len(hits) == 1 else None


def from_row(r: dict) -> dict:
    """{"caption": подпись, "rows": [(колонка, значение)], "origin": «опись · раздел, № N»} — строки как в описи."""
    pairs = [(h.strip(), c) for h, c in zip(r["header"], r["cells"]) if c and c not in ("—", "-")]
    keep = [(h, c) for h, c in pairs if not h.lower().startswith(SKIP)]
    ci = next((i for i, (h, _) in enumerate(keep) if h.lower().startswith(CAPTION)), 0)
    num = r["cells"][0] if r["header"][0].strip() in ("№", "#") else ""
    where = " · ".join(x for x in (r["title"], r["section"] if r["section"] != r["title"] else "") if x)
    return {"caption": keep[ci][1] if keep else "", "rows": [x for i, x in enumerate(keep) if i != ci],
            "origin": f"{where}{f', № {num}' if num else ''}"}


# метки внутри jpg: (что, теги exiftool по порядку — берём первый непустой)
TAGS = [("Описание в файле", ("XMP-dc:Description", "IPTC:Caption-Abstract", "EXIF:ImageDescription")),
        ("Название в файле", ("XMP-dc:Title", "IPTC:ObjectName")),
        ("Дата в файле", ("XMP-photoshop:DateCreated", "EXIF:DateTimeOriginal", "IPTC:DateCreated")),
        ("Место в файле", ("XMP-iptcExt:LocationShownCity", "XMP-iptcCore:Location", "XMP-photoshop:City", "IPTC:City")),
        ("Страна в файле", ("XMP-photoshop:Country", "IPTC:Country-PrimaryLocationName")),
        ("Ключевые слова", ("XMP-dc:Subject", "IPTC:Keywords")),
        ("Автор", ("XMP-dc:Creator", "EXIF:Artist", "IPTC:By-line")),
        ("Источник", ("XMP-photoshop:Source", "XMP-dc:Source", "IPTC:Source", "XMP-photoshop:Credit")),
        ("Примечание в файле", ("EXIF:UserComment", "XMP-exif:UserComment"))]


def tags(files: list[Path]) -> dict[Path, list[tuple[str, str]]]:
    """Метки внутри файлов: {путь: [(что, значение)]}; нет exiftool — пусто."""
    exe, files = shutil.which("exiftool"), [f for f in files if f.exists()]
    if not exe or not files:
        return {}
    want = sorted({t for _, ts in TAGS for t in ts})
    out = {}
    for i in range(0, len(files), 400):
        part = files[i:i + 400]
        res = subprocess.run([exe, "-json", "-G1", "-charset", "filename=utf8", *[f"-{t}" for t in want], *map(str, part)],
                             capture_output=True, text=True)
        for d in json.loads(res.stdout or "[]"):
            rows_ = []
            for label, ts in TAGS:
                v = next((d[t] for t in ts if d.get(t) not in (None, "", [])), None)
                if v is not None:
                    v = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
                    if label.startswith("Дата"):
                        v = re.sub(r"^(\d{4}):(\d{2}):(\d{2}).*", r"\3.\2.\1", v)
                    rows_.append((label, N(v)))
            out[Path(N(d["SourceFile"]))] = rows_
    return out


GED_TAGS = {"TITL": "Название", "DATE": "Дата", "PLAC": "Место", "NOTE": "Примечание"}


@functools.cache
def gedcom() -> dict[str, list[tuple[str, str]]]:
    """Подписи снимков в выгрузках дерева (GEDCOM: OBJE → FILE, TITL, DATE, PLAC, NOTE): {имя файла: [(что, значение)]}.
    Это снимки, скачанные с MyHeritage (I500999_01_….jpg), — у них нет описи, но есть название с сайта."""
    files = sorted((paths.SOURCES / "others_trees" / "myheritage").glob("*.ged")) + sorted(paths.RESEARCH.glob("tree_data/*.ged"))
    out = {}
    for ged in files:
        block, lvl = None, 0
        for line in N(ged.read_text(encoding="utf-8", errors="replace")).splitlines():
            m = re.match(r"(\d+) (\S+) ?(.*)", line.strip())
            if not m:
                continue
            n, tag, val = int(m[1]), m[2], m[3].strip()
            if tag == "OBJE":
                block, lvl = {"files": [], "rows": []}, n
                continue
            if block is None:
                continue
            if n <= lvl:
                for f in block["files"]:
                    if block["rows"]:
                        out.setdefault(f, block["rows"])
                block = None
                continue
            if tag == "FILE" and val:
                block["files"].append(N(re.split(r"[\\/]", val)[-1]))
            elif tag in GED_TAGS and val and n == lvl + 1 or (tag in ("DATE", "PLAC") and val):
                block["rows"].append((GED_TAGS[tag], val))
    return out


def info(name: str, path: Path | None = None, file_tags: list | None = None) -> dict | None:
    """Всё о снимке: {"caption", "rows", "origin"} — из описи, выгрузки дерева и меток файла; ничего нет — None."""
    r = row_for(name)
    out = from_row(r) if r else {"caption": "", "rows": [], "origin": ""}
    for label, v in gedcom().get(N(Path(name).name), []):
        if label == "Название" and not out["caption"]:
            out["caption"] = v
            out["origin"] = out["origin"] or "выгрузка дерева (GEDCOM)"
        elif v not in (out["caption"], *[x for _, x in out["rows"]]):
            out["rows"].append((label, v))
    if file_tags is None and path:
        file_tags = tags([path]).get(Path(N(str(path))), [])
    for label, v in file_tags or []:
        if label.startswith("Описание") and not out["caption"]:
            out["caption"] = v
        elif v not in (out["caption"], *[x for _, x in out["rows"]]):
            out["rows"].append((label, v))
    return out if out["caption"] or out["rows"] else None


YEAR = re.compile(r"(?<!\d)(1[6-9]\d\d|20[0-3]\d)(?!\d)(-?[ех](?!\w))?")   # «1960-е», «1960е», «начало 1960-х» — десятилетие
WHEN = ("где и когда", "когда", "год", "дата")          # колонки описи и метки, где записан год снимка
# скобка о том, кто и когда рассказал («со слов папы, 28.11.2026», «ответ в Телеграме») — это не год снимка
TOLD = re.compile(r"\([^()]*(?:слов|ответ|папа,|мама,|Павел|присыл|Телеграм|А\d\d)[^()]*\)|\*[^*]*\*")
# день, когда снимок прислали, отсканировали или о нём рассказали, — не год съёмки. В имени файла:
# «…_мамин-архив-2026-12-15», «…_присылка-Имени-Фамилии_2026-12-23-3», «…_мамин-архив_2026-05-04_сообщ-41»; дата впереди —
# «2026-12-24_Имя-Фамилия_Viber_1-…», «2026-05-04_сканер_снимок-9», «2026-05-04_101112_40001» (выгрузка Телеграма: дата,
# время, номер сообщения). Дата снимка стоит отдельно, после «_»: «…_могила_2026-11-07», «семейный-архив_1985-08-02»;
# у метрики — впереди: «1827-10-16_брак_…».
SENT = re.compile(r"(?:^|_)(?:присылка-[^_]*?[-_]?\d{4}-\d{2}-\d{2}|[^_\d]*архив-20[2-9]\d-\d{2}-\d{2}).*$|"
                  r"^\d{4}-\d{2}-\d{2}(?=_.*_(?:viber|telegram|whatsapp)(?:_|$))|"
                  r"^20[2-9]\d-\d{2}-\d{2}(?=_(?:\d{6}_\d+$|(?:.*[_-])?(?:сканер(?:_|$)|(?:снимок|сообщ)-\d)))|"
                  r"_20[2-9]\d-\d{2}-\d{2}(?=_сообщ-\d)", re.I)
# в описи: «та же одежда, что на присылка-2026-11-28-архив-37», «со слов Анны 26.12.2026», «Подтвердил Иван 25.09.2026»,
# «второй отпечаток — № 3 из сканера (04.05.2026)»
SENT_IN_TEXT = re.compile(r"присылка-\d{4}-\d{2}-\d{2}[\w-]*|(?:со слов|подтверди)[^.;,()]*?\d{1,2}\.\d{2}\.\d{4}|"
                          r"сканер\w*\s*\(\d{1,2}\.\d{2}\.\d{4}\)", re.I)
ABOUT = re.compile(r"(?:около|≈|ок\.)\s*(1[6-9]\d\d|20[0-3]\d)(?!\d)", re.I)
SAME_AS = re.compile(r"как на (?:снимке )?(\d+)")


def _shot(text: str) -> str:
    """Текст без дат присылки и рассказа — остаётся то, что сказано о самой съёмке."""
    return SENT_IN_TEXT.sub(" ", TOLD.sub(" ", text or ""))


def _year_in(text: str) -> int | None:
    """Первый год в тексте; «1960-е» — середина десятилетия (1965)."""
    m = YEAR.search(_shot(text))
    return (int(m[1]) + 5 if m[2] else int(m[1])) if m else None


def year(name: str, inf: dict | None = None, _depth: int = 0) -> int | None:
    """Год снимка — чтобы ставить фото человека по времени. Откуда: колонка описи «Где и когда» / «Год», дата в
    выгрузке дерева или в самом файле; затем год в имени файла («…_1985-08-02_…»); затем подпись. Дата присылки — не год (SENT). «Как на 34» —
    год снимка 34 той же присылки. Нет нигде — None (такие снимки идут в конец)."""
    inf = inf if inf is not None else info(name)
    rows_ = (inf or {}).get("rows", [])
    for h, v in rows_:
        if h.strip().lower().startswith(WHEN) and (y := _year_in(v)):
            return y
    stem = SENT.sub("", N(Path(name).stem))
    stem = re.sub(r"^I\d+_\d+_", "", stem)            # номер человека из выгрузки MyHeritage — не год
    if (y := _year_in(stem.replace("_", " "))):
        return y
    if _depth == 0 and (m := PRESYLKA.search(Path(name).stem)):
        for h, v in rows_:
            if (s := SAME_AS.search(v)):
                kind = f"-{m[2]}" if m[2] else ""
                return year(f"x_присылка-{m[1]}{kind}-{int(s[1])}.jpg", _depth=1)
    for h, v in rows_:                                 # «около 1968» в любой колонке («Кто»…) — оценка по возрасту детей
        if (m := ABOUT.search(_shot(v))):
            return int(m[1])
    return _year_in((inf or {}).get("caption", ""))


def _said(name: str, inf: dict | None) -> str:
    """Всё, что сказано о снимке, одной строкой: имя файла, подпись, колонки описи — без дат присылки."""
    return _shot(" ".join([SENT.sub("", N(Path(name).stem)).replace("_", " "), (inf or {}).get("caption", ""),
                           *(v for _, v in (inf or {}).get("rows", []))]))


def year_is_rough(name: str, y: int | None, inf: dict | None = None) -> bool:
    """Год снимка — оценка: «1960-е» (середина, 1965), «ок. 1965», «предп.», «1970-80е». Точный — только написанный сам по себе."""
    if not y:
        return False
    text = _said(name, inf if inf is not None else info(name))
    sure = re.search(rf"(?<!\d){y}(?!\d|-?[ех]|[-–]\d0-?[ех])", text)
    return not sure or bool(re.search(rf"(?:около|ок\.?|≈|~|вероятно|предп\.?)\s*(?:зимы|весны|лета|осени)?\s*{y}", text, re.I))


ROUGH = 5   # лет в обе стороны: «около 1965» — это 1960–1970


def year_range(name: str, y: int, inf: dict | None = None) -> tuple[int | None, int | None]:
    """Между какими годами сделан снимок, если year() дал y: (не раньше, не позже); None — с этой стороны не известно.
    «1965» — (1965, 1965); «1930-е» — (1930, 1939); «1970-80е» — (1970, 1989); «1955–1957» — (1955, 1957);
    «около 1965» — ±ROUGH; «до 1965» — (None, 1965); «после 1965» — (1965, None)."""
    inf = inf if inf is not None else info(name)
    text = _said(name, inf)
    if (m := re.search(rf"(?<!\d){y}\s*[-–—]\s*(\d{{4}})(?!\d)(-?[ех](?!\w))?", text)) and int(m[1]) > y:
        lo, hi = y, int(m[1]) + (9 if m[2] else 0)
        return (lo - ROUGH, hi + ROUGH) if year_is_rough(name, y, inf) and not m[2] else (lo, hi)
    if year_is_rough(name, y, inf):
        ten = y // 10 * 10
        if m := re.search(rf"(?<!\d){ten}(?:\s*[-–—]\s*(\d0))?\s*-?[ех](?!\w)", text):
            last = ten // 100 * 100 + int(m[1]) if m[1] else ten
            return ten, max(last, ten) + 9
        return y - ROUGH, y + ROUGH
    if re.search(rf"(?<!\w)(?:до|не поз(?:же|днее)|(?<!не )раньше)\s*{y}(?!\d)", text, re.I):
        return None, y
    if re.search(rf"(?<!\w)(?:после|не раньше|с)\s+{y}(?!\d)", text, re.I):
        return y, None
    return y, y


def main(argv: list[str]) -> None:
    import avatar
    where = avatar.media_paths()
    if argv[:1] == ["--missing"]:
        import photo_faces
        names = sorted(photo_faces.media_of_people())
        miss = [n for n in names if not info(n)]
        print(f"фото в карточках людей: {len(names)}, ничего не известно: {len(miss)}")
        print("\n".join(miss))
        return
    for name in argv:
        print(f"== {name}")
        got = info(name, where.get(N(Path(name).name)))
        if not got:
            print("  ничего не найдено")
            continue
        print(f"  подпись: {got['caption']}")
        for h, v in got["rows"]:
            print(f"  {h}: {v}")
        print(f"  откуда: {got['origin']}")


if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
    else:
        main(sys.argv[1:])
