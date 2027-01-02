#!/usr/bin/env python3
"""Какие снимки должны стоять рядом: одна съёмка, одно событие, один период. Снимки разные — здесь ничего не удаляют.

  rodo photo-groups suggest [--new <снимки>] [--same <новый>=<прежний> …] [--write] [--no-scene] [--json ФАЙЛ]
      найти такие снимки и показать; --new — только группы, куда входит хотя бы один из этих снимков;
      --same — новый снимок повторяет прежний (так сказал photo-same): встаёт в его группы, ничего не ищем;
      --write — записать в файл групп: уверенное сразу (decision = "сама"), остальное — вопросом (decision = "?");
      --json — предложенное ещё и сюда, для программ (так зовёт photo_watch.py);
      --no-scene — не сличать обстановку на кадрах (быстрее, и не нужен OpenCV)
  rodo photo-groups check          файл групп: все снимки нашлись, никто не попал в две группы одного уровня
  rodo photo-groups list           что в файле
  rodo photo-groups sheet <папка>  лист миниатюр на каждую группу; с --questions — один лист со всеми вопросами, которых
      ещё не показывали: показанный помечается (shown), второй раз на лист не попадает

Файл — 3_research/tree/photo_groups.toml, решения владельца дерева — там же, словом в decision:
  "да" — решил человек; "сама" — поставила программа, человек не смотрел; "?" — вопрос, на порядок не влияет;
  "нет" — это разное: группы нет, и эти снимки вместе больше не предлагаются.
Уровни (level): "съёмка" — то же место, одежда, свет; "событие" — та же свадьба, тот же праздник; "период" — только для
снимков без года (тот же возраст): где год известен, рядом ставит сам год.

На что смотрит suggest: слова описи («другой кадр», «та же свадьба», «та же одежда» — и на какой снимок они указывают),
одинаковая неподвижная обстановка на двух кадрах, год, люди, соседние номера одной присылки. Один только год или одни
и те же люди группы не дают; снимки с далёкими годами вместе не ставятся, даже если праздник один и тот же.

Со всем архивом не сличаем: обстановку сравниваем не больше чем с десятью самыми похожими по описи снимками (candidates).
На это есть предел времени (LIMIT); не успели или не с чем сравнить — «не определено», и это не ошибка.
"""
from __future__ import annotations

import argparse
import datetime
import functools
import json
import re
import subprocess
import sys
import time
import tomllib
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _photo_dates  # noqa: E402
import paths  # noqa: E402
import photo_info  # noqa: E402

FILE = paths.TREE / "photo_groups.toml"
LEVELS = ["съёмка", "событие", "период"]        # от сильного к слабому
USED, DECISIONS = ("да", "сама"), ("да", "сама", "?", "нет")
IMG = (".jpg", ".jpeg", ".png", ".webp", ".heic")
HEAD = """# Снимки, которые должны стоять рядом (rodo photo-groups). Порядок в photos — порядок показа.
# decision: "да" — решил человек; "сама" — поставила программа; "?" — вопрос, на сайт не влияет; "нет" — это разное, не предлагать.
# sure — уверенность (высокая, средняя, низкая), why — на чём держится.
"""


def N(s) -> str:
    return unicodedata.normalize("NFC", str(s))


# ---------- один снимок — много имён ----------

FILE_COL = ("файл", "оригинал", "обрезанн", "копи", "кадр")


@functools.cache
def key(name: str):
    """По чему снимок узнаётся: у исходника и обработанной копии имена разные, а строка описи присылки — одна.
    Нет такой строки — само имя."""
    name = N(Path(name).name)
    r = own_row(name)
    if not r or r["header"][0].strip() not in ("№", "#") or not re.match(r"\d{4}-\d{2}-\d{2}", r["inv"].parent.name):
        return name
    return str(r["inv"]), r["section"], r["cells"][0]


def own_row(name: str) -> dict | None:
    """Строка описи об этом снимке. Имя, лишь упомянутое в тексте чужой строки («как на снимке X.jpg»), — не она."""
    name = N(Path(name).name)
    r = photo_info.row_for(name)
    named = r and any(name in N(c) for h, c in zip(r["header"], r["cells"]) if h.strip().lower().startswith(FILE_COL))
    return r if named or photo_info.PRESYLKA.search(Path(name).stem) else None


# ---------- файл групп ----------

def load(file: Path | None = None) -> list[dict]:
    file = file or FILE
    if not file.exists():
        return []
    out = tomllib.loads(file.read_text(encoding="utf-8")).get("group", [])
    for g in out:
        if g.get("level") not in LEVELS or g.get("decision", "сама") not in DECISIONS or not g.get("photos"):
            sys.exit(f"{file.name}: группа «{g.get('title', '?')}»: нужны level ({', '.join(LEVELS)}), photos и "
                     f"decision ({', '.join(DECISIONS)})")
        g["photos"] = [N(x) for x in g["photos"]]
        g.setdefault("decision", "сама")
    return out


@functools.cache
def current() -> list[dict]:
    """Файл групп для сборки сайта: читаем один раз."""
    return load()


def group_year(g: dict) -> int | None:
    """Год, на котором группа стоит: из when, иначе самый ранний записанный год её снимков, иначе — оценка."""
    if m := re.search(r"\d{4}", str(g.get("when", ""))):
        return int(m[0])
    return min((y for x in g["photos"] if (y := photo_info.year(x))), default=None) or min((y for x in g["photos"] if (y := _photo_dates.year(x))), default=None)


# ---------- порядок на сайте ----------

def arrange(items: list, name=lambda x: x, year=lambda x: _photo_dates.year(x), groups: list[dict] | None = None) -> list:
    """Те же items по году, члены группы — подряд, на месте года группы; без года и без группы — в конце. Съёмка внутри
    события остаётся целой. Год самого снимка не меняется: он только встаёт к своим."""
    groups = [g for g in (current() if groups is None else groups) if g["decision"] in USED]
    of = {i: name(x) for i, x in enumerate(items)}
    block = {i: {"at": [i], "year": year(x)} for i, x in enumerate(items)}
    keys = {key(n): [] for n in of.values()} if groups else {}
    for i, n in of.items() if groups else ():
        keys[key(n)].append(i)
    for g in sorted(groups, key=lambda g: LEVELS.index(g["level"])):       # сильные раньше: событие соберёт готовые съёмки
        mine = [i for k in dict.fromkeys(key(x) for x in g["photos"]) for i in keys.get(k, [])]
        blocks = list({id(block[i]): block[i] for i in mine}.values())
        if not blocks or len(mine) == 1 and blocks[0]["year"] is not None:      # соседей на этой странице нет — по своему году
            continue
        y = group_year(g)
        one = {"at": [i for b in blocks for i in b["at"]],
               "year": y if y is not None else min((b["year"] for b in blocks if b["year"] is not None), default=None)}
        for i in one["at"]:
            block[i] = one
    rows = sorted({id(b): b for b in block.values()}.values(), key=lambda b: (b["year"] is None, b["year"] or 0, min(b["at"])))
    return [items[i] for b in rows for i in b["at"]]


# ---------- что известно о снимках ----------

NOT_PHOTO = re.compile(r"паспорт|свидетельств|удостоверен|билет|cedula|документ|письмо|карта_|план-|газет|звязда|статья|chat_|обложка"
                       r"|скриншот|домовая|было-стало|реконструкция", re.I)


def album() -> dict:
    """Семейные снимки: {ключ: {"name", "path", "year", "rough", "people", "row", "on_site"}}. Имя — то, что в карточке."""
    import avatar
    import photo_faces
    of_people = photo_faces.media_of_people()
    on_site = set(of_people)
    for card in (paths.TREE / "places").glob("*.md"):
        on_site |= set(avatar.links(avatar.front(card)[0], "media"))
    where = avatar.media_paths()
    files = [p for base in (paths.FAMILY / "messages", paths.PHOTOS_FAMILY) if base.exists() for p in sorted(base.rglob("*"))]
    files = [where[n] for n in sorted(on_site) if n in where and paths.OTHERS_TREES not in where[n].parents
             and paths.FOUND not in where[n].parents] + files
    out: dict = {}
    for p in files:
        name = N(p.name)
        if p.suffix.lower() not in IMG or NOT_PHOTO.search(name) or NOT_PHOTO.search(p.parent.name) or not p.exists():
            continue
        x = out.setdefault(key(name), {"name": name, "path": p, "people": set(), "row": own_row(name),
                                    "on_site": name in on_site})
        x["people"] |= of_people.get(name, set())
    for x in out.values():
        inf = photo_info.info(x["name"])
        x["year"] = photo_info.year(x["name"], inf)
        x["rough"] = photo_info.year_is_rough(x["name"], x["year"], inf)
        x["people"] |= {N(m) for c in (x["row"] or {}).get("cells", []) for m in re.findall(r"\[\[([^\]|\\]+)", c)} & _cards()
    return out


@functools.cache
def _cards() -> set[str]:
    return {N(p.stem) for p in paths.PEOPLE.glob("*.md")}


def far(a: dict, b: dict) -> bool:
    """Годы спорят: Новый год 1985 и Новый год 1991 — разные события. Точные годы — не дальше соседнего (праздник бывает
    с декабря на январь), примерные — не дальше четырёх лет."""
    if not a["year"] or not b["year"]:
        return False
    return abs(a["year"] - b["year"]) > (4 if a["rough"] or b["rough"] else 1)


# ---------- слова описи ----------

DOUBT = r"(?:вероятно|возможно|похож|видимо|кажется|может быть)"
# «та же карточка снята второй раз» и «тот же негатив» — повтор, а не соседи: это дело поиска одинаковых фото
# (что написано, уровень, уверенно ли) — первое подошедшее в куске фразы
WORDS = [(re.compile(r"(?:другой|второй|соседний) кадр|той же съ[её]мк|та же съ[её]мка", re.I), "съёмка", True),
         (re.compile(r"(?:та|той) же свадьб|тот же (?:праздник|вечер|банкет|юбилей|день)|один день|одного дня|то же застолье", re.I), "событие", True),
         (re.compile(r"(?:та|той|тех|те|тот|том) же (?:\S+ )?(?:одежд|кофт|плать|костюм|рубаш|гост)", re.I), "съёмка", False),
         (re.compile(r"(?:та|той|том|тот|то) же (?:\S+ )?(?:двор|дом|комнат|угол|угл|диван|скамь|забор|стол|мест|стен)", re.I), "событие", False)]
REF = re.compile(r"(?:присылка-(\d{4}-\d{2}-\d{2})-)?(?:([^\W\d_]{4,})-|(?<=\d-)|(?<=[\s№(])-?)(\d{1,2})(?:\s?[–…-]\s?(\d{1,2}))?(?![\d.:])")
MARK = re.compile(r"(?:№|снимк\w*|на|с|и|,)\s*$", re.I)      # перед голым числом: «№ 20», «на снимке 8», «как на 26», «28 и 30»


def _batch(r: dict) -> str:
    return r["inv"].parent.name[:10]


def refs(text: str, r: dict) -> list[dict]:
    """Строки описи, на которые указывает кусок текста: «№ 20», «архив-37 и -36», «26…30», «присылка-2026-11-28-места-16»."""
    out, date, kind = [], None, None
    for end in re.findall(r"`(-\d+)`", text):      # опись без номеров: «тот же вечер, что и `-02`» — файл, что кончается на -02
        hits = [x for x in photo_info.rows() if x["inv"] == r["inv"] and re.search(rf"{end}\.\w+`", x["cells"][0])]
        out += hits if len(hits) == 1 else []
    text = re.sub(r"`[^`]*`", " ", text)
    for m in REF.finditer(text):
        d, k, a, b = m[1], m[2], int(m[3]), m[4]
        if k is None and d is None and not text[m.start()] == "-" and not MARK.search(text[:m.start()]):
            continue
        if d or k:
            date, kind = d or (date if k and date else None), k
        elif text[m.start()] != "-":
            date = kind = None
        for n in range(a, int(b) + 1 if b and a < int(b) < a + 15 else a + 1):
            hits = [x for x in photo_info.rows() if x["header"][0].strip() in ("№", "#") and (c := re.match(r"\d+", x["cells"][0])) and int(c[0]) == n]
            if date or kind:
                hits = [x for x in hits if (not date or _batch(x) == date) and (not kind or kind.lower()[:4] in x["section"].lower())]
            else:   # голый номер — та же опись; если номера в разделах повторяются — тот же раздел
                hits = [x for x in hits if x["inv"] == r["inv"]]
                hits = [x for x in hits if x["section"] == r["section"]] or hits
            if len(hits) == 1:
                out += hits
    return out


def said(r: dict) -> list[tuple[dict, str, bool, str]]:
    """Что строка описи говорит о соседстве: [(другая строка, уровень, уверенно, слова описи)]."""
    out = []
    rows = photo_info.rows()
    for h, cell in zip(r["header"], r["cells"]):
        if h.strip().lower().startswith("спросить"):
            continue
        before: list[dict] = []
        for part in re.split(r"[;.](?=\s|$)|(?<=\))\s", re.sub(r"\[\[[^\]|]*\\?\|([^\]]*)\]\]", r"\1", cell)):
            hit = next(((rx, lv, sure, m) for rx, lv, sure in WORDS if (m := rx.search(part))), None)
            last, before = before, refs(part, r) or before
            if not hit:
                continue
            _, level, sure, m = hit
            sure = sure and not re.search(DOUBT, part[:m.start()], re.I)
            to = refs(part[m.start():], r) or refs(part, r) or (last if level == "съёмка" and sure else [])
            if not to:    # «другой кадр» без номера: на какой — сказано раньше в той же клетке, в соседней колонке («как на 26»)
                to = [x for c in r["cells"] if re.match(r"\W*как на", c, re.I) for x in refs(c, r)][:1]
            # «Тот же диван» с самого начала подписи — о строке выше; так догадываемся, поэтому не уверенно
            if not to and part.strip().startswith(m[0]) and cell.startswith(part) and (i := rows.index(r)) and rows[i - 1]["inv"] == r["inv"] and rows[i - 1]["section"] == r["section"]:
                to, sure = [rows[i - 1]], False
            out += [(x, level, sure, part.strip()[:160]) for x in to if x is not r]
    return out


# ---------- обстановка ----------

BEST = 10                       # столько кандидатов на снимок, не больше


def LIMIT(n: int) -> int:
    """Секунд на весь подбор: до пяти новых снимков — минута, больше — три."""
    return 55 if 0 < n <= 5 else 170


def batch(a, b, photos: dict, new: set) -> bool:
    """Из одной пачки: оба новые или строки одной описи."""
    x, y = photos[a]["row"], photos[b]["row"]
    return (a in new and b in new) or bool(x and y and x["inv"] == y["inv"])


def candidates(photos: dict, new: set) -> list[tuple]:
    """Кого с кем сличать: на снимок — до BEST самых вероятных соседей: общий человек и близкий год или та же пачка. Людей
    не знаем — тот же год. Порядок — сначала лучший кандидат каждого снимка, потом вторые: не хватит времени — пропадут слабые."""
    pool = [k for k in photos if photos[k]["on_site"] or k in new]     # остальное — исходники и вырезки тех же кадров
    ranked: dict = {}
    for a in (k for k in pool if not new or k in new):
        found = []
        for b in pool:
            x, y = photos[a], photos[b]
            if a == b or far(x, y):
                continue
            people, pack = len(x["people"] & y["people"]), batch(a, b, photos, new)
            year = 0 if not (x["year"] and y["year"]) else 2 if x["year"] == y["year"] else 1
            if people or pack or (year == 2 and not (x["people"] and y["people"])):
                found.append((-(4 * near(a, b) + 2 * min(people, 3) + year + pack), str(b), b))
        for i, (_, _, b) in enumerate(sorted(found, key=lambda f: f[:2])[:BEST]):
            ranked[_pair(a, b)] = min(i, ranked.get(_pair(a, b), i))
    return sorted(ranked, key=lambda p: (ranked[p], str(p)))


def scenes(photos: dict, pairs: list[tuple], seconds: float) -> tuple[list[tuple], list[tuple]]:
    """([(ключ, ключ, общих точек, доля кадра)], [пары, до которых не дошли]) — _photo_scene.py; нет OpenCV — сказать об этом."""
    py = paths.PHOTO_VENV / "bin" / "python"
    if not pairs:
        return [], []
    if not py.exists():
        print("Обстановку на кадрах не сличали: нет OpenCV (поставить: bash tools/setup/photo.sh)", file=sys.stderr)
        return [], pairs
    by = {str(i): k for i, k in enumerate(photos)}
    no = {k: i for i, k in by.items()}
    run = subprocess.run([str(py), str(Path(__file__).with_name("_photo_scene.py"))], capture_output=True, text=True, input=json.dumps(
        {"files": {no[k]: str(photos[k]["path"]) for p in pairs for k in p}, "pairs": [[no[a], no[b]] for a, b in pairs],
         "seconds": seconds, "cache": str(paths.CACHE / "photo_groups")}))
    if run.returncode:
        sys.exit(f"сличение обстановки не прошло:\n{run.stderr[-1500:]}")
    got = json.loads(run.stdout)
    for i, e in got["broken"]:
        print(f"не прочитался: {photos[by[i]]['name']} — {e}", file=sys.stderr)
    return [(by[a], by[b], n, s) for a, b, n, s in got["pairs"]], [(by[a], by[b]) for a, b in got["late"]]


def repeats(same: dict, groups: list[dict]) -> list[dict]:
    """Повторы {новый: прежний}: новый встаёт в группы прежнего. Обстановку и слова описи для него не смотрим."""
    return [{**g, "photos": [*g["photos"], N(Path(new).name)], "why": [f"повтор снимка {Path(old).name}"], "extends": i, "keys": []}
            for new, old in same.items() for i, g in enumerate(groups)
            if g["decision"] != "нет" and key(old) in (ks := {key(x) for x in g["photos"]}) and key(new) not in ks]


def drop_copies(photos: dict, scene: list[tuple]) -> None:
    """Тот же кадр под другим именем (исходник из мессенджера без строки описи, карточка, снятая второй раз) — не сосед.
    Оставляем тот, что в карточке; оба в карточках — оба остаются."""
    for a, b, n, share in scene:
        if n >= COPY and share >= .4 and a in photos and b in photos:
            extra = b if not photos[b]["on_site"] else a if not photos[a]["on_site"] else None
            if extra is not None:
                photos.pop(extra)


# ---------- предложения ----------

def _pair(a, b) -> tuple:
    return tuple(sorted((a, b), key=str))


def edges(photos: dict, scene: list[tuple], new: set = frozenset()) -> dict[tuple, dict]:
    """Пары соседей: {(a, b): {"level", "sure", "why": [почему]}}. Пары с далёкими годами отброшены."""
    out: dict = {}

    def add(a, b, level, sure, why):
        if a == b or a not in photos or b not in photos or far(photos[a], photos[b]):
            return
        e = out.setdefault(_pair(a, b), {"level": level, "sure": sure, "why": []})
        both = {why[0], *(w for w, _ in e["why"])} >= {"опись", "обстановка"}
        if (sure, -LEVELS.index(level)) > (e["sure"], -LEVELS.index(e["level"])):
            e["level"] = level
        e["sure"] = e["sure"] or sure or both       # две независимые опоры: и сказано, и видно
        if why not in e["why"]:
            e["why"].append(why)
    by_row = {id(x["row"]): k for k, x in photos.items() if x["row"]}
    for k, x in photos.items():
        for r, level, sure, words in said(x["row"]) if x["row"] else ():
            add(k, by_row.get(id(r)), level, sure, ("опись", f"«{words}»"))
    for a, b, n, share in scene:
        # обстановку сравниваем у снимков, что стоят на сайте, и у новых: остальное — исходники и вырезки того же кадра
        if any(k not in photos or not (photos[k]["on_site"] or k in new) for k in (a, b)):
            continue
        x, y = photos[a], photos[b]
        close = bool(x["people"] & y["people"]) or near(a, b) or (x["year"] and x["year"] == y["year"])
        if n >= STRONG and share >= .15 and close:
            add(a, b, "съёмка", True, ("обстановка", f"обстановка на кадрах совпала, общих точек {n}"))
        elif n >= WEAK and (close or batch(a, b, photos, new)):
            add(a, b, "съёмка", False, ("обстановка", f"обстановка похожа, общих точек {n}"))
    for a in photos:       # слабая опора: соседние номера одной присылки, те же люди и тот же точный год — всё сразу
        for b in photos:
            x, y = photos[a], photos[b]
            if str(a) < str(b) and near(a, b) and x["year"] and x["year"] == y["year"] and not (x["rough"] or y["rough"]) \
                    and len(x["people"]) > 0 and x["people"] == y["people"]:
                add(a, b, "событие", False, ("соседи", f"соседние номера одной присылки, те же люди, {x['year']} год"))
    return out


COPY, STRONG, WEAK = 300, 45, 20      # общих точек: тот же кадр, та же обстановка, похоже (по настоящим парам, 26.12.2026)


def near(a, b) -> bool:
    """Соседние номера одного раздела одной присылки."""
    if not (isinstance(a, tuple) and isinstance(b, tuple) and a[:2] == b[:2]):
        return False
    m, n = (re.match(r"\d+", x[2]) for x in (a, b))
    return bool(m and n) and abs(int(m[0]) - int(n[0])) <= 2


def join(sets: list[set], links: list[tuple], ok) -> list[set]:
    """Слить множества по связям; слияние, где хоть одна пара «не вместе», не делаем — A–B и B–C не тянут чужого C к A."""
    home = {x: s for s in sets for x in s}
    for a, b in links:
        sa, sb = home.setdefault(a, {a}), home.setdefault(b, {b})
        if sa is not sb and all(ok(x, y) for x in sa for y in sb):
            sa |= sb
            home.update(dict.fromkeys(sb, sa))
    return [s for s in {id(s): s for s in home.values()}.values() if len(s) > 1]


def suggest(photos: dict, scene: list[tuple], known: list[dict], new: set | None = None) -> list[dict]:
    """Новые группы и пополнения: [{"level", "decision", "title", "when", "photos", "why", "keys", "extends": номер или None}]."""
    groups = [{**g, "keys": [key(x) for x in g["photos"]]} for g in known]
    # «это разное» на уровне события — тем более не одна съёмка; «не одна съёмка» событию не мешает
    apart = {(_pair(a, b), lv) for g in groups if g["decision"] == "нет" for a in g["keys"] for b in g["keys"] if a != b
             for lv in LEVELS[:LEVELS.index(g["level"]) + 1]}
    told = {_pair(a, b) for g in groups if g["decision"] != "нет" for a in g["keys"] for b in g["keys"] if a != b}
    es, out = edges(photos, scene, new or set()), []
    strongest = sorted(es, key=lambda p: (-len(es[p]["why"]), str(p)))

    def ok(level):
        return lambda a, b: (_pair(a, b), level) not in apart and not (a in photos and b in photos and far(photos[a], photos[b]))
    built = {lv: [set(g["keys"]) for g in groups if g["level"] == lv and g["decision"] in USED] for lv in LEVELS}
    def add(s, level, sure):
        if new and not s & new:
            return
        n = next((i for i, g in enumerate(groups) if sure and g["level"] == level and g["decision"] in USED and set(g["keys"]) & s), None)
        out.append(_group(s, level, sure, photos, es, n, groups[n]["keys"] if n is not None else []))
    below: list[set] = []
    for level in LEVELS[:2]:                       # уверенное: сначала съёмки, потом события поверх них
        links = [p for p in strongest if es[p]["sure"] and es[p]["level"] == level]
        was = built[level]
        got = join([set(s) for s in was] + [set(s) for s in below if not any(s & w for w in was)], links, ok(level))
        for s in got:
            if s not in was and s not in below:    # событие из одной готовой съёмки — не новая группа
                add(s, level, True)
        below = built[level] = got
    # вопросы: один на всё, что связано слабо; уровень — слабейший из связей
    links = [p for p in strongest if not es[p]["sure"] and p not in told and (p, es[p]["level"]) not in apart
             and not any(set(p) <= w for w in built["событие"])]
    for s in join([], links, ok("событие")):
        level = max((es[p]["level"] for p in links if set(p) <= s), key=LEVELS.index)
        add(s, level, False)
    return out


def _group(s: set, level: str, sure: bool, photos: dict, es: dict, extends, first: list) -> dict:
    def order(k):
        x = photos.get(k, {})
        return (first.index(k) if k in first else len(first), [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(k))] if not first else [], x.get("name", ""))
    ks = sorted(s, key=lambda k: (order(k)[0], tuple(str(t).zfill(6) if isinstance(t, int) else t for t in order(k)[1]), order(k)[2]))
    xs = [photos[k] for k in ks if k in photos]
    years = sorted({x["year"] for x in xs if x["year"]})
    why = list(dict.fromkeys(w for p, e in es.items() if set(p) <= s for _, w in e["why"]))
    rows = [photo_info.from_row(x["row"])["caption"] if x["row"] else "" for x in xs]
    title = next((c for c in rows if c), "") or re.sub(r"[_-]", " ", Path(xs[0]["name"]).stem)
    return {"level": level, "decision": "сама" if sure else "?", "title": re.sub(r"\[\[(?:[^\]|]*\\?\|)?([^\]]*)\]\]|[*`⭐⚠✍🟢🟡❓⚪\ufe0f]", r"\1", title).strip()[:110],
            "when": "–".join(map(str, dict.fromkeys((years[0], years[-1])))) if years else "", "photos": [x["name"] for x in xs],
            "sure": ("высокая" if any("«" == w[0] for w in why) else "средняя") if sure else "низкая", "why": why[:6], "keys": ks, "extends": extends}


# ---------- запись ----------

def _s(x: str) -> str:
    return json.dumps(x, ensure_ascii=False)       # строка TOML в двойных кавычках — те же правила, что у JSON


def block(g: dict) -> str:
    return "\n".join(["[[group]]", f"level = {_s(g['level'])}", f"decision = {_s(g['decision'])}", f"sure = {_s(g['sure'])}", f"title = {_s(g['title'])}",
                      *([f"when = {_s(g['when'])}"] if g["when"] else []), "photos = [", *(f"  {_s(x)}," for x in g["photos"]), "]",
                      "why = [", *(f"  {_s(x)}," for x in g["why"]), "]"]) + "\n"


def write(found: list[dict], file: Path | None = None) -> None:
    """Дописать в файл: новые группы — в конец, пополнение — строкой в свою группу. Написанное руками не трогаем."""
    file = file or FILE
    text = file.read_text(encoding="utf-8") if file.exists() else HEAD
    parts = re.split(r"(?m)^(?=\[\[group\]\])", text)
    before = load(file)
    for g in found:
        if g["extends"] is None:
            continue
        i, have = g["extends"] + 1, {key(x) for x in before[g["extends"]]["photos"]}
        fresh = "".join(f"  {_s(x)},\n" for x in g["photos"] if key(x) not in have)
        parts[i], n = re.subn(r"(?ms)^(photos\s*=\s*\[.*?[^\s,]),?\s*\]", lambda m: f"{m[1]},\n{fresh}]", parts[i], count=1)
        if not n:
            sys.exit(f"{file.name}: группа {i}: не нашлась строка photos = [ … ]")
    text = "".join(parts).rstrip("\n") + "\n" + "".join("\n" + block(g) for g in found if g["extends"] is None)
    tomllib.loads(text)                            # не записать то, что потом не прочитается
    tmp = file.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(file)


def problems(groups: list[dict]) -> list[str]:
    """Что не так в файле групп: снимка нет, снимок в двух группах одного уровня, далёкие годы вместе."""
    import avatar
    names = {N(x) for x in avatar.media_paths()}
    out, home = [], {}
    for g in groups:
        if g["decision"] not in USED:
            continue
        for x in g["photos"]:
            if x not in names:
                out.append(f"«{g['title']}»: нет в описи медиа: {x}")
            if (was := home.setdefault((g["level"], key(x)), g)) is not g:
                out.append(f"{x}: в двух группах уровня «{g['level']}» — «{was['title']}» и «{g['title']}»")
        ys = [{"year": y, "rough": photo_info.year_is_rough(x, y)} for x in g["photos"] if (y := photo_info.year(x))]
        if g["level"] != "период" and any(far(a, b) for a in ys for b in ys):
            out.append(f"«{g['title']}»: годы снимков далеко друг от друга: {', '.join(map(str, sorted({y['year'] for y in ys})))}")
    return out


def sheet(groups: list[tuple[int, dict]], out: Path, side: int = 330, cols: int = 4) -> None:
    """Группы [(номер, группа)] одной картинкой, друг под другом."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    import avatar
    where = avatar.media_paths()
    font = next((ImageFont.truetype(f, 17) for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf") if Path(f).exists()),
                ImageFont.load_default())
    high = [60 + -(-len(g["photos"]) // cols) * (side + 50) for _, g in groups]
    im = Image.new("RGB", (max(min(cols, max(len(g["photos"]) for _, g in groups)) * (side + 10), 680), sum(high)), "white")
    d, top = ImageDraw.Draw(im), 0
    for (i, g), h in zip(groups, high):
        d.text((10, top + 8), f"{i}. {g['level']} · {g['decision']} · {g.get('when', '')}", fill="black", font=font)
        d.text((10, top + 30), g["title"][:110], fill="black", font=font)
        for j, x in enumerate(g["photos"]):
            at = (j % cols * (side + 10) + 5, top + 60 + j // cols * (side + 50))
            if (p := where.get(x)) and p.exists():
                with Image.open(p) as ph:
                    ph.draft("RGB", (side, side))
                    ph = ImageOps.exif_transpose(ph).convert("RGB")
                    ph.thumbnail((side, side))
                    im.paste(ph, at)
            d.text((at[0], at[1] + side + 4), Path(x).stem[-side // 10:], fill="black", font=font)
        top += h
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, quality=85)


ON_SHEET = 40      # снимков на листе вопросов: больше — уже не разглядеть; остальные вопросы — сразу владельцу дерева


def unseen(groups: list[dict]) -> list[tuple[int, dict]]:
    """Вопросы на один лист: ещё не показанные, пока хватает места."""
    out, n = [], 0
    for i, g in enumerate(groups, 1):
        if g["decision"] == "?" and not g.get("shown") and n + len(g["photos"]) <= ON_SHEET:
            out.append((i, g))
            n += len(g["photos"])
    return out


def mark_shown(numbers: list[int], file: Path | None = None) -> None:
    file = file or FILE
    parts = re.split(r"(?m)^(?=\[\[group\]\])", file.read_text(encoding="utf-8"))
    for i in numbers:
        parts[i] = re.sub(r"(?m)^(decision\s*=.*\n)", rf'\g<1>shown = "{datetime.date.today()}"\n', parts[i], count=1)
    file.write_text("".join(parts), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rodo photo-groups", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("suggest")
    s.add_argument("--new", nargs="+", default=[])
    s.add_argument("--same", nargs="+", default=[], metavar="НОВЫЙ=ПРЕЖНИЙ")
    s.add_argument("--write", action="store_true")
    s.add_argument("--no-scene", action="store_true")
    s.add_argument("--json", type=Path)
    sub.add_parser("check")
    sub.add_parser("list")
    s = sub.add_parser("sheet")
    s.add_argument("out", type=Path)
    s.add_argument("--questions", action="store_true")
    a = ap.parse_args(argv)
    start = time.time()
    groups = load()
    if a.cmd == "suggest":
        if bad := [x for x in a.same if "=" not in x]:
            ap.error(f"--same: нужно <новый>=<прежний>, а не {bad[0]}")
        photos, same = album(), dict(x.split("=", 1) for x in a.same)
        new = {key(x) for x in a.new} - {key(x) for x in same}
        for x in a.new:
            if key(x) not in photos:
                print(f"не нашёлся среди семейных снимков: {x}", file=sys.stderr)
        new &= set(photos)
        if a.new and not new and not same:
            return 1
        look = [] if a.no_scene or same and not new else candidates(photos, new)
        scene, late = scenes(photos, look, LIMIT(len(new)) - (time.time() - start))
        drop_copies(photos, scene)
        found = repeats(same, groups) + (suggest(photos, scene, groups, new) if new or not same else [])
        for g in found:
            print(f"\n{'В ГРУППУ' if g['decision'] in USED else 'ВОПРОС'} · {g['level']} · {g.get('when') or 'год неизвестен'} · {g['title']}"
                  + (f"  (пополнение группы {g['extends'] + 1})" if g["extends"] is not None else ""))
            print("\n".join([*(f"    {x}" for x in g["photos"]), *(f"  почему: {w}" for w in g["why"])]))
        if a.json:
            a.json.write_text(json.dumps([{k: g.get(k) for k in ("level", "decision", "title", "when", "photos", "why")} for g in found],
                                         ensure_ascii=False, indent=1), encoding="utf-8")
        sure = sum(g["decision"] in USED for g in found)
        print(f"\nСнимков: {len(new | same.keys() or photos)}, сравнений обстановки: {len(look) - len(late)}, секунд: {time.time() - start:.0f}; "
              f"в группы: {sure}, вопросов: {len(found) - sure}")
        if late:
            print(f"не успели сравнить пар: {len(late)} — в следующий запуск; сравнённое помним")
        placed = {k for g in [*groups, *found] for k in (g.get("keys") or map(key, g["photos"])) if g["decision"] != "нет"}
        if lone := [photos[k]["name"] for k in photos if k in new and k not in placed]:
            print("не определено, стоят по своему году: " + ", ".join(lone))
        if a.write and found:
            write(found)
            print(f"Записано: {paths.rel(FILE)}")
    elif a.cmd == "check":
        bad = problems(groups)
        print("\n".join(bad) or f"Группы снимков: {len(groups)}, ошибок нет")
        return bool(bad)
    elif a.cmd == "list":
        for i, g in enumerate(groups, 1):
            print(f"{i}. {g['level']} · {g['decision']} · {g.get('when', '')} · {g['title']} — {len(g['photos'])}")
    else:
        if a.questions:
            if not (some := unseen(groups)):
                print("Новых вопросов нет")
                return 0
            sheet(some, a.out / "вопросы.jpg", side=220, cols=6)
            mark_shown([i for i, _ in some])
            print(f"Вопросов на листе: {len(some)} — {a.out / 'вопросы.jpg'}")
            return 0
        for i, g in enumerate(groups, 1):
            word = {"?": "вопрос", "нет": "разное"}.get(g["decision"], "группа")
            sheet([(i, g)], a.out / f"{i:02}_{word}_{g['level']}.jpg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
