#!/usr/bin/env python3
"""«Кто на фото?» — снимки, где не все люди узнаны, и постоянные номера людей на них.

Что даёт. Страница сайта /<язык>/who показывает снимок с номерами и спрашивает родню, кто под каким номером
(web/src/app/pages/Who.tsx). Ответ приходит заметкой с сайта — issue в репозитории дерева; его читает photo_answers.py.
Список собирает выгрузка сайта (site_export.py) из того, что уже есть: описи 00_ОПИСЬ*.md (photo_info.py), имена на
лицах внутри jpg (photo_faces.py) и лица, которые нашло распознавание macOS (faces.swift).

Снимок остаётся в списке, пока не ясно всё — кто, что, когда и где:
  - в описи о людях, времени или месте сказано не наверняка: значок 🟡 ❓ ⚪, «вероятно», «возможно», «не узнан»; у подписи — значок;
  - или «когда» и «где» в строке описи пусты (у снимка без строки описи о них не спрашиваем: ждём только имён);
  - или на снимке есть лицо, о котором ничего не известно.
Ясно всё — следующая сборка переносит снимок в «Хронику → Семейные снимки» (state = done). «Случайный человек» (skip) и «уже не узнать»
(LOST) — тоже ответы: из-за прохожего или забытого года снимок не ждёт вечно.
Документы, могилы, повторы («как на № 13») и снимки не из семьи (1_sources/found, others_trees) — нет.

Кто под номером — по порядку: имя на лице в самом jpg (узнан) → запись описи с номером «3 — [[Имя]]» → записи описи
по порядку слева направо, если их столько же, сколько лиц без имени (догадка). Не сошлось — номер без догадки, а люди из
описи предлагаются кнопками.

Номера. Выдаются один раз, слева направо, и хранятся в 3_research/tree_data/photo_people.json (в git дерева): родня уже
видела «номер 5» и ответила про него. Новый поиск лиц узнаёт прежних по месту на снимке, новым даёт следующие номера.

    rodo photo-who list                    # что будет на странице: снимки, номера, догадки
    rodo photo-who show "<файл или номер снимка>"   # снимок с постоянными номерами → путь к картинке
    rodo photo-who drop <номер снимка> N   # под номером N не человек (пятно, рисунок) — больше не спрашивать
    rodo photo-who skip <номер снимка> N   # под номером N случайный человек, его не узнать — снимок из-за него не ждёт
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paths
import photo_faces
import photo_info
from cards.notes import N

REGISTRY = paths.TREE_DATA / "photo_people.json"
FOUND = photo_faces.CACHE / "found.json"
IMG = (".jpg", ".jpeg", ".png", ".webp")

MARKS = "🟢🟡❓⚪"
DOUBT = re.compile(r"[🟡❓⚪]|вероятно|возможно|не\s+узна(?!ть)|неизвест|\?", re.I)
NOBODY = re.compile(r"не\s+(?:о?по|у)зна|неизвест|не\s+назва|не\s+сказан", re.I)
NOT_HIM = re.compile(r"^не \[\[")  # «5 — не [[Имя]] (со слов …)» — так photo_answers.py пишет ответ «нет»: это не догадка
BEFORE = "; прежде: "              # дальше в ячейке — что было записано до ответа (photo_answers.py)
ALSO = "; ещё в описи: "           # ответ был только «когда» или только «где» — дальше прежняя запись общего столбца
LOST = "уже не узнать"             # ответ «когда» или «где», после которого больше не спрашиваем
ASKS = ("what", "when", "where")
REPEAT = re.compile(r"^\W*как на (?:№|снимк|\d)", re.I)
WHEN = ("когда", "год", "дата", "датировка")
LINK = re.compile(r"\[\[([^\]|\\]+)(?:\\?\|([^\]]*))?\]\]")
NUMBER = re.compile(r"^(?:№\s*)?(\d{1,3})\s*[—–:]\s+")
# документ, а не люди: паспорт, метрика, прописка. «Фото на документ» — люди.
PAPER = re.compile(r"паспорт|свидетельств|аттестат|удостоверен|диплом|трудов\w*[- ]книж|военн\w*[- ]билет|cédula|cedula|\bdni\b|"
                   r"прописк|домов\w*[- ]книг|справк|анкет", re.I)
PORTRAIT = re.compile(r"фото[- ](?:на|из|с|для)[- ]", re.I)


# ---------- номера ----------

def load() -> dict[str, dict]:
    """Номер снимка → {"file", "was"?, "people": [{"n", "box", "not"?, "sure"?, "drop"?}]}. was — прежние имена файла; box — лицо в
    долях [x0, y0, x1, y1]; not — кого здесь точно нет (cr_id или имя словами); sure — подтвердили ответом с сайта; drop — не человек."""
    return json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {}


def save(reg: dict[str, dict]) -> None:
    """Через временный файл и замену: выгрузку и проверки иногда зовут одновременно."""
    text = json.dumps(dict(sorted(reg.items())), ensure_ascii=False, indent=1) + "\n"
    if REGISTRY.exists() and REGISTRY.read_text(encoding="utf-8") == text:
        return
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_name(f".{REGISTRY.name}.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, REGISTRY)


def entry_of(reg: dict[str, dict], file: str) -> tuple[str, dict]:
    """(номер, запись) снимка; нет — новая, в reg уже вписана. Номер — по имени файла, без самого имени: в нём бывает адрес."""
    file = N(file)
    for pid, e in reg.items():
        if file == e["file"] or file in e.get("was", []):
            return pid, e
    base = pid = hashlib.sha256(file.encode()).hexdigest()[:8]
    k = 0
    while pid in reg:  # совпали первые знаки у двух имён
        k += 1
        pid = hashlib.sha256(f"{base}{k}".encode()).hexdigest()[:8]
    reg[pid] = {"file": file, "people": []}
    return pid, reg[pid]


def same_place(a: list[float], b: list[float]) -> bool:
    """Две рамки — вокруг одного лица: середина каждой внутри другой (рамку руками ставят крупнее, чем распознавание)."""
    def inside(p, q):
        x, y = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
        return q[0] <= x <= q[2] and q[1] <= y <= q[3]
    return inside(a, b) and inside(b, a)


def number(entry: dict, boxes: list[list[float]]) -> list[dict]:
    """Дать номера новым лицам — слева направо, после уже выданных; прежние не меняются, даже если их больше не нашли."""
    fresh: list[list[float]] = []
    for b in boxes:
        if not any(same_place(b, o) for o in [*(p["box"] for p in entry["people"]), *fresh]):
            fresh.append([round(v, 4) for v in b])
    n = max((p["n"] for p in entry["people"]), default=0)
    for b in sorted(fresh, key=lambda b: b[0] + b[2]):
        n += 1
        entry["people"].append({"n": n, "box": b})
    return entry["people"]


def find_faces(files: list[Path]) -> dict[Path, list[list[float]]]:
    """Лица в долях снимка; найденное помним по размеру и времени файла. Нет распознавания macOS — пусто: номера, что уже
    выданы, остаются."""
    import avatar
    cache = json.loads(FOUND.read_text()) if FOUND.exists() else {}
    stats = {f: f.stat() for f in files}
    todo = [f for f in files if not ((c := cache.get(str(f))) and c["mtime"] == stats[f].st_mtime and c["size"] == stats[f].st_size)]
    can = avatar.FACES_BIN.exists() or bool(shutil.which("swiftc"))

    def look(f):
        page = avatar.faces(f)
        return f, [photo_faces.frac((x["x"], x["y"], x["x"] + x["w"], x["y"] + x["h"]), page["width"], page["height"]) for x in page["faces"]]
    if todo and can:
        FOUND.parent.mkdir(parents=True, exist_ok=True)
        first, *rest = todo
        done = [look(first)]  # первый — отдельно: он же, если надо, собирает программу распознавания
        with ThreadPoolExecutor(4) as pool:
            for i in range(0, len(rest) or 1, 40):  # пишем по частям: прервали — найденное не пропало
                for f, boxes in [*done, *pool.map(look, rest[i:i + 40])]:
                    cache[str(f)] = {"mtime": stats[f].st_mtime, "size": stats[f].st_size, "faces": boxes}
                done = []
                FOUND.write_text(json.dumps(cache, ensure_ascii=False))
    return {f: cache[str(f)]["faces"] if can or f not in todo else [] for f in files}


# ---------- что сказано в описи ----------

def column(row: dict | None, *starts: str) -> int | None:
    """Номер столбца описи, чей заголовок начинается с одного из слов."""
    return next((i for i, h in enumerate((row or {"header": []})["header"]) if h.strip().lower().startswith(starts)), None)


def cell(row: dict | None, *starts: str) -> str:
    i = column(row, *starts)
    text = row["cells"][i].strip() if row and i is not None and i < len(row["cells"]) else ""
    return "" if text in ("—", "-") else text


NAME = re.compile(r"[⟨«\"(]*[A-ZА-ЯЁ]")  # имя — с большой буквы; «снимок деда», «не прозвучало» — не имя
PATH = re.compile(r"`[^`]*[/.][^`]*`")  # «`папка/файл.jpg`» в подписи — для нас, не для родни


def plain(s: str) -> str:
    """Текст без ссылок и значков: [[Имя|подпись]] → подпись."""
    return re.sub(r"\s+", " ", re.sub(f"[{MARKS}]", "", LINK.sub(lambda m: m[2] or m[1], s))).strip(" ;,.")


def segments(who: str) -> list[dict]:
    """Столбец «Кто» → по записи на человека: «🟡 слева — вероятно, [[Имя]]; ❓ справа — возможно, Зося (карточки нет)».
    {"n": номер или None, "label": «слева», "links": [имена карточек], "name": имя словами, "doubt": не наверняка?, "text"}"""
    out = []
    for raw in re.split(rf";|(?=[{MARKS}])", who):
        raw = raw.strip()
        body = raw.strip(MARKS + " \ufe0f")
        if not body:
            continue
        num = NUMBER.match(body)
        rest = body[num.end():] if num else body
        if num and NOT_HIM.match(rest):
            continue
        links = [N(m[1].strip()) for m in LINK.finditer(rest)]
        label, dash, after = rest.partition(" — ") if not num else ("", "", rest)
        if not dash:
            label, after = "", rest
        name = re.sub(r"\s*\((?:карточки нет|со слов[^()]*)\)", "", plain(after))
        name = re.sub(r"^(?:вероятно|возможно|похоже)[,:]?\s*", "", name, flags=re.I).strip(" ,.?")
        out.append({"n": int(num[1]) if num else None, "label": plain(label), "links": links,
                    "name": "" if links or NOBODY.search(after) or not NAME.match(name) else name[:80], "doubt": bool(DOUBT.search(raw)), "text": body})
    return out


def basis_of(text: str, label: str, labels: list[str]) -> str:
    """Опора одного человека из общего столбца «На чём держится»: «слева: … справа: …»."""
    if not text or not label:
        return text if len(labels) < 2 else ""
    at = text.lower().find(label.lower() + ":")
    if at < 0:
        return ""
    rest = text[at + len(label) + 1:]
    ends = [i for x in labels if x and x != label and (i := rest.lower().find(x.lower() + ":")) >= 0]
    return rest[:min(ends)].strip(" ;") if ends else rest.strip(" ;")


# ---------- список ----------

def disk() -> dict[str, Path]:
    """Имя снимка → файл: оригиналы и обработанные копии (копия важнее)."""
    return {N(p.name): p for base in (paths.SOURCES, paths.PHOTOS_PROCESSED) if base.exists() for p in base.rglob("*")
            if p.suffix.lower() in IMG and "social_export" not in str(p)}


def is_paper(name: str, caption: str = "") -> bool:
    import avatar
    if avatar.GRAVE.search(name):
        return True
    return bool(PAPER.search(name) or PAPER.search(caption)) and not PORTRAIT.search(name)


def candidates(where: dict[str, Path], owners: dict[str, set[str]]) -> list[tuple[str, dict | None]]:
    """Снимки, о которых вообще есть смысл спрашивать: (файл, строка описи или None). Одна строка описи — один снимок: копия вместо
    оригинала, а из копий — те, что стоят в карточках."""
    import avatar
    by_row: dict[int, list[str]] = {}
    rows: dict[int, dict] = {}
    out: list[tuple[str, dict | None]] = []
    for name in sorted(where):
        path = where[name]
        family = path.is_relative_to(paths.FAMILY) or path.is_relative_to(paths.PHOTOS_PROCESSED)
        if not family and name not in owners or avatar.OUT_DIR in path.parents or path.is_relative_to(paths.FOUND):
            continue
        row = photo_info.row_for(name)
        if row and row["inv"].is_relative_to(paths.FOUND):
            row = None
        if row and column(row, "кто") is not None:
            by_row.setdefault(id(row), []).append(name)
            rows[id(row)] = row
        elif name in owners and not (avatar.DOC.search(name) and not avatar.DOC_PHOTO.search(name)):
            out.append((name, row))
    for k, names in by_row.items():
        best = [n for n in names if n in owners] or [n for n in names if where[n].is_relative_to(paths.PHOTOS_PROCESSED)] or names
        copies = [n for n in best if where[n].is_relative_to(paths.PHOTOS_PROCESSED)]
        out += [(n, rows[k]) for n in copies or best]
    return [(n, r) for n, r in sorted(out, key=lambda x: x[0])
            if not is_paper(n, cell(r, "что", "подпись")) and not REPEAT.search(cell(r, "кто"))]


def about(row: dict | None, entry: dict) -> tuple[dict[str, str], list[str]]:
    """→ ({"what", "when", "where"}, о чём из этого ещё спросить). Ответ родни (said в списке номеров) важнее записи в описи; столбец «Где и когда»
    один на двоих и стоит в when."""
    said, both = entry.get("said", {}), column(row, "где и когда", "когда и где")
    now = {"what": cell(row, "что", "подпись") or (photo_info.from_row(row)["caption"] if row else ""),
           "when": cell(row, *WHEN), "where": "" if both is not None else cell(row, "где")}
    if both is not None:
        now["when"] = cell(row, "где и когда", "когда и где")
    ask = []
    if row:
        ask += ["what"] if "what" not in said and re.search(f"[{MARKS[1:]}]", now["what"]) else []
        for k in ("when", "where"):
            text, other = now["when" if both is not None else k].split(BEFORE)[0], said.get("where" if k == "when" else "when")
            if both is not None and other and other in text:  # ответили только на половину столбца — о второй говорит прежняя запись
                text = text.partition(ALSO)[2]
            ask += [k] if k not in said and (not text or DOUBT.search(text)) else []
    for k, text in said.items():
        if k == "what" and text != LOST or not now[k] and (both is None or k == "when"):
            now[k] = text
    return {**now, "what": PATH.sub("…", now["what"])}, ask


# ---------- что из описи видит родня ----------
# Опись — рабочая тетрадь: рядом с описанием там «Подтвердил …», «Спросить …», ссылки на записи, чужие судьбы. Поэтому на сайт идёт не
# ячейка, а только то, что в ней узнано: дата — если вся часть фразы и есть дата, место — если оно есть среди карточек мест, подпись —
# первая часть фразы из столбца с описанием снимка. Не узнано — не показано. Столбцы «Кто», «На чём держится» и «Спросить» не идут вовсе.
CAPTIONS = {"что", "что на снимке", "что в кадре", "подпись", "кто / что"}  # «Подпись <чья> (дословно)» — слова дарителя, их не берём
_WHEN_WORDS = ("около|ок\\.|до|после|начало|середина|конец|перв(?:ая|ой)|втор(?:ая|ой)|половин[аы]|нов(?:ый|ого)|зим(?:а|ы|ой)|весн(?:а|ы|ой)|лет(?:о|а|ом)|"
               "осен(?:ь|и|ью)|январ[ья]|феврал[ья]|марта?|апрел[ья]|ма[йя]|июн[ья]|июл[ья]|августа?|сентябр[ья]|октябр[ья]|ноябр[ья]|декабр[ья]|\\d{1,2}")
DATE = re.compile(rf"(?:(?:{_WHEN_WORDS})\s+)*(?:\d{{1,2}}\.\d{{1,2}}\.)?(?:1[89]|20)\d\d(?:-[ех])?(?:\s?[–/-]\s?(?:\d{{4}}|\d{{2}})(?:-[ех])?)?(?:\s(?:год[аы]?|гг?\.))?", re.I)
_MAYBE = re.compile(r"^(?:вероятно|возможно|похоже|видимо)$", re.I)
_MARKUP = re.compile(r"\*{1,2}|_{2}")


def _bare(s: str) -> str:
    """Без скобок (в них — откуда известно) и без курсива со ссылкой на запись «(*А29, 05:00*)»."""
    while (cut := re.sub(r"\([^()]*\)", "", s)) != s:
        s = cut
    return re.sub(r"(?<!\*)\*(?!\*)[^*]+\*(?!\*)", "", s)


def _clauses(s: str) -> list[str]:
    return [x.strip(MARKS + " .\ufe0f") for x in re.split(rf"[;:]|\s—\s|(?=[{MARKS}])", s)]


def caption(row: dict | None) -> str:
    """Подпись снимка: первая часть фразы, до точки, скобки, тире или значка. Начинается с номера или кавычки — это чьи-то слова, не описание."""
    i = next((i for i, h in enumerate((row or {}).get("header") or []) if h.strip().lower() in CAPTIONS), None)
    if i is None or i >= len(row["cells"]):
        return ""
    text = re.sub(r"^[^\w«\"(`~]+", "", _MARKUP.sub("", plain(PATH.sub("", _bare(row["cells"][i])))))
    text = re.split(r"[;:✅✍⭐❌❓🟢🟡⚪…]|\s—\s|(?<!\bим)\.(?:\s|$)", text)[0].strip(" ,.")
    return "" if re.match(r"[\d«\"(`]", text) else text


def when_of(text: str) -> str:
    """Дата из ячейки: часть фразы, которая начинается с даты. «около 1965, если это Саша» → «около 1965?»."""
    for c in _clauses(_MARKUP.sub("", _bare(text.split(BEFORE)[0]))):
        head, _, rest = c.partition(",")
        if DATE.fullmatch(head.strip(" ?")):
            return head.strip(" ?") + ("?" if "?" in head or re.match(r"\s*если\b", rest) else "")
    return ""


@functools.cache
def _places() -> dict[str, str]:
    """Название места без знаков препинания → карточка: «брест садовая 5» → «Брест — Садовая, 5»."""
    return {_key(N(p.stem)): N(p.stem) for p in paths.PLACES.glob("*.md")}


def _key(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s).strip().lower()


def where_of(text: str) -> str:
    """Место из ячейки: ссылка на карточку места или её название в начале фразы → «[[Карточка]]», с «?», если сказано не наверняка."""
    names = _places()
    for raw in re.split(rf"(?=[{MARKS}])|;", _bare(text.split(BEFORE)[0])):
        links = {}
        hidden = LINK.sub(lambda m: links.setdefault(f"\x00{len(links)}\x00", N(m[1].strip())) and f"\x00{len(links) - 1}\x00", raw)
        c = next((x for x in _clauses(hidden) if x), "")
        parts = [x.strip() for x in c.split(",")]
        doubt = "?" if DOUBT.search(raw.split(":")[0]) else ""
        parts = parts[1:] if _MAYBE.match(parts[0]) else parts
        if parts and (m := re.match(r"(?:[^\W\d_]+\s){0,3}(\x00\d+\x00)", parts[0])) and _key(links[m[1]]) in names and not re.match(r"не\s", parts[0], re.I):
            return f"[[{names[_key(links[m[1]])]}]]{doubt}"
        for i in range(len(parts), 0, -1):
            if hit := names.get(_key(", ".join(parts[:i]))):
                return f"[[{hit}]]{doubt}"
    return ""


def shown(row: dict | None, entry: dict) -> dict[str, str]:
    """{"title", "when", "where"} для сайта. Ответ на прямой вопрос «что / когда / где», принятый владельцем (said), — важнее описи."""
    said, both = entry.get("said", {}), cell(row, "где и когда", "когда и где")
    return {"title": said.get("what") if said.get("what", LOST) != LOST else caption(row),
            "when": said.get("when") or when_of(both or cell(row, *WHEN)),
            "where": said.get("where") or where_of(both or cell(row, "где"))}


def people_on(entry: dict, regions: list[dict], segs: list[dict], ids: dict[str, str], owners: set[str], basis: str) -> tuple[list[dict], list[str]]:
    """→ (номера с тем, что о них известно, кого ещё предложить кнопками). status: known — узнан, guess — догадка, unknown, skip — случайный человек."""
    live = [p for p in entry["people"] if not p.get("drop")]
    labels = [s["label"] for s in segs]
    out, used = {}, set()

    def put(p, status, person=None, name="", why=""):
        if (person or name) in p.get("not", []):
            status, person, name, why = "unknown", None, "", ""
        out[p["n"]] = {"n": p["n"], "box": p["box"], "status": status, "person": person, "name": name, "basis": why}

    def of_seg(p, s, status):
        card = ids.get(s["links"][0]) if len(s["links"]) == 1 else None
        why = basis_of(basis, s["label"], labels) or s["text"]
        put(p, status if card or s["name"] else "unknown", card, "" if card else s["name"], why)

    named = {}
    for p in live:
        if r := next((r for r in regions if same_place(r["box"], p["box"])), None):
            named[p["n"]] = r["name"]
    for p in live:  # имя на лице: узнан, если опись не говорит «вероятно» именно о нём
        if name := named.get(p["n"]):
            s = next((s for s in segs if name in s["links"] and s["doubt"]), None)
            if s and not p.get("sure"):
                of_seg(p, {**s, "links": [name]}, "guess")
            else:
                put(p, "known", ids.get(name), "" if name in ids else name)
            used.add(name)
    for p in live:
        if p.get("skip") and p["n"] not in out:
            put(p, "skip")
    for s in segs:
        p = next((p for p in live if p["n"] == s["n"]), None)
        if p and p["n"] not in out:
            of_seg(p, s, "guess" if s["doubt"] else "known")
            used.update(s["links"])
    left = [p for p in live if p["n"] not in out]
    rest = [s for s in segs if s["n"] is None and not (s["links"] and used.issuperset(s["links"]))]
    rest = [s for s in rest if s["links"] or s["name"] or s["doubt"] or NOBODY.search(s["text"])]  # просто замечание не мешает: снимок стоит в карточке
    if left and len(left) == len(rest) and all(len(s["links"]) < 2 for s in rest):
        for p, s in zip(sorted(left, key=lambda p: p["box"][0] + p["box"][2]), rest):
            of_seg(p, s, "guess" if s["doubt"] or len(rest) > 1 else "known")  # порядок слева направо — тоже догадка
            used.update(s["links"])
    others = [ids[x] for s in segs for x in s["links"] if x in ids and x not in used]
    others += [ids[x] for x in sorted(owners) if x in ids and x not in used]
    others = list(dict.fromkeys(others))
    left = [p for p in live if p["n"] not in out]
    if len(left) == 1 and len(others) == 1 and not rest:
        put(left[0], "known" if len(live) == 1 else "guess", others[0])
        others = []
    for p in left:
        if p["n"] not in out:
            put(p, "unknown")
    return [out[p["n"]] for p in sorted(live, key=lambda p: p["n"])], others


def collect(where: dict[str, Path], owners: dict[str, set[str]], ids: dict[str, str], detect: bool = True) -> list[dict]:
    """Снимки для страницы. where — имя → файл, owners — снимок → карточки, у кого он в media, ids — карточка → cr_id. detect — искать лица и
    выдавать номера; без него (проверки на GitHub: там вместо фото пустышки) — только то, что уже в списке номеров.
    Разобранные — тоже здесь, state = done: те, что стоят в карточках или раньше были на странице."""
    reg = load()
    todo = candidates(where, owners)
    files = [where[n] for n, _ in todo]
    jpg = [f for f in files if f.suffix.lower() in (".jpg", ".jpeg")]
    regions = photo_faces.read(jpg) if detect and shutil.which("exiftool") else {}
    faces = find_faces(files) if detect else {}
    known_files = {x for e in reg.values() for x in (e["file"], *e.get("was", []))}
    out = []
    for name, row in todo:
        if not detect and name not in known_files:
            continue
        f, tagged = where[name], regions.get(where[name], [])
        pid, entry = entry_of(reg, name)
        if detect:
            number(entry, [r["box"] for r in tagged] + faces[f])
        segs = segments(cell(row, "кто"))
        people, others = people_on(entry, tagged, segs, ids, owners.get(name, set()), cell(row, "на чём"))
        sure = {p["person"] for p in people if p["status"] == "known"} | {None}
        doubt = any(s["doubt"] and not (s["links"] and all(ids.get(x) in sure for x in s["links"])) for s in segs)
        if doubt and people and all(p["status"] in ("known", "skip") for p in people):
            doubt = False  # все лица уже названы, а запись «вероятно» осталась в описи как история
        faceless = any(p["status"] == "unknown" for p in people)
        # «слева [[А]], справа [[Б]]», обе записи твёрдые: номера розданы по порядку, но спрашивать тут нечего
        guess = any(p["status"] == "guess" for p in people) and (doubt or not segs)
        text, ask = about(row, entry)
        done = not (doubt or faceless or guess or ask)
        if done and name not in known_files:
            reg.pop(pid, None)  # не спрашивали — номера не храним
            if not owners.get(name):
                continue
        out.append({"id": pid, "file": name, "path": f, "title": text["what"], "collection": row["collection"] if row else "",
                    "who": cell(row, "кто"), "when": text["when"], "where": text["where"], "question": "" if done else cell(row, "спросить", "вопрос"), "ask": ask, "people": people, "others": others,
                    "year": photo_info.year(name), "shown": shown(row, entry),
                    "state": "done" if done else "todo" if faceless or (doubt and not people) else "guess" if doubt or guess else "place"})
    if detect:
        save(reg)
    return sorted(out, key=lambda x: ({"todo": 0, "guess": 0, "place": 1, "done": 2}[x["state"]], x["file"]))


# ---------- команды ----------

def cmd_list() -> None:
    photos = [x for x in collect(disk(), photo_faces.media_of_people(), photo_faces.cards()) if x["state"] != "done"]
    names = {v: k for k, v in photo_faces.cards().items()}
    for x in photos:
        print(f"{x['id']}  {x['file']}  [{ {'todo': 'не все узнаны', 'guess': 'есть догадка', 'place': 'когда и где'}[x['state']]}]")
        for p in x["people"]:
            print(f"   {p['n']}: {names.get(p['person']) or p['name'] or '—'}" + {"known": "", "guess": " ?", "unknown": "", "skip": " случайный человек"}[p["status"]])
    print(f"\nснимков: {len(photos)}, номеров: {sum(len(x['people']) for x in photos)}")


def resolve(reg: dict[str, dict], key: str) -> str:
    pid = key if key in reg else next((i for i, e in reg.items() if N(key) == e["file"] or N(key) in e.get("was", [])), None)
    if not pid:
        raise SystemExit(f"нет такого снимка в списке номеров: {key} (rodo photo-who list)")
    return pid


def cmd_show(key: str) -> None:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    reg = load()
    pid = resolve(reg, key)
    src = disk().get(reg[pid]["file"])
    if not src:
        raise SystemExit(f"нет файла: {reg[pid]['file']}")
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    d, font = ImageDraw.Draw(im), ImageFont.load_default(size=max(18, im.width // 40))
    for p in reg[pid]["people"]:
        x0, y0, x1, y1 = (v * s for v, s in zip(p["box"], (im.width, im.height) * 2))
        d.rectangle((x0, y0, x1, y1), outline=(255, 40, 40), width=max(2, im.width // 400))
        d.text((x0, max(0, y0 - font.size - 4)), str(p["n"]), fill=(255, 40, 40), font=font)
    im.thumbnail((1600, 1600))
    photo_faces.CACHE.mkdir(parents=True, exist_ok=True)
    out = photo_faces.CACHE / f"who_{pid}.jpg"
    im.save(out, "JPEG", quality=85)
    print(out)


def cmd_flag(key: str, n: int, flag: str) -> None:
    reg = load()
    p = next((p for p in reg[resolve(reg, key)]["people"] if p["n"] == n), None)
    if not p:
        raise SystemExit(f"на снимке {key} нет номера {n}")
    p[flag] = True
    save(reg)
    print(f"{key}: номер {n} — " + ("не человек, на странице его больше нет" if flag == "drop" else "случайный человек, о нём больше не спрашиваем"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("show").add_argument("photo")
    for cmd in ("drop", "skip"):
        d = sub.add_parser(cmd)
        d.add_argument("photo")
        d.add_argument("n", type=int)
    a = ap.parse_args()
    if a.cmd == "list":
        cmd_list()
    elif a.cmd == "show":
        cmd_show(a.photo)
    else:
        cmd_flag(a.photo, a.n, a.cmd)


if __name__ == "__main__":
    sys.exit(main())
