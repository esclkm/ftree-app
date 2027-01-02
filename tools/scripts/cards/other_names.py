"""Другие имена человека — поле карточки `other_names`, как «Other names» на FamilySearch.

Главное имя одно — `name`. Рядом сколько угодно других, у каждого свой вид:

  name: Иван Ясенев
  other_names:
    - "латинское: Jasieniew"            # одно слово — только фамилия, имя берётся из name: «Иван Jasieniew»
    - "испанское: Juan Jasieniew"       # имя целиком — как записано
    - "паспортное: Ivan Yaseneu"        # только по документу

Латинское имя показывает сайт на польском, испанском и английском, а MyHeritage получает его вместо русской фамилии —
там человек уже записан так. Домашние имена («дед Прокоп») — в `home_names`, прочие написания — в `aliases`.
"""
import re

from .notes import N, as_list

KINDS = ("латинское", "паспортное", "польское", "испанское", "белорусское", "английское", "по мужу")
CYR, LAT = re.compile("[А-Яа-яЁёІіЎў]"), re.compile("[A-Za-zÀ-ž]")
# какое имя показать на языке сайта: своё, потом общее латинское, паспортное и остальные
SITE = {"en": ("английское", "латинское", "паспортное", "испанское", "польское"),
        "pl": ("польское", "латинское", "паспортное", "английское", "испанское"),
        "es": ("испанское",)}            # нет испанского — сайт сам берёт английское
MYHERITAGE = ("латинское", "испанское", "польское", "английское")


def read(fm):
    """→ [(вид, имя)] по порядку карточки; записанное не по правилам пропускает (о нём скажет problems)."""
    out = []
    for x in as_list(fm.get("other_names")):
        kind, sep, text = N(str(x)).partition(":")
        if sep and kind.strip() in KINDS and text.strip():
            out.append((kind.strip(), " ".join(text.split())))
    return out


def problems(fm):
    out = []
    for x in as_list(fm.get("other_names")):
        kind, sep, text = N(str(x)).partition(":") if isinstance(x, str) else ("", "", "")
        kind, text = kind.strip(), text.strip()
        if not sep or not text:
            out.append(f"other_names «{x}» — нужно \"вид: имя\" в кавычках")
        elif kind not in KINDS:
            out.append(f"other_names «{x}» — вид только: {', '.join(KINDS)}")
        elif kind not in ("белорусское", "по мужу") and CYR.search(text):
            out.append(f"other_names «{x}» — {kind} пишется латиницей")
        elif re.search(r"[()\[\]?\d]", text):
            out.append(f"other_names «{x}» — только само имя, без пояснений")
    return out


def full(name, text):
    """Одно слово — фамилия: «Jasieniew» у Ивана Ясенева → «Иван Jasieniew»."""
    words = str(name or "").split()
    return f"{' '.join(words[:-1])} {text}" if len(words) > 1 and len(text.split()) == 1 else text


def forms(name, fm):
    """Все другие имена целиком — для поиска и сверки."""
    return list(dict.fromkeys(full(name, t) for _, t in read(fm)))


def pick(name, fm, kinds):
    """Имя целиком — первого вида из списка, что есть в карточке; нет — None."""
    have = {}
    for k, t in read(fm):
        have.setdefault(k, t)
    return next((full(name, have[k]) for k in kinds if k in have), None)


def site(name, fm):
    """Имена для языков сайта: {"en": "Иван Jasieniew", …} — только те, что есть в карточке."""
    return {lang: n for lang, kinds in SITE.items() if (n := pick(name, fm, kinds))}


def myheritage(name, fm):
    """Имя, под которым человек записан на MyHeritage: с латинской фамилией, если она есть в карточке."""
    return pick(name, fm, MYHERITAGE) or name
