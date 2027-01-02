#!/usr/bin/env python3
"""Когда сделан снимок: у каждого семейного фото — хотя бы примерный год, промежутком «от и до».

  rodo photo-dates list                         снимки без года
  rodo photo-dates suggest [снимки…]            оценить год: по возрасту людей на снимке и годам их рождения, по той же съёмке,
      по виду снимка. Только показывает; --write — записать в дерево, --out ФАЙЛ — записать черновик в другое место
      --look — снимки, которых ещё не смотрели, показать модели (Copilot, llm.py): сколько каждому на вид лет. Каждый снимок
      смотрят один раз, ответ остаётся в кэше; без --look считаем по уже увиденному
  rodo photo-dates decide "<снимок.jpg>" 1976   слово владельца: год, промежуток (1976–1980) или десятилетие (30-е, 1930-е),
      «около 1965», «до 1965», «после 1965»; --why «почему»; --written — так написано на снимке или обороте; --forget — забыть
  rodo photo-dates show "<снимок.jpg>"          что известно о годе и на чём держится
  rodo photo-dates check                        спорные: люди на снимке не сходятся по возрасту — проверить, тот ли человек
  rodo photo-dates probe [--look]               проба: оценить снимки с точно известным годом, скрыв его, и сравнить

Старшинство (_photo_dates.py): вручную → запись (опись, подпись, имя файла, надпись на снимке) → оценка. Записанную дату оценка не
перекрывает. Решения и оценки — в 3_research/tree_data/photo_dates.tsv; карточки, описи и 1_sources команда не меняет.

Как считается оценка. Человек на вид 5 лет, родился в 1930 — снято в 1933–1938: возраст на вид плюс-минус ошибка глаза
(SPREAD, подобрана пробой; у взрослых она больше). Так для каждого узнанного человека, у которого в карточке есть год рождения;
промежутки пересекаются. Снято не раньше рождения самого младшего, не позже первой смерти и дня, когда снимок прислали (он в имени файла). Не пересеклись — года нет, снимок идёт в
спорные: скорее всего, кто-то узнан неверно. Одна съёмка (photo_groups.toml) — один промежуток на всех. Одежда и вид
отпечатка — слабая подсказка: берём, только когда о возрасте сказать нечего. Могилы, документы и письма не оцениваем.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from subprocess import TimeoutExpired

import _photo_dates as pd
import _photo_decided
import avatar
import cards
import check_photo_eras as eras
import llm
import paths
import photo_faces
import photo_groups
import photo_info
import photo_who

N = photo_info.N
CACHE = paths.CACHE / "photo_dates"
LOOKS = CACHE / "looks.json"                       # что увидела модель: {отпечаток: {"faces": [...], "era", "seen"}}
MODEL = "copilot:claude-sonnet-5.5"
AT_ONCE = 5                                        # снимков за один вызов
WORKERS = 4                                        # вызовов одновременно
SIDE = 1400                                        # точек по длинной стороне: больше модели не нужно
# ошибка глаза: (возраст на вид до, настоящий бывает меньше на, больше на) — по пробе, см. rodo photo-dates probe
SPREAD = ((2, 1, 1), (6, 2, 2), (12, 4, 2), (17, 4, 4), (29, 8, 5), (49, 8, 12), (200, 11, 9))
CHILD = 12                                         # до стольких лет возраст на вид почти не обманывает
NARROW = 3                                         # уже трёх лет по лицам не скажешь: меньшее пересечение — случайность
WIDE = 15                                          # вид снимка: не точнее стольких лет


# обороты, листы рассказа, книжки и схемы из тех же описей: года съёмки им не нужно
PAPER = re.compile(r"оборот|рассказ|рукопис|книжк|молитв|акафист|схем", re.I)
PROFILE = re.compile(r"фото-профиля", re.I)        # в имени — день, когда его взяли из сети: для пробы год не точный


# ---------- снимки ----------

@dataclass
class Who:
    """Человек на снимке. age — на вид: (от, скорее всего, до); None — лица не видели."""
    id: str
    name: str
    born: tuple
    died: tuple
    age: tuple | None = None
    sure: bool = True


@dataclass
class Frame:
    """Один кадр: оригинал, копии и реставрация. name — тот файл, что показываем."""
    name: str
    path: Path
    files: dict                                     # имя файла → путь
    people: list = field(default_factory=list)
    boxes: list = field(default_factory=list)       # [(cr_id, рамка лица)]
    look: dict | None = None
    written: pd.When | None = None                  # записано в описи, подписи, имени файла или решено человеком


@dataclass
class Guess:
    lo: int
    hi: int
    basis: str
    sure: str
    why: str


@dataclass
class Clash:
    """Не сошлось: года не ставим."""
    why: str


def frames(tree) -> list[Frame]:
    """Семейные снимки: где кто-то отмечен, из описей семейных папок, новые (photo_watch.py) и с уже поставленным годом; один кадр — один раз."""
    places = eras.place_media()
    marked = {s.name: s for s in eras.shots() if s.path and s.path.exists() and s.path.stat().st_size}
    for name, path in unmarked().items():
        marked.setdefault(name, eras.Shot(name, path, photo_info.row_for(name)))

    def fits(s):
        if avatar.OUT_DIR in s.path.parents:
            return False
        if s.path.is_relative_to(paths.FOUND) and not any(eras.named_in_file(s.name, w) for w in s.marks):   # виды мест, сканы архивов
            return False
        if PAPER.search(s.name) and not s.marks:
            return False
        if (photo_groups.NOT_PHOTO.search(s.name) or avatar.DOC.search(s.name)) and not avatar.DOC_PHOTO.search(s.name):
            return False
        return not eras.kind(s, (photo_info.info(s.name) or {}).get("caption", ""))
    marked = {n: s for n, s in marked.items() if fits(s)}
    owners = photo_faces.media_of_people()
    where = {n: s.path for n, s in marked.items()}
    hidden = photo_who.twins([(n, photo_info.row_for(n)) for n in marked], where, owners)
    regions = photo_faces.read([p for p in where.values() if p.suffix.lower() in (".jpg", ".jpeg")])
    by_name = {N(p.stem): p for p in tree.people.values()}
    said = {e["file"]: e["said"]["when"] for e in photo_who.load().values() if e.get("said", {}).get("when")}
    groups: dict[str, list[str]] = {}
    for n in marked:
        groups.setdefault(hidden.get(n, n), []).append(n)
    out = []
    for best, names in sorted(groups.items()):
        f = Frame(best, where[best], {n: where[n] for n in sorted(names)})
        # подписаны лица обычно на копии: рамки берём с того файла, где имён больше
        tagged = max(names, key=lambda n: (len(regions.get(where[n], [])), n == best))
        faces = regions.get(where[tagged], [])
        if faces:
            f.path = where[tagged]
        marks: dict[str, list[str]] = {}
        for n in names:
            for who, origin in marked[n].marks.items():
                marks.setdefault(who, []).extend(origin)
        for who, origin in marks.items():
            p = by_name.get(who)
            # снимок места в карточке человека: самого человека на нём может не быть
            if not p or set(origin) == {eras.MEDIA} and any(n in places and not eras.named_in_file(n, who) for n in names):
                continue
            life = eras.life(p)
            sure = eras.FACE in origin or eras.ROW_DOUBT not in origin and not re.search("вероятно|предп_", best, re.I)
            f.people.append(Who(p.id, p.stem, life.born, life.died, sure=sure))
        f.boxes = [(by_name[r["name"]].id, r["box"]) for r in faces if r["name"] in by_name]
        f.written = written(f, said)
        out.append(f)
    return out


def unmarked() -> dict[str, Path]:
    """Снимки, где, может быть, никто не отмечен: из описей семейных папок, новые (описи ещё нет) и те, которым год уже ставили."""
    import photo_watch
    st, where = photo_watch.load(), avatar.media_paths()
    got = {N(Path(f).name): paths.ROOT / f for f in (photo_watch.newcomers(st) if st else [])}
    got |= {n: p for n, p in where.items() if any(p.is_relative_to(d) for d in photo_watch.FOLDERS) and photo_info.row_for(n)}
    got |= {r.file: where[r.file] for r in pd.load().values() if r.file in where}
    return {n: p for n, p in got.items() if p.suffix.lower() in eras.IMG and p.exists() and p.stat().st_size}


def written(f: Frame, said: dict[str, str]) -> pd.When | None:
    """Не оценка: слово владельца или запись — у любого из файлов этого кадра. Сильнее — вручную. said — ответы родни «когда»."""
    got = []
    for n, p in f.files.items():
        row = pd.row_of(n, p)
        got += [row.when()] if row and row.basis in pd.SAID and not row.when().guess else []
        got += [w] if (w := pd.recorded(n)) else []
        got += [w] if n in said and (w := pd.recorded("", {"caption": "", "rows": [("Когда", said[n])], "origin": ""})) else []
    return min(got, key=lambda w: w.basis != pd.MANUAL, default=None)


# ---------- что видно на снимке ----------

SYSTEM = """Ты помогаешь датировать старые семейные снимки. Тебе дают картинки; на некоторых лица обведены и пронумерованы.
Для каждого номера скажи, сколько человеку НА ВИД лет: min, best, max. Суди только по лицу, росту и сложению.
Кто это — не гадай и не называй. Не подгоняй возраст одних под возраст других.
Ещё по каждой картинке: era — годы съёмки по виду отпечатка, одежде и обстановке, [от, до], честно широко;
seen — год, если он НАПИСАН на самом снимке (рукой, в рамке, датой фотоаппарата), иначе null. Не вычисляй его.
Лица не видно — best: null. Ответ — только JSON, без пояснений:
[{"image": 1, "faces": [{"n": 1, "min": 4, "best": 5, "max": 7}], "era": [1960, 1980], "seen": null}]"""


def looks() -> dict:
    return json.loads(LOOKS.read_text(encoding="utf-8")) if LOOKS.exists() else {}


def remember(new: dict) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = LOOKS.with_suffix(".tmp")
    tmp.write_text(json.dumps({**looks(), **new}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(LOOKS)


def picture(f: Frame, folder: Path) -> Path:
    """Копия для модели: уменьшенная, лица под номерами, без имени файла и служебных полей — по ним можно узнать и год, и людей."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    with Image.open(f.path) as src:
        im = ImageOps.exif_transpose(src).convert("RGB")
    im.thumbnail((SIDE, SIDE))
    d, font = ImageDraw.Draw(im), ImageFont.load_default(size=max(16, max(im.size) // 45))
    for n, (_, b) in enumerate(f.boxes, 1):
        x0, y0, x1, y1 = (v * s for v, s in zip(b, im.size * 2))
        d.rectangle((x0, y0, x1, y1), outline=(255, 40, 40), width=2)
        d.text((x0 + 2, max(0, y0 - font.size - 4)), str(n), fill=(255, 40, 40), font=font, stroke_width=2, stroke_fill=(255, 255, 255))
    out = folder / f"{_photo_decided.key(f.path)}.jpg"
    Image.frombytes("RGB", im.size, im.tobytes()).save(out, "JPEG", quality=88)
    return out


def number(v, lo, hi) -> int | None:
    return round(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def answer(text: str, todo: list[Frame]) -> dict:
    """Ответ модели → {отпечаток: что видно}. Чего не хватает или не сходится — пропуск, этот снимок посмотрят ещё раз."""
    m = re.search(r"\[.*\]", text, re.S)
    try:
        rows = json.loads(m[0]) if m else []
    except json.JSONDecodeError:
        return {}
    out = {}
    for r in rows:
        i = r.get("image") if isinstance(r, dict) else None
        if not isinstance(i, int) or not 1 <= i <= len(todo):
            continue
        f, faces = todo[i - 1], {x.get("n"): x for x in r.get("faces") or [] if isinstance(x, dict)}
        if set(range(1, len(f.boxes) + 1)) - set(faces):
            continue
        ages = []
        for n, (pid, box) in enumerate(f.boxes, 1):
            lo, best, hi = (number(faces[n].get(k), 0, 110) for k in ("min", "best", "max"))
            if best is not None:
                ages.append({"id": pid, "box": box, "age": [best if lo is None else min(lo, best), best, best if hi is None else max(hi, best)]})
        era = [number(x, 1840, datetime.date.today().year) for x in (r.get("era") or [])[:2]]
        out[_photo_decided.key(f.path)] = {"faces": ages, "era": era if len(era) == 2 and None not in era and era[0] <= era[1] else None,
                                           "seen": number(r.get("seen"), 1840, datetime.date.today().year)}
    return out


def one_face(todo: list[Frame]) -> None:
    """Рамки нет, но и человек, и лицо на снимке — по одному: это он."""
    alone = [f for f in todo if not f.boxes and len(f.people) == 1]
    found = photo_who.find_faces([f.path for f in alone])
    for f in alone:
        if len(found[f.path]) == 1:
            f.boxes = [(f.people[0].id, found[f.path][0])]


def look(todo: list[Frame], model: str) -> str:
    """Показать модели снимки, которых ещё не смотрели. → почему остановились раньше времени (или пусто)."""
    folder = CACHE / "для_модели"
    folder.mkdir(parents=True, exist_ok=True)
    one_face(todo)
    parts = [todo[i:i + AT_ONCE] for i in range(0, len(todo), AT_ONCE)]

    def one(part):
        ask = "\n".join(f"Картинка {n}: {'лиц под номерами — ' + str(len(f.boxes)) if f.boxes else 'лиц под номерами нет, только era и seen'}"
                        for n, f in enumerate(part, 1))
        files = [picture(f, folder) for f in part]
        try:
            return answer(llm.ask("photo-dates", ask, SYSTEM, model, files), part)
        finally:
            for p in files:
                p.unlink(missing_ok=True)
    missed, left, why = 0, 0, ""
    with ThreadPoolExecutor(WORKERS) as pool:
        for first in range(0, len(parts), WORKERS):  # пишем по частям: прервали — увиденное не пропало; лимит — дальше не зовём
            now = parts[first:first + WORKERS]
            for part, job in [(x, pool.submit(one, x)) for x in now]:
                try:
                    got = job.result()
                except (llm.Limit, RuntimeError, TimeoutExpired) as e:
                    why, left = str(e), left + len(part)
                    continue
                remember({k: {**v, "model": model} for k, v in got.items()})
                missed += len(part) - len(got)
            if why:
                left += sum(map(len, parts[first + WORKERS:]))
                break
            print(f"  посмотрели {sum(map(len, parts[:first + WORKERS]))} из {len(todo)}", file=sys.stderr)
    return "; ".join(filter(None, [f"{why}; не посмотрели: {left}" if why else "", f"модель ответила не по образцу, снимков: {missed}" if missed else ""]))


def seen(all_frames: list[Frame]) -> None:
    """Разложить увиденное по людям. Лицо узнаём по месту на снимке: имя на рамке могли исправить."""
    known = looks()
    for f in all_frames:
        f.look = next((known[k] for p in (f.path, *f.files.values()) if (k := _photo_decided.key(p)) in known), None)
        by_id = {p.id: p for p in f.people}
        for x in (f.look or {}).get("faces", []):
            now = next((i for i, b in f.boxes if x.get("box") and photo_who.same_place(b, x["box"])), None if x.get("box") and f.boxes else x["id"])
            if now in by_id:
                by_id[now].age = tuple(x["age"])


# ---------- оценка ----------

def spread(age: int) -> tuple[int, int]:
    return next((under, over) for top, under, over in SPREAD if age <= top)


def by_age(p: Who, crowd: int = 1) -> tuple[int | None, int | None]:
    """Между какими годами ему столько, на сколько он выглядит: родился в 1930, на вид 5 → 1933–1938 (и год до дня рождения).
    crowd — сколько лиц сверяем: чем их больше, тем вернее хоть в одном глаз ошибся сильнее обычного, и допуск шире (до полутора раз)."""
    best, more = p.age[1], min(1 + (crowd - 1) / 10, 1.5)
    under, over = (round(x * more) for x in spread(best))
    return p.born[0] and p.born[0] + max(0, best - under), p.born[1] and p.born[1] + best + over + 1


def cross(spans: list[tuple]) -> tuple[int | None, int | None]:
    return max((a for a, _ in spans if a), default=None), min((b for _, b in spans if b), default=None)


def meet(span: tuple) -> bool:
    return None in span or span[0] <= span[1]


def lifetime(people: list[Who]) -> tuple[int | None, int | None]:
    """Не раньше рождения самого младшего и не позже первой смерти; позже сегодняшнего дня — тоже нет."""
    lo, hi = cross([(p.born[0], p.died[1]) for p in people])
    return lo, min(hi or 9999, datetime.date.today().year)


def ends(lo: int | None, hi: int | None) -> str:
    return f"{lo or '…'}–{hi or '…'}"


def told(p: Who) -> str:
    born = f"{p.born[0]}" if p.born[0] == p.born[1] else f"{p.born[0] or '…'}–{p.born[1] or '…'}"
    died = f", ум. {p.died[1]}" if p.died[1] else ""
    return f"{p.name}: на вид {p.age[1]}, род. {born}{died}" + ("" if p.sure else " (он ли это — под вопросом)")


def latest(names) -> int | None:
    """Не позже какого года: день присылки или сохранения в имени файла — не съёмка, но снимок тогда уже был."""
    return min((int(y) for n in names for y in re.findall(r"(?<!\d)(20\d\d)(?:-(?:0[1-9]|1[0-2])-[0-3]\d|(?:0[1-9]|1[0-2])[0-3]\d(?=_))(?!\d)", n)), default=None)


def estimate(people: list[Who], era: list | None = None, top: int | None = None) -> Guess | Clash | None:
    """Оценка одного снимка. top — позже этого года снимка быть не может. Сказать нечего — None."""
    alive = cross([lifetime(people), (None, top)])
    if not meet(alive):
        return Clash("люди на снимке не жили в одно время: " + ", ".join(p.name for p in people))
    aged = [p for p in people if p.age and p.age[1] is not None and any(p.born)]
    spans = {p.id: by_age(p, len(aged)) for p in aged}
    span = cross([alive, *spans.values()])
    if aged and not meet(span):
        # кого убрать, чтобы остальные сошлись: его и проверить первым
        odd = [p.name for p in aged if len(aged) > 1 and meet(cross([lifetime([x for x in people if x is not p]), *(s for i, s in spans.items() if i != p.id)]))]
        said = "; ".join(f"{told(p)} → {ends(*spans[p.id])}" for p in aged)
        return Clash(f"возраст не сходится: {said}" + (f". Проверить первым: {', '.join(odd)}" if odd and len(odd) < len(aged) else ""))
    if aged and None not in span:
        lo, hi = span
        if hi - lo < NARROW:                       # не выходя за годы жизни
            extra = NARROW - (hi - lo)
            lo, hi = max(lo - (extra + 1) // 2, alive[0] or 0), min(hi + extra // 2, alive[1])
        young = any(p.age[1] <= CHILD and p.sure for p in aged)
        sure = 0 if young and hi - lo <= 7 else 1 if hi - lo <= 15 else 2
        why = "; ".join(told(p) for p in aged)
        if era and not meet(cross([(lo, hi), tuple(era)])):
            sure, why = 2, f"{why}; по виду снимка — {era[0]}–{era[1]}, не сходится"
        if not any(p.sure for p in aged):
            sure = 2
        return Guess(lo, hi, pd.AGES, pd.SURE[sure], why)
    if era:
        extra = max(0, WIDE - (era[1] - era[0]))
        lo, hi = cross([(era[0] - (extra + 1) // 2, era[1] + extra // 2), alive])
        if lo <= hi:
            return Guess(lo, hi, pd.LOOK, pd.SURE[2], f"одежда, обстановка и вид отпечатка — {era[0]}–{era[1]}" +
                         (", в пределах лет жизни людей на снимке" if people and any(alive[:1]) else ""))
    return None


def own(f: Frame) -> Guess | Clash | None:
    """Оценка по самому снимку: год, написанный на нём, сильнее возраста — если люди с ним не спорят."""
    got = estimate(f.people, (f.look or {}).get("era"), latest(f.files))
    year = (f.look or {}).get("seen")
    if not year or isinstance(got, Clash):
        return got
    lo, hi = (got.lo, got.hi) if got and got.basis == pd.AGES else lifetime(f.people)
    if (lo or 0) - 2 <= year <= hi + 2:
        return Guess(year, year, pd.WRITTEN, pd.SURE[1], "год на самом снимке, прочитан программой — сверить глазами")
    return Clash(f"на снимке написано {year}, а по людям — {ends(lo, hi)}")


def suggest(all_frames: list[Frame], groups: list[dict]) -> dict[str, Guess | Clash]:
    """{имя кадра: оценка или почему её нет} — только для снимков без записанного года."""
    out = {f.name: g for f in all_frames if not f.written and (g := own(f))}
    at = {n: f for f in all_frames for n in f.files}
    keys = {photo_groups.key(n): f for n, f in at.items()}
    for g in groups:
        if g["level"] != photo_groups.LEVELS[0] or g["decision"] not in photo_groups.USED:
            continue
        mine = list({f.name: f for n in g["photos"] if (f := at.get(n) or keys.get(photo_groups.key(n)))}.values())
        todo = [f for f in mine if not f.written and not isinstance(out.get(f.name), Clash)]
        if len(mine) < 2 or not todo:
            continue
        known = [f for f in mine if f.written]
        ages = [f for f in todo if f.name in out and out[f.name].basis in (pd.AGES, pd.WRITTEN)]
        from_ = known or ages
        if not from_ or not known and len(from_) == 1 and len(todo) == 1:
            continue
        span = cross([(f.written.lo, f.written.hi) for f in known] or [(out[f.name].lo, out[f.name].hi) for f in ages])
        if not meet(span):
            for f in todo:
                out[f.name] = Clash("снимки одной съёмки дают разные годы — та ли это съёмка и те ли люди: " +
                                    "; ".join(f"{x.name} — {x.written.label if x.written else ends(out[x.name].lo, out[x.name].hi)}"
                                              for x in from_ if x.written or isinstance(out[x.name], Guess)))
            continue
        for f in todo:
            others = [x for x in from_ if x is not f]
            if not others:                          # оценён он один — остальные берут у него
                continue
            lo, hi = (v if v is not None else w for v, w in zip(span, lifetime(f.people)))
            if lo is None:
                continue
            worst = pd.SURE[0] if known else max((out[x.name].sure for x in ages), key=pd.SURE.index)
            out[f.name] = Guess(lo, hi, pd.SHOOT, worst, f"та же съёмка, что {', '.join(x.name for x in others[:3])}")
    return out


def rows_for(f: Frame, got: Guess | pd.When) -> list[pd.Row]:
    """Строка на каждый файл кадра: оригинал и копия — разные картинки с одним годом."""
    day = f"{datetime.date.today():%Y-%m-%d}"
    return [pd.Row(_photo_decided.key(p), got.lo, got.hi, got.basis, got.sure, got.why, day, n) for n, p in f.files.items()]


def merged(old: dict, all_frames: list[Frame], got: dict) -> dict:
    """Новое содержимое файла. Слово человека и надписи остаются; прежняя оценка уходит, если год теперь записан, снимок стал
    спорным или оценён заново. Снимок, которого здесь не видели (нет ответа модели — другой Mac), хранит прежнюю."""
    out = dict(old)
    for f in all_frames:
        g = got.get(f.name)
        mine = {_photo_decided.key(p): n for n, p in f.files.items()}
        kept = [old[k] for k in mine if k in old and old[k].basis in pd.SAID and not old[k].when().guess]
        if kept:                                    # у новой копии этого кадра — то же слово
            best = min(kept, key=lambda r: pd.RANK.index(r.basis))
            out |= {k: replace(best, key=k, file=n) for k, n in mine.items()}
            continue
        for k in mine:                              # не сказано ничего нового — прежняя оценка остаётся
            if f.written or g or f.look or k in out and out[k].basis == pd.RECORD:
                out.pop(k, None)
        fresh_ = rows_for(f, g) if isinstance(g, Guess) and not f.written else []
        if f.written:                               # записано у одного файла кадра — год нужен и копии, которую показывает сайт
            fresh_ = [r for r in rows_for(f, replace(f.written, basis=pd.RECORD, sure=pd.SURE[0], why="записано у другого файла этого кадра или в ответе родни"))
                      if not pd.recorded(r.file)]
        if fresh_:
            same = {k: old[k] for k in mine if k in old}
            for r in fresh_:                        # ничего не поменялось — день прежний, в git пусто
                was = same.get(r.key)
                out[r.key] = was if was and replace(was, day=r.day) == r else r
    return out


# ---------- команды ----------

def pick(all_frames: list[Frame], names: list[str]) -> list[Frame]:
    want = {N(Path(n).name) for n in names}
    got = [f for f in all_frames if want & set(f.files)]
    if lost := want - {n for f in got for n in f.files}:
        raise SystemExit("нет среди семейных снимков (или это документ, могила): " + ", ".join(sorted(lost)))
    return got


def line(f: Frame, g) -> str:
    if isinstance(g, Clash):
        return f"{f.name}\n    {g.why}"
    return f"{f.name}\n    {pd.When(g.lo, g.hi, pd.middle(g.lo, g.hi), g.basis, g.sure).label} · {g.basis} · уверенность {g.sure} · {g.why}"


def cmd_list(tree) -> int:
    todo = [f for f in frames(tree) if not f.written and not any((r := pd.row_of(n, p)) for n, p in f.files.items())]
    for f in todo:
        print(f"{f.name}" + (f"  [{', '.join(p.name for p in f.people)}]" if f.people else ""))
    print(f"\nбез года: {len(todo)}" + ("; оценить — rodo photo-dates suggest --look, поставить самому — rodo photo-dates decide" if todo else ""))
    return 0


def prepared(tree, names, do_look, model, which) -> tuple[list[Frame], str]:
    every = frames(tree)
    todo = [f for f in (pick(every, names) if names else every) if which(f)]
    seen(every)
    stop = ""
    blank = [f for f in todo if f.look is None]
    if do_look and blank:
        stop = look(blank, model)
        seen(every)
    elif blank:
        print(f"ещё не смотрели, возраст на вид неизвестен: {len(blank)} (посмотреть — --look)", file=sys.stderr)
    return every, stop


def cmd_suggest(tree, a) -> int:
    every, stop = prepared(tree, a.photos, a.look, a.model, lambda f: not f.written)
    got = suggest(every, photo_groups.load())
    mine = {f.name for f in (pick(every, a.photos) if a.photos else every)}
    shown = [f for f in every if f.name in mine and not f.written]
    good = [f for f in shown if isinstance(got.get(f.name), Guess)]
    bad = [f for f in shown if isinstance(got.get(f.name), Clash)]
    for f in good:
        print(line(f, got[f.name]))
    if bad:
        print("\nСпорные — год не ставим:")
        print("\n".join(line(f, got[f.name]) for f in bad))
    print(f"\nоценено: {len(good)}, спорных: {len(bad)}, сказать нечего: {len(shown) - len(good) - len(bad)}")
    if stop:
        print(f"СТОП: {stop}", file=sys.stderr)
    target = a.out or (paths.PHOTO_DATES if a.write else None)
    if target:
        pd.save(merged(pd.load(), [f for f in every if f.name in mine], got), target)
        print(f"записано: {paths.rel(Path(target).resolve())}")
    else:
        print("ничего не записано: --write — в дерево, --out ФАЙЛ — черновиком")
    return 3 if stop else 0


def cmd_decide(tree, a) -> int:
    f = pick(frames(tree), [a.photo])[0]
    rows = pd.load()
    keys = {_photo_decided.key(p) for p in f.files.values()}
    if a.forget:
        gone = [k for k in keys if k in rows and rows[k].basis in pd.SAID and not rows[k].when().guess]
        pd.save({k: r for k, r in rows.items() if k not in gone})
        print(f"{f.name}: " + ("решение убрано" if gone else "решения и не было"))
        return 0
    try:
        lo, hi = pd.parse(a.when or "")
    except ValueError as e:
        print(e)
        return 2
    basis = pd.WRITTEN if a.written else pd.MANUAL
    if a.written and f.written and f.written.basis == pd.MANUAL:
        print(f"{f.name}: год уже поставлен вручную ({f.written.label}) — сначала --forget")
        return 2
    why = a.why or ("надпись на снимке" if a.written else "сказал владелец дерева")
    new = rows_for(f, Guess(lo, hi, basis, pd.SURE[0], why))
    pd.save({**rows, **{r.key: r for r in new}})
    print(f"{f.name}: {new[0].when().label} · {basis}" + (f" · файлов этого кадра: {len(new)}" if len(new) > 1 else ""))
    for p in f.people:
        if bad := eras.outside(eras.Life(p.born, p.died), (lo, hi)):
            print(f"  внимание: {p.name} — {bad}")
    return 0


def cmd_show(tree, a) -> int:
    every = frames(tree)
    f = pick(every, [a.photo])[0]
    seen(every)
    for n, p in f.files.items():
        w = pd.when(n)
        print(f"{n}: {w.label if w else 'года нет'}" + (f" · {w.basis}" + (f" · {w.sure} · {w.why}" if w.why else "") if w else ""))
    for p in f.people:
        print("  " + (told(p) if p.age else f"{p.name}: возраст на вид не смотрели, род. {p.born[0] or p.born[1] or '?'}"))
    g = suggest(every, photo_groups.load()).get(f.name)
    if g:
        print("  оценка сейчас: " + line(f, g).split("\n    ")[1])
    return 0


def cmd_check(tree) -> int:
    every = frames(tree)
    seen(every)
    got = suggest(every, photo_groups.load())
    bad = [f for f in every if isinstance(got.get(f.name), Clash)]
    for f in bad:
        print(line(f, got[f.name]))
    print(f"\nспорных: {len(bad)}" + (" — проверить, тот ли человек, или поставить год самому: rodo photo-dates decide" if bad else ""))
    return 0


def cmd_probe(tree, a) -> int:
    """Снимки с точным годом: оценка так, будто года нет. Съёмки не берём: там год подсказал бы сосед."""
    def fits(f):
        return f.written and f.written.lo == f.written.hi and any(any(p.born) for p in f.people) and not PROFILE.search(f.name)
    every, stop = prepared(tree, [], a.look, a.model, fits)
    rows, off, clash, views = [], [], [], []
    for f in filter(fits, every):
        y, got = f.written.year, estimate(f.people, None)
        for p in f.people:
            if p.age and p.born[0] and p.born[0] == p.born[1]:
                off.append((p.age[1], y - p.born[0] - p.age[1], f.name, p.name))
        if (f.look or {}).get("era") and isinstance(view := estimate([replace(p, age=None) for p in f.people], f.look["era"]), Guess):
            views.append((f.name, y, view.lo, view.hi, 0))
        if isinstance(got, Clash):
            clash.append((f.name, y, got.why))
        elif got and any(p.age for p in f.people):
            rows.append((f.name, y, got.lo, got.hi, min(p.age[1] for p in f.people if p.age)))
    if a.json:
        Path(a.json).write_text(json.dumps({"снимки": rows, "лица": off, "спорные": clash}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Ошибка на одно лицо: настоящий возраст минус возраст на вид")
    tops = [t for t, *_ in SPREAD]
    for lo, hi in zip([-1, *tops], tops):
        part = sorted(d for age, d, *_ in off if lo < age <= hi)
        if part:
            under, over = spread(hi)
            inside = sum(-under <= d <= over + 1 for d in part)
            print(f"  на вид {lo + 1}–{min(hi, 110)}: лиц {len(part)}, от {part[0]} до {part[-1]}, посередине {part[len(part) // 2]}; "
                  f"в допуске −{under}…+{over} — {inside}")
    print("Снимки: настоящий год попал в промежуток?")
    for title, part in (("все", rows), ("есть ребёнок до 12", [r for r in rows if r[4] <= CHILD]), ("одни старше", [r for r in rows if r[4] > CHILD]),
                        ("только по виду снимка", views)):
        if part:
            wide = sorted(hi - lo + 1 for _, _, lo, hi, _ in part)
            print(f"  {title}: попал {sum(lo <= y <= hi for _, y, lo, hi, _ in part)} из {len(part)}; ширина посередине {wide[len(wide) // 2]} лет, "
                  f"самая большая {wide[-1]}")
    for name, y, lo, hi, _ in rows:
        if not lo <= y <= hi:
            print(f"  мимо: {name} — {y}, оценка {lo}–{hi}")
    for name, y, why in clash:
        print(f"  спорный: {name} — {y}: {why}")
    if stop:
        print(f"СТОП: {stop}", file=sys.stderr)
    return 3 if stop else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("check")
    sub.add_parser("show").add_argument("photo")
    s, p, d = sub.add_parser("suggest"), sub.add_parser("probe"), sub.add_parser("decide")
    s.add_argument("photos", nargs="*")
    where = s.add_mutually_exclusive_group()
    where.add_argument("--write", action="store_true")
    where.add_argument("--out", type=Path)
    for x in (s, p):
        x.add_argument("--look", action="store_true")
        x.add_argument("--model", default=MODEL)
    p.add_argument("--json", help="числа пробы — в файл")
    d.add_argument("photo")
    d.add_argument("when", nargs="?")
    d.add_argument("--why")
    d.add_argument("--written", action="store_true")
    d.add_argument("--forget", action="store_true")
    a = ap.parse_args(argv)
    tree = cards.load()
    return {"list": lambda: cmd_list(tree), "check": lambda: cmd_check(tree), "show": lambda: cmd_show(tree, a), "suggest": lambda: cmd_suggest(tree, a),
            "decide": lambda: cmd_decide(tree, a), "probe": lambda: cmd_probe(tree, a)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
