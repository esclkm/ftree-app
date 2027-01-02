#!/usr/bin/env python3
"""«Кто на фото?» — снимки, где не все люди узнаны, и постоянные номера людей на них.

Что даёт. Страница сайта /<язык>/who показывает снимок с номерами и спрашивает родню, кто под каким номером
(web/src/app/pages/Who.tsx). Ответ приходит заметкой с сайта — issue в репозитории дерева; его читает photo_answers.py.
Список собирает выгрузка сайта (site_export.py) из того, что уже есть: описи 00_ОПИСЬ*.md (photo_info.py), имена на
лицах внутри jpg (photo_faces.py) и лица, которые нашло распознавание macOS (faces.swift).

Снимок остаётся в списке, пока не ясно всё — кто, что, когда и где:
  - в описи о людях, времени или месте сказано не наверняка: значок 🟡 ❓ ⚪, «вероятно», «возможно», «не узнан»; у подписи — значок;
  - или «когда» и «где» в строке описи пусты (у снимка без строки описи о них не спрашиваем: ждём только имён);
  - или на снимке есть лицо, о котором ничего не известно;
  - или в столбце «Спросить…» есть вопрос («Чья комната?»), пока его не уберут или не зачеркнут.
Все люди узнаны (или людей нет), а остались «когда», «где» или вопрос описи, — state = place: такие «Кто на фото?» показывает отдельным отбором, а галерея —
вместе с разобранными.
Ясно всё — следующая сборка переносит снимок в «Хронику → Семейные снимки» (state = done). «Случайный человек» (skip) и «уже не узнать»
(LOST) — тоже ответы: из-за прохожего или забытого года снимок не ждёт вечно.
Один кадр — один снимок. Оригинал и копия из одной строки описи, пара, о которой решили «один кадр» (rodo photo-same decide), одинаковые
файлы, реставрация и раскраска рядом с оригиналом — на странице стоит один: сведённый из двух, иначе копия из
карточек, иначе тот, что выбрали (twins). Вырезка одного лица общий снимок не заменяет. Номер
спрятанного остаётся в списке с пометкой same — его адрес ведёт на оставшийся.
Документы, могилы, повторы («как на № 13»), строки с пометкой «ФАЙЛ БИТЫЙ» и снимки не из семьи (1_sources/found, others_trees) — нет.

Кто под номером — по порядку: имя на лице в самом jpg (узнан) → запись описи с номером «3 — [[Имя]]» → записи описи
по порядку слева направо, если их столько же, сколько лиц без имени (догадка; «[[А]], [[Б]]» — две записи). Не сошлось — номер без догадки, а люди из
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
import hashlib
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import _photo_dates
import _photo_decided as decided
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
BROKEN = re.compile(r"файл\s+битый", re.I)
SOLVED = re.compile(r"~~.*?~~|.*✅.*")   # вопрос, на который уже ответили
REPEAT = re.compile(r"^\W*как на (?:№|снимк|\d)", re.I)
WHEN = ("когда", "год", "дата", "датировка")
LINK = re.compile(r"\[\[([^\]|\\]+)(?:\\?\|([^\]]*))?\]\]")
LISTED = re.compile(rf"(?:{LINK.pattern}\s*(?:,|и\s|$|(?=\())\s*){{2,}}(?:\([^()]*\))?$")  # одни имена: «[[А]], [[Б]] и [[В]] (со слов …)»
NUMBER = re.compile(r"^(?:№\s*)?(\d{1,3})\s*[—–:]\s+")
# документ, а не люди: паспорт, метрика, прописка. «Фото на документ» — люди.
PAPER = re.compile(r"паспорт|свидетельств|аттестат|удостоверен|диплом|трудов\w*[- ]книж|военн\w*[- ]билет|cédula|cedula|\bdni\b|"
                   r"прописк|домов\w*[- ]книг|справк|(?<!б)анкет", re.I)   # «банкет» — не анкета
# тот же кадр, но обработанный — по словам в имени файла; откуда снимок взят, у оригинала и обработки пишут по-разному
VERSION = re.compile(r"[_-](?:было-стало|реставрация|раскраска(?:-ИИ)?|сведено-из-[^_]+)(?=[_.(]|$)", re.I)
CUTOUT = re.compile(r"_портрет_из-", re.I)  # одно лицо, вырезанное из общего снимка
ORIGIN = re.compile(r"_(?:присылка|архив)-.*$", re.I)
PORTRAIT = re.compile(r"фото[- ](?:на|из|с|для)[- ]", re.I)


# ---------- номера ----------

def load() -> dict[str, dict]:
    """Номер снимка → {"file", "was"?, "people": [{"n", "box", "not"?, "sure"?, "drop"?}]}. was — прежние имена файла; box — лицо в
    долях [x0, y0, x1, y1]; not — кого здесь точно нет (cr_id или имя словами); sure — подтвердили ответом с сайта; drop — не человек.
    same у снимка — номер того, под которым теперь показан этот кадр."""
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
    {"n": номер или None, "label": «слева», "links": [имена карточек], "name": имя словами, "doubt": не наверняка?, "text"}
    Одни имена через запятую — тоже по записи на каждого, с пометкой listed: кто из них где, не сказано."""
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
        if not num and LISTED.match(body):
            out += [{"n": None, "label": "", "links": [x], "name": "", "doubt": bool(DOUBT.search(raw)), "listed": True, "text": body} for x in links]
            continue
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
    """Снимки, о которых вообще есть смысл спрашивать: (файл, строка описи или None). Оригинал и его копии здесь ещё
    все вместе: какой из них показать, решает twins."""
    import avatar
    out: list[tuple[str, dict | None]] = []
    for name in sorted(where):
        path = where[name]
        family = path.is_relative_to(paths.FAMILY) or path.is_relative_to(paths.PHOTOS_PROCESSED)
        if not family and name not in owners or avatar.OUT_DIR in path.parents or path.is_relative_to(paths.FOUND):
            continue
        row = photo_info.row_for(name)
        if row and row["inv"].is_relative_to(paths.FOUND):
            row = None
        if row and column(row, "кто") is not None or name in owners and not (avatar.DOC.search(name) and not avatar.DOC_PHOTO.search(name)):
            out.append((name, row))
    return [(n, r) for n, r in out
            if not is_paper(n, cell(r, "что", "подпись")) and not REPEAT.search(cell(r, "кто")) and not (r and BROKEN.search(" ".join(r["cells"])))]


def twins(todo: list[tuple[str, dict | None]], where: dict[str, Path], owners: dict[str, set[str]]) -> dict[str, str]:
    """Спрятанный снимок → тот, что показан вместо него: на обоих один кадр. Что считается одним кадром — в шапке файла."""
    up = {n: n for n, _ in todo}

    def top(n):
        while up[n] != n:
            n = up[n]
        return n

    def join(names):
        for n in names[1:]:
            up[top(n)] = top(names[0])

    same: dict[object, list[str]] = {}
    for n, r in todo:
        if r:
            same.setdefault(id(r), []).append(n)
        same.setdefault(key := decided.key(where[n]), []).append(n)
        same.setdefault(("файл", paths.rel(where[n])), []).append(n)
        up.setdefault(key, key)
        join([n, key])
    for names in same.values():
        join(names)
    chosen, merged = set(), set()
    for (a, b), (answer, file, *_) in decided.load().items():
        if answer == decided.DIFFERENT:
            continue
        result = same.get(("файл", N(file)), [])
        (merged if answer == decided.MERGED else chosen).update(result)
        join([k for k in (a, b) if k in up] + result)
    bases: dict[str, tuple[list[str], list[str]]] = {}
    for n, _ in todo:
        stem = Path(n).stem
        bases.setdefault(ORIGIN.sub("", VERSION.sub("", stem)), ([], []))[bool(VERSION.search(stem))].append(n)
    for plain_, made in bases.values():
        if made and len(plain_) < 2:  # оригиналов с таким именем два — чей это вариант, не сказать
            join(made + plain_)
    groups: dict[str, list[str]] = {}
    for n, _ in todo:
        groups.setdefault(top(n), []).append(n)
    out = {}
    made = {n for n, _ in todo if where[n].is_relative_to(paths.PHOTOS_PROCESSED)}
    whole = {n for n, _ in todo if "было-стало" not in n and not CUTOUT.search(n)}  # «было — стало» — два лица на человека
    for names in groups.values():
        copy = any(n in made and n in owners and n in whole for n in names)  # выбирали часто между оригиналами, а подписаны лица на копии
        best = max(names, key=lambda n: (n in merged, not CUTOUT.search(n), n in chosen and (n in made or not copy), n in owners, n in whole,
                                         n in made, bool(VERSION.search(n)), len(owners.get(n, ()))))
        out |= {n: best for n in names if n != best}
    return out


def shown_as(reg: dict[str, dict], pid: str) -> str:
    """Номер, под которым кадр показан сейчас."""
    seen = {pid}
    while (to := reg[pid].get("same")) in reg and to not in seen:
        seen.add(pid := to)
    return pid


def joined(row: dict | None, entry: dict) -> bool:
    """«Где и когда» — один заполненный столбец: на странице это одно поле, и правят его целиком. Ответ на него — said.when, а said.where пусто."""
    return bool(cell(row, "где и когда", "когда и где")) and (not {"when", "where"} & entry.get("said", {}).keys() or entry["said"].get("where") == "")


def about(row: dict | None, entry: dict) -> tuple[dict[str, str], list[str]]:
    """→ ({"what", "when", "where"}, о чём из этого ещё спросить). Ответ родни (said в списке номеров) заменяет запись в описи; в ответе
    остался значок или «вероятно» — спрашиваем дальше. Столбец «Где и когда»
    один на двоих и стоит в when."""
    said, both = entry.get("said", {}), column(row, "где и когда", "когда и где")
    now = {"what": cell(row, "что", "подпись") or (photo_info.from_row(row)["caption"] if row else ""),
           "when": cell(row, *WHEN), "where": "" if both is not None else cell(row, "где")}
    if both is not None:
        now["when"] = cell(row, "где и когда", "когда и где")
    ask = []
    if row:
        ask += ["what"] if re.search(f"[{MARKS[1:]}]", said.get("what", now["what"])) else []
        for k in ("when",) if joined(row, entry) else ("when", "where"):
            text, other = now["when" if both is not None else k].split(BEFORE)[0], said.get("where" if k == "when" else "when")
            if both is not None and other and other in text:  # ответили только на половину столбца — о второй говорит прежняя запись
                text = text.partition(ALSO)[2]
            ask += [k] if DOUBT.search(said[k] if k in said else text or "?") else []
    if both is not None and said.get("where"):  # «где» ответили отдельно — в «когда» остаётся прежняя запись
        now["when"] = now["when"].partition(ALSO)[2] or now["when"]
    now |= {k: text for k, text in said.items() if k != "what" or text != LOST}
    return {**now, "what": PATH.sub("…", now["what"])}, ask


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
        why = "" if s.get("listed") else basis_of(basis, s["label"], labels) or s["text"]  # одни имена — не довод, они и так на странице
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
            of_seg(p, s, "guess" if s["doubt"] or s.get("listed") or len(rest) > 1 else "known")  # порядок слева направо — тоже догадка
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
    at = {x: i for i, e in reg.items() for x in (e["file"], *e.get("was", []))}  # имя файла → выданный номер
    if detect:
        hidden = twins(todo, where, owners)
    else:  # вместо фото пустышки: что один кадр, уже записано в списке номеров
        hidden = {n: reg[shown_as(reg, at[n])]["file"] for n, _ in todo if n in at and shown_as(reg, at[n]) != at[n]}
    rows = dict(todo)
    groups: dict[str, list[str]] = {}
    for n, best in hidden.items():
        groups.setdefault(best, []).append(n)
    todo = [(n, r or next((rows[x] for x in groups.get(n, []) if rows[x]), None)) for n, r in todo if n not in hidden]
    files = [where[n] for n, _ in todo]
    jpg = [f for f in files if f.suffix.lower() in (".jpg", ".jpeg")]
    regions = photo_faces.read(jpg) if detect and shutil.which("exiftool") else {}
    faces = find_faces(files) if detect else {}
    out = []
    for name, row in todo:
        others_of = groups.get(name, [])
        whose = set().union(*(owners.get(n, set()) for n in (name, *others_of)))
        known = any(n in at for n in (name, *others_of))
        if not detect and not known:
            continue
        f, tagged = where[name], regions.get(where[name], [])
        pid, entry = entry_of(reg, name)
        if detect:
            number(entry, [r["box"] for r in tagged] + faces[f])
            entry.pop("same", None)
            for x in (reg[at[n]] for n in others_of if n in at):
                x["same"] = pid
                if said := {**x.get("said", {}), **entry.get("said", {})}:  # ответ «когда» и «где» — о кадре, а не о файле
                    entry["said"] = said
        segs = segments(cell(row, "кто"))
        people, others = people_on(entry, tagged, segs, ids, whose, cell(row, "на чём"))
        sure = {p["person"] for p in people if p["status"] == "known"} | {None}
        doubt = any(s["doubt"] and not (s["links"] and all(ids.get(x) in sure for x in s["links"])) for s in segs)
        if doubt and people and all(p["status"] in ("known", "skip") for p in people):
            doubt = False  # все лица уже названы, а запись «вероятно» осталась в описи как история
        faceless = any(p["status"] == "unknown" for p in people)
        # «слева — [[А]]; справа — [[Б]]», обе записи твёрдые: номера розданы по порядку, но спрашивать тут нечего; одни имена через запятую — есть что
        guess = any(p["status"] == "guess" for p in people) and (doubt or not segs or any(s.get("listed") for s in segs))
        text, ask = about(row, entry)
        question = cell(row, "спросить", "вопрос")
        question = question if SOLVED.sub("", question).strip(" ;,.") else ""
        done = not (doubt or faceless or guess or ask or question)
        if done and not known:
            reg.pop(pid, None)  # не спрашивали — номера не храним
            if not whose:
                continue
        out.append({"id": pid, "file": name, "path": f, "twins": others_of, "title": text["what"], "collection": row["collection"] if row else "",
                    "who": cell(row, "кто"), "when": text["when"], "where": text["where"], "question": question, "ask": ask, "both": joined(row, entry), "people": people, "others": others,
                    "year": _photo_dates.year(name),
                    "state": "done" if done else "todo" if faceless or (doubt and not people) else "guess" if doubt or guess else "place"})
    if detect:
        save(reg)
    old: dict[str, list[str]] = {}
    for i in reg:
        if (to := shown_as(reg, i)) != i:
            old.setdefault(to, []).append(i)
    out = [{**x, "old": sorted(old.get(x["id"], []))} for x in out]
    return sorted(out, key=lambda x: ({"todo": 0, "guess": 0, "place": 1, "done": 2}[x["state"]], x["file"]))


# ---------- команды ----------

def cmd_list() -> None:
    photos = [x for x in collect(disk(), photo_faces.media_of_people(), photo_faces.cards()) if x["state"] != "done"]
    names = {v: k for k, v in photo_faces.cards().items()}
    for x in photos:
        print(f"{x['id']}  {x['file']}  [{ {'todo': 'не все узнаны', 'guess': 'есть догадка', 'place': 'когда и где'}[x['state']]}]")
        for n in x["twins"]:
            print(f"   тот же кадр: {n}")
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
