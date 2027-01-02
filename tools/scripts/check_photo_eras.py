#!/usr/bin/env python3
"""Люди из разных эпох на одном фото — значит, чья-то отметка ошибочна (или год снимка).

Что проверяет:
  1. Двое на одном снимке не жили в одно время: один родился после смерти другого.
  2. Год снимка — до рождения человека или после его смерти.

Кто на снимке — из трёх мест, и в строке отчёта сказано, из какого: карточка (`media`), имя на лице внутри jpg
(photo_faces.py), строка описи (столбец «Кто…»; «под вопросом» — если в описи 🟡, «вероятно», «?»).

Три вида строк:
  ошибка     — по известным датам так быть не могло. Код выхода 1;
  документ   — письмо написано до рождения или после смерти того, к кому оно привязано: проверить, чьё оно;
  оценка     — год рождения или смерти неизвестен и прикинут по родне: родитель старше ребёнка хотя бы на 12 лет, живут
               не дольше 105. Повод посмотреть, не ошибка.

Что не считает ошибкой: неизвестная дата — не довод; «ок. 1934» в карточке — ±4 года (как в check_family_logic);
«1930-е» у снимка — всё десятилетие (photo_info.year_range); могилы, документы, сканы из архивов — человека к ним
привязывают и после смерти; фото места (снимок стоит и в карточке места, и никого на нём не называют ни имя файла, ни
лицо, ни опись). Сколько снимков так пропущено — в итоге.

«Так и есть» — ответ владельца дерева: строка больше не появляется. Хранится в дереве, под git (paths.PHOTO_ERAS). Снимок
узнаётся по картинке, как в photo-same: переименование и новые имена на лицах решения не ломают.

  rodo check-photo-eras                                         # все строки; код 1, если есть ошибки
  rodo check-photo-eras --quiet                                 # только итог
  rodo check-photo-eras --ok "<снимок.jpg>" "<Карточка>"        # год снимка и этот человек — так и есть
  rodo check-photo-eras --ok "<снимок.jpg>" "<Карточка>" "<Карточка 2>"   # эти двое на одном снимке — так и есть
"""
from __future__ import annotations

import argparse
import datetime
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import _photo_decided
import avatar
import cards
import paths
import photo_faces
import photo_info
import photo_who
from check_family_logic import TOL, spouses_apart, years

N = photo_info.N
PARENT_GAP = 12      # лет: моложе родителями не бывают
LONGEST = 105        # лет: дольше не живут
IMG = (".jpg", ".jpeg", ".png", ".webp")
LETTER = re.compile(r"(?<![^\W\d_])письм(?!ен)", re.I)
GRAVE = re.compile(r"mogil", re.I)                 # польские сайты кладбищ; остальное — avatar.GRAVE
# чего нет в photo_who.PAPER: памятка о причастии, вырезка, метрика…
SCAN = re.compile(r"памятк|грамот|вырезк|метрик|выписк|некролог|похоронк|извещени", re.I)
MEDIA, FACE, ROW, ROW_DOUBT = "карточка (media)", "имя на лице в jpg", "опись", "опись, под вопросом"
ERROR, LETTER_HINT, GUESS = "ошибка", "документ", "оценка"
HEAD = ("снимок", "люди", "дата", "имена")


# ---------- когда жил ----------

@dataclass
class Life:
    """Границы жизни: born, died — (не раньше, не позже); None — не известно. text — годы для отчёта."""
    born: tuple
    died: tuple
    text: str = ""


def bounds(g) -> tuple:
    """Границы даты карточки; приблизительная («ок.», «расч.») — с допуском TOL."""
    lo, hi = years(g)
    if g is not None and g.kind in ("ABT", "CAL", "EST"):
        lo, hi = lo and lo - TOL, hi and hi + TOL
    return lo, hi


def life(p) -> Life:
    shown = [d.card() if d is not None and d.first else "?" for d in (p.born, p.died)]
    return Life(bounds(p.born), bounds(p.died), f"{shown[0]} – {shown[1]}")


def guessed(p, lives: dict[str, Life]) -> Life:
    """Та же жизнь, но пустые границы прикинуты по родителям и детям."""
    me = lives[p.id]
    (blo, bhi), (dlo, dhi) = me.born, me.died
    if blo is None:
        blo = max((lives[i].born[0] + PARENT_GAP for i in p.father + p.mother if i in lives and lives[i].born[0]), default=None)
    if bhi is None:
        bhi = min((lives[i].born[1] - PARENT_GAP for i in p.children if i in lives and lives[i].born[1]), default=None)
    if dhi is None and bhi is not None:
        dhi = bhi + LONGEST
    return Life((blo, bhi), (dlo, dhi), me.text)


def apart(a: Life, b: Life) -> bool:
    """Не жили в одно время. Без допуска (tol=0): неточные даты уже расширены в bounds, а у точных он прятал бы ошибку."""
    return bool(spouses_apart((a.born, a.died), (b.born, b.died), tol=0))


def outside(who: Life, shot: tuple) -> str:
    """Снимок сделан до рождения или после смерти — словами, иначе пусто. shot — (не раньше, не позже)."""
    if who.born[0] is not None and shot[1] is not None and shot[1] < who.born[0]:
        return "снято до рождения"
    if who.died[1] is not None and shot[0] is not None and shot[0] > who.died[1]:
        return "снято после смерти"
    return ""


# ---------- что на снимке ----------

@dataclass
class Shot:
    name: str                                       # имя файла; у строки описи без файла — «опись …, № 5»
    path: Path | None = None
    row: dict | None = None
    marks: dict = field(default_factory=dict)       # имя карточки → откуда отметка, без повторов

    def mark(self, who: str, origin: str) -> None:
        got = self.marks.setdefault(N(who), [])
        if origin not in got:
            got.append(origin)


def kind(shot: Shot, caption: str) -> str:
    """«могила», «письмо», «документ» или пусто — обычный снимок."""
    if avatar.GRAVE.search(shot.name) or GRAVE.search(shot.name):
        return "могила"
    if LETTER.search(shot.name):
        return "письмо"
    from_archive = shot.path and shot.path.is_relative_to(paths.ARCHIVES_ONLINE) and avatar.DOC.search(shot.name)
    if from_archive or SCAN.search(shot.name) or photo_who.is_paper(shot.name, caption):
        return "документ"
    return ""


def named_in_file(name: str, who: str) -> bool:
    """Имя файла называет человека: «Анны-Ковальчик_у-дома» — да. Слова сравниваем без окончаний: в именах файлов падежи."""
    def stems(s):
        return {w[:max(4, len(w) - 2)] for w in re.findall(r"[^\W\d_]{4,}", s.lower())}
    return any(a.startswith(b) or b.startswith(a) for a in stems(name) for b in stems(who))


def place_media() -> set[str]:
    """Снимки из карточек мест."""
    return {f for card in paths.PLACES.rglob("*.md") if card.read_text(encoding="utf-8").startswith("---\n")
            for f in avatar.links(avatar.front(card)[0], "media")}


def who_in_row(row: dict) -> list[tuple[str, str]]:
    """Столбец «Кто…» → [(имя карточки, откуда)]. Что было записано до ответа родни («; прежде: …») — не в счёт."""
    text = photo_who.cell(row, "кто").split(photo_who.BEFORE)[0]
    return [(x, ROW_DOUBT if s["doubt"] else ROW) for s in photo_who.segments(text) for x in s["links"]]


def row_label(row: dict) -> str:
    return f"{paths.rel(row['inv'])}, «{row['section']}», № {row['cells'][0][:40]}"


def shots() -> list[Shot]:
    """Все снимки, на которых кто-то отмечен, и строки описи, чьих файлов не нашлось."""
    out: dict[str, Shot] = {}
    where = {n: p for n, p in avatar.media_paths().items() if n.lower().endswith(IMG)}

    def shot(name):
        return out.setdefault(name, Shot(name, where.get(name)))

    for name, people in photo_faces.media_of_people().items():
        for who in sorted(people):
            shot(name).mark(who, MEDIA)
    if shutil.which("exiftool"):
        files = [p for n, p in where.items() if n.lower().endswith((".jpg", ".jpeg")) and p.exists() and p.stat().st_size
                 and (n in out or not p.is_relative_to(paths.FOUND))]
        for path, faces in photo_faces.read(files).items():
            for f in faces:
                shot(N(path.name)).mark(f["name"], FACE)
    else:
        print("нет exiftool — имена на лицах внутри jpg не прочитаны", file=sys.stderr)
    rows = {(r["inv"], r["line"]): r for r in photo_info.rows() if who_in_row(r)}
    lost = dict(rows)
    for name in where:
        r = photo_info.row_for(name)
        if r and (r["inv"], r["line"]) in rows:
            lost.pop((r["inv"], r["line"]), None)
            shot(name).row = r
            for who, origin in who_in_row(r):
                shot(name).mark(who, origin)
    for r in lost.values():
        s = shot(row_label(r))
        s.row = r
        for who, origin in who_in_row(r):
            s.mark(who, origin)
    return list(out.values())


# ---------- проверка ----------

@dataclass
class Finding:
    level: str
    shot: Shot
    people: tuple                                   # cr_id — один (год снимка) или двое (не жили в одно время)
    text: str


def check_shot(shot: Shot, lives, guesses, by_name, places: set[str]) -> tuple[list[Finding], str]:
    """→ (строки отчёта, почему снимок пропущен — или пусто)."""
    # строка описи без файла: её название — не имя снимка, года и слов о виде снимка в нём не ищем
    inf = photo_info.info(shot.name) if shot.path or not shot.row else photo_info.from_row(shot.row)
    file = shot.name if shot.path or not shot.row else ""
    year = photo_info.year(file, inf)
    when = photo_info.year_range(file, year, inf) if year else (None, None)
    what = kind(Shot(file, shot.path), (inf or {}).get("caption", ""))
    people = [(by_name[w], o) for w, o in shot.marks.items() if w in by_name]
    if what in ("могила", "документ"):
        return [], what
    if shot.name in places and not any(o != [MEDIA] or named_in_file(shot.name, p.stem) for p, o in people):
        return [], "место"

    def about(p, origins):
        return f"{p.stem} ({lives[p.id].text}; отметка: {', '.join(origins)})"

    shown = (f"снимок {year}" if when == (year, year) else
             f"снимок {when[0] or '…'}–{when[1] or '…'}") if year else "год снимка не известен"
    out, wrong = [], set()
    for p, origins in people:
        sure = outside(lives[p.id], when)
        why = sure or outside(guesses[p.id], when)
        if why:
            wrong.add(p.id)
            level = GUESS if not sure else LETTER_HINT if what == "письмо" else ERROR
            doubt = "проверить, чьё письмо" if what == "письмо" else "сомнительны эта отметка или год снимка"
            out.append(Finding(level, shot, (p.id,), f"{about(p, origins)} — {why}: {shown}; {doubt}"))
    if what == "письмо":                            # письмо связано с людьми разных поколений — это не общий снимок
        return out, ""
    for i, (a, oa) in enumerate(people):
        for b, ob in people[i + 1:]:
            sure = apart(lives[a.id], lives[b.id])
            if sure or apart(guesses[a.id], guesses[b.id]):
                bad = [p.stem for p in (a, b) if p.id in wrong]
                doubt = f"сомнительна отметка: {bad[0]}" if len(bad) == 1 else "одна из двух отметок сомнительна"
                out.append(Finding(ERROR if sure else GUESS, shot, tuple(sorted((a.id, b.id))),
                                   f"{about(a, oa)} и {about(b, ob)} — не жили в одно время; {shown}; {doubt}"))
    return out, ""


def same_frames(found: list[Finding]) -> list[Finding]:
    """Оригинал и его копии из одной строки описи — один снимок, одна строка отчёта; называем обработанную копию."""
    best: dict[tuple, Finding] = {}
    for f in found:
        frame = (f.shot.row["inv"], f.shot.row["line"]) if f.shot.row else f.shot.name
        old = best.get((frame, f.people))
        copy = f.shot.path and f.shot.path.is_relative_to(paths.PHOTOS_PROCESSED)
        # у копии год бывает только в имени файла — ошибку не прячем за менее строгой строкой
        if old is None or (f.level == ERROR, bool(copy)) > (old.level == ERROR, bool(
                old.shot.path and old.shot.path.is_relative_to(paths.PHOTOS_PROCESSED))):
            best[(frame, f.people)] = f
    return list(best.values())


def run(tree, all_shots: list[Shot], places: set[str]) -> tuple[list[Finding], dict[str, int]]:
    lives = {i: life(p) for i, p in tree.people.items()}
    guesses = {i: guessed(p, lives) for i, p in tree.people.items()}
    by_name = {N(p.stem): p for p in tree.people.values()}
    found, skipped = [], {}
    for s in all_shots:
        got, why = check_shot(s, lives, guesses, by_name, places)
        found += got
        if why:
            skipped[why] = skipped.get(why, 0) + 1
    order = (ERROR, LETTER_HINT, GUESS)
    return sorted(same_frames(found), key=lambda f: (order.index(f.level), f.shot.name, f.people)), skipped


# ---------- «так и есть» ----------

def print_of(shot: Shot) -> str:
    """Чем узнаём снимок: отпечаток картинки; файла нет на диске (или пустышка на GitHub) — пусто."""
    return _photo_decided.key(shot.path) if shot.path and shot.path.exists() and shot.path.stat().st_size else ""


def load_ok() -> list[list[str]]:
    f = paths.PHOTO_ERAS
    if not f.exists():
        return []
    rows = [ln.split("\t") for ln in f.read_text(encoding="utf-8").splitlines()[1:] if ln.strip()]
    return [r for r in rows if len(r) == len(HEAD)]


def is_ok(f: Finding, rows: list[list[str]]) -> bool:
    """Решено ли. Файла на диске нет — отпечаток не снять, тогда узнаём по имени."""
    mine = [r for r in rows if r[1] == " ".join(f.people)]
    if not mine:
        return False
    key = print_of(f.shot)
    return any(r[0] == key if key and r[0] else r[3].split(" · ")[0] == f.shot.name for r in mine)


def say_ok(f: Finding, tree) -> None:
    names = " · ".join([f.shot.name, *(tree.people[i].stem for i in f.people)])
    rows = [r for r in load_ok() if not is_ok(f, [r])]
    rows.append([print_of(f.shot), " ".join(f.people), f"{datetime.date.today():%Y-%m-%d}", names])
    out = paths.PHOTO_ERAS
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join("\t".join(r) for r in [HEAD, *sorted(rows, key=lambda r: r[3])]) + "\n", encoding="utf-8")
    tmp.replace(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quiet", action="store_true", help="только итог")
    ap.add_argument("--ok", nargs="+", metavar=("СНИМОК", "КАРТОЧКА"), help="так и есть: больше не показывать")
    args = ap.parse_args(argv)
    tree = cards.load()
    found, skipped = run(tree, shots(), place_media())
    if args.ok:
        name, *who = map(N, args.ok)
        ids = tuple(sorted(p.id for p in tree.people.values() if N(p.stem) in who))
        hit = next((f for f in found if f.shot.name == name and f.people == ids), None)
        if len(who) not in (1, 2) or len(ids) != len(who) or not hit:
            print("нет такой строки в отчёте: снимок и карточки — точно как в нём, карточек одна или две")
            return 2
        say_ok(hit, tree)
        print(f"записано в {paths.rel(paths.PHOTO_ERAS)}: {name} — {', '.join(who)}: так и есть")
        return 0
    rows = load_ok()
    left = [f for f in found if not is_ok(f, rows)]
    if not args.quiet:
        for f in left:
            print(f"{f.level}: {f.shot.name}: {f.text}")
    count = {lv: sum(f.level == lv for f in left) for lv in (ERROR, LETTER_HINT, GUESS)}
    quiet = ", ".join(f"{k} — {n}" for k, n in sorted(skipped.items()))
    print(f"Люди разных эпох на фото: ошибок {count[ERROR]}, писем под вопросом {count[LETTER_HINT]}, оценок {count[GUESS]}"
          f"; решено «так и есть» {len(found) - len(left)}" + (f"; не проверяли: {quiet}" if quiet else ""))
    return 1 if count[ERROR] else 0


if __name__ == "__main__":
    sys.exit(main())
