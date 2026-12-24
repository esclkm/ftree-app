"""«Ближайшие даты» на главной: data/dates.json — точные дни рождения, смерти и свадеб.

В общем списке (index.json) — только годы, а качать ради блока на главной все файлы людей браузеру незачем. Поэтому дни
собраны в один маленький файл. Кому что показать и кто кому родня, решает приложение (web/src/app/upcoming.ts).

Правила:
- только день, месяц и год без оговорок: «ABT 1935», «1986-02», «1950-05-12 (примерно)» сюда не попадают;
- уверенность: если всё, что в карточке сказано об этой дате, — «низкая», даты здесь нет (так записаны даты из чужих
  деревьев). Наше дерево на MyHeritage (у источника our_tree: true) — не чужое, его ведёт семья: такой дате верим, как и
  при оценке родства (cards/kinship.py). Нет о дате ни слова — верим самой карточке;
- living — по правилу living.py и по годам для подписи: «1912–?» — уже не живой, ему ничего не «исполнится»;
- свадьба — одна строка на пару, пока живы оба и не разведены: вдове или вдовцу «годовщина» ни к чему. День должен быть
  назван в фактах мужа или жены: в файле нет ничего, чего посетитель не прочёл бы на странице человека.
"""
import re

import dates
import living
from cards.notes import as_list, link_target

BIRTH = re.compile(r"(дата )?(рожд|родил)", re.I)
DEATH = re.compile(r"(дата )?(смерт|умер|погиб)", re.I)
WEDDING = re.compile(r"((перв|втор|трет)\w+ )?(брак|свадьба|венчание)\b", re.I)


def exact(g):
    """Точный день по новому стилю или None."""
    return g.a if g and g.kind == "" and g.a and g.a.d and not g.julian and not g.phrase else None


def _written(day):
    """Как этот день пишут в тексте фактов: 05.03.1971, 5.03.1971, 1971-03-05, 5 марта 1971."""
    y, m, d = day.y, day.m, day.d
    return re.compile(rf"(?<!\d)(0?{d}\.0?{m}\.{y}|{day.iso()}|0?{d} {dates.MONTHS_GEN[m - 1]} {y})(?!\d)")


def _about(facts, day):
    """Факты, где назван этот самый день."""
    text = _written(day)
    return [f for f in facts if (f.date and f.date.kind == "" and f.date.a == day) or text.search(f"{f.label} {f.text}")]


def _doubtful(facts, day, label, our):
    """Дата держится только на фактах с низкой уверенностью не из нашего дерева (our — номера его источников). Факт о другом,
    где день просто упомянут («записи не раньше такого-то дня»), даты не портит, а подтвердить может. О дне ни слова —
    смотрим факты о самом событии («рождение: 1927»)."""
    def weak(f):
        return f.confidence == "low" and not any(r.source in our for r in f.refs)
    said = _about(facts, day)
    if any(not weak(f) for f in said):
        return False
    said = [f for f in said if f.date or label.match(f.label)] or [f for f in facts if label.match(f.label)]
    return bool(said) and all(map(weak, said))


def _alive(p, life, born=None):
    """Живой ли. born — от чего считать, когда года рождения нет."""
    return living.is_living(p.born or born, p.died or ("?" if "–" in life[p.id] else None))


def _weddings(tree, life, our):
    """Пары с днём свадьбы: из карточки события или из фактов «брак» с одним днём у обоих."""
    stems = {p.stem: p.id for p in tree.people.values()}
    found = {}
    for e in tree.events:
        if e.get("event_type") == "marriage":
            pair = {stems[t] for t in map(link_target, as_list(e.get("persons"))) if t in stems}
            if len(pair) == 2 and (day := exact(dates.card_or_none(e.get("date")))):
                found.setdefault(frozenset(pair), []).append(day)
    own = {p.id: [d for f in p.facts if WEDDING.match(f.label) and (d := exact(f.date))] for p in tree.people.values()}
    for p in tree.people.values():
        for s in p.spouses:
            found.setdefault(frozenset((p.id, s)), []).extend(d for d in own[p.id] if d in own.get(s, []))
    out = []
    for pair, days in found.items():
        a, b = sorted(pair)
        if pair in tree.divorces or b not in tree.people[a].spouses:
            continue
        facts = tree.people[a].facts + tree.people[b].facts
        sure = [d for d in dict.fromkeys(days) if _about(facts, d) and not _doubtful(facts, d, WEDDING, our)]
        day = min(sure, key=lambda d: d.key(), default=None)  # расписались и венчались в разные дни — один, более ранний
        # год рождения неизвестен — считаем, что на свадьбе было лет 20
        if day and all(_alive(tree.people[x], life, str(day.y - 20)) for x in (a, b)):
            out.append({"a": a, "b": b, "date": day.iso()})
    return sorted(out, key=lambda w: (w["a"], w["b"]))


def collect(tree, life):
    """life — cr_id → годы для подписи (site_data/life.py), те же, что в index.json."""
    our = {s.id for s in tree.sources.values() if s.fm.get("our_tree") is True}
    people = []
    for p in tree.people.values():
        row = {k: day.iso() for k, g, label in (("born", p.born, BIRTH), ("died", p.died, DEATH))
               if (day := exact(g)) and not _doubtful(p.facts, day, label, our)}
        if row:
            people.append({"id": p.id, **row, "living": _alive(p, life)})
    return {"schema": "dates/1", "people": people, "weddings": _weddings(tree, life, our)}
