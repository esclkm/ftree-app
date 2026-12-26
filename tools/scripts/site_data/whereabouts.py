"""«Машина времени», «Кто где был»: места и переезды человека по годам — из карточек, домов и колонки «Где» его «Линии жизни».

Отличие от «Мест и эпох» (person_stays): там дом тянется до следующего, здесь каждая запись — только свои годы. Дальше прошлую запись
переносит страница, и всегда с пометкой «предположительно» и годом записи.

places — где был: {from, to?, place | name, at?, kind, basis, unsure?}
  place — населённый пункт (дом, улица, больница — внутри него, сам адрес — в at); name — место без карточки, только словами;
  kind: home — жил (только такую запись можно переносить на соседние годы), was — был, temp — отъезд: служба, фронт, работа, эвакуация;
  basis — на чём держится: ev_… (рождение, место жительства, родился ребёнок …) или line — «Линия жизни»;
  approx — год примерный; unsure — место в источнике под вопросом, или отец там, где родился его ребёнок.
moves — откуда и куда: {from, to?, a, b, kind, basis, approx?, unsure?}; kind: move — переезд, temp — временный отъезд, back — вернулся.
  Только когда порядок ясен: в колонке «Где» стоит «А → Б» или начался записанный срок жизни в новом месте, а прежнее известно не дальше чем
  за NEAR лет. kind — только если вид пути прямо назван в самой строке; иначе его нет, и страница пишет просто «А → Б, год». Рождение ребёнка
  или запись в документе в другом месте — не переезд.
"""
import re

import dates
from cards.notes import as_list, link_target

NEAR, WIDE = 10, 10   # прежнее место старше — путь неясен; «между» шире — год не говорит ничего
WIDE_TYPES = ("country", "region")
INSIDE = ("house", "street", "hospital", "church", "school", "university", "cemetery", "district", "river")   # часть населённого пункта
EVENTS = {"residence": "home", "war": "temp", "occupation": "temp", "education": "temp", "marriage": "was", "custom": "was", "kin": "was",
          "migration": "was"}

STAY = 5
ROUGH = ("ABT", "CAL", "EST", "BET")
AWAY = re.compile(r"служил|служб[ауы]|\bпризван|фронт|арми[юия]|воева|\bплен|лагер|высыл|угна|принудительн|эвакуа|беженств|окруж[её]н|заработки|в гост"
                  r"|командиров", re.I)
BACK = re.compile(r"\bверну(?:л|вш)|(?<!его )(?<!её )(?<!их )возвращ|\bобратно\b|демобилиз", re.I)
TEMP = re.compile(AWAY.pattern + r"|временно|погост|пожила у|навеща|ездил|ездит\b|приезжал|\bна \d+ (?:дн|недел|месяц)", re.I)
STUDY = re.compile(r"учи(?:ть|л)|поступ(?:ил|ает)|училищ|институт|университет", re.I)   # уехал учиться: насовсем или нет, не сказано
MOVE = re.compile(r"пере(?:ех|ез[жд]|вёз|вез|сел|бра)|уезжа|уехал|ув[её]з|увоз|уплыва|навсегда|купил хутор|забрал", re.I)
_LINK = re.compile(r"\[([^\]]*)\]\(place:([^)\s]+)\)(\s*\?)?")
_NAME = re.compile(r"(?:г\. |д\. )?([A-ZА-ЯЁ][^,:;«»\[\]()?]{1,40})(\?)?")


def kind_of(text):
    """Чем был путь «А → Б», если это прямо сказано в строке; нет — None: путь покажем без вида. Учёба и работа ещё не значат «на время»."""
    text = re.sub(r"«[^»]*»|\([^()]*\)", "", text)   # чужие слова в кавычках и пояснения в скобках — не о самом пути
    return "back" if BACK.search(text) else "move" if re.search(r"навсегда|^\W*переезд|переезжает|переехал", text, re.I) else \
        "temp" if TEMP.search(text) else "move" if MOVE.search(text) and not STUDY.search(text) else None


def steps(where):
    """Колонка «Где»: «[А](place:1)? → Б» → [[({"place": "1"}, True)], [({"name": "Б"}, False)]] — шаги пути, в шаге — места."""
    out = []
    for part in where.split("→"):
        found = [({"place": m[2]}, bool(m[3])) for m in _LINK.finditer(part)]
        for word in re.sub(r"\([^()]*\)", "", _LINK.sub("", part)).split(","):
            if m := _NAME.fullmatch(word.strip()):
                found.append(({"name": m[1].strip()}, bool(m[2])))
        out.append(found)
    return out


class Whereabouts:
    def __init__(self, tree):
        self.tree, self.places = tree, tree.places
        stems = {p.stem: p.id for p in tree.people.values()}
        places = {p.stem: p.id for p in tree.places.values()}
        self.events, self.homes = {}, {}
        for e in tree.events:
            spot, kind = places.get(link_target(e.get("place") or "")), e.get("event_type")
            if spot and kind in EVENTS and (g := dates.card_or_none(e.get("date"))):
                for who in {stems[t] for t in map(link_target, as_list(e.get("persons"))) if t in stems}:
                    self.events.setdefault(who, []).append((g, spot, "ev_custom" if kind == "migration" else f"ev_{kind}", EVENTS[kind]))
        for house, folk in tree.residents.items():
            for r in folk:
                if r.date:
                    self.homes.setdefault(r.person, []).append((r.date, house, "ev_residence", "home"))

    def town(self, place):
        """Дом, улица, больница → населённый пункт."""
        seen = set()
        while place not in seen and (p := self.places[place]).type in INSIDE and p.parent in self.places:
            seen.add(place)
            place = p.parent
        return place

    def spot(self, x):
        if "name" in x or x["place"] not in self.places:
            return x if "name" in x else None
        town = self.town(x["place"])
        return {"place": town, **({"at": x["place"]} if town != x["place"] else {})}

    def _up(self, place):
        out = []
        while place in self.places and place not in out:
            out.append(place)
            place = self.places[place].parent
        return out

    def same(self, a, b):
        """Одно место или страна и город в ней — не переезд. Деревня рядом с городом, даже записанная внутри него, — другое место."""
        if "name" in a or "name" in b:
            return a.get("name") == b.get("name")
        return a["place"] == b["place"] or any(up in self._up(x) and self.places[up].type in WIDE_TYPES for up, x in ((a["place"], b["place"]), (b["place"], a["place"])))

    @staticmethod
    def years(g):
        """(с, по, год неточный?) или None: «до», «после» и слова без года не говорят, когда он там был."""
        if not g or not g.first or g.kind in ("BEF", "AFT", "TO", "PHRASE") or g.kind == "BET" and g.last_year - g.first_year > WIDE:
            return None
        return g.first_year, g.last_year, g.kind in ROUGH

    def cards(self, p):
        """Записи карточек: [(дата, место, basis, kind, под вопросом?)]"""
        out = [(p.born, p.birth_place, "ev_birth", "home", False), (p.died, p.death_place, "ev_death", "was", False)]
        for c in map(self.tree.people.get, p.children):
            out.append((c.born, c.birth_place, "ev_child", "home", p.sex == "M"))
        return out + [(*x, False) for x in self.events.get(p.id, []) + self.homes.get(p.id, [])]

    def of(self, p, lines, late):
        """→ (places, moves). lines — [(дата, где, что)] «Линии жизни» после очистки личного; late(текст, год) — есть ли в нём позднее."""
        rows, legs = [], []
        away, loops = set(), set()   # пути, где слова прямо говорят об отъезде (служба, лагерь, эвакуация); пути туда и обратно

        def flags(rough, unsure):
            return {**({"approx": True} if rough else {}), **({"unsure": True} if unsure else {})}

        def add(x, y0, y1, kind, basis, rough, unsure):
            if s := self.spot(x):
                rows.append({"from": y0, **({"to": y1} if y1 != y0 else {}), **s, "kind": kind, "basis": basis, **flags(rough, unsure)})
        starts = []
        for g, place, basis, kind, unsure in self.cards(p):
            if place in self.places and (ys := self.years(g)):
                add({"place": place}, *ys[:2], kind, basis, ys[2], unsure)
                if basis == "ev_residence" and g.kind in ("FROM", "EST", "ABT", "CAL"):
                    starts.append((ys[0], self.spot({"place": place}), g.kind != "FROM"))
        for g, where, text in lines:
            if not (ys := self.years(g)) or not where or late(where, ys[0]):
                continue
            path, (y0, y1, rough) = steps(where), ys
            if len(path) == 1:
                kind = "home" if re.match(r"\W*(родил|рождение)", text, re.I) else "temp" if AWAY.search(f"{where} {text}") else "was"
                for x, q in path[0]:
                    add(x, y0, y1, kind, "line", rough, q)
                continue
            how, loop = kind_of(text), len(path) > 2 and [x for x, _ in path[0]] == [x for x, _ in path[-1]]
            span = y1 > y0 and (g.kind == "BET" or how == "move")   # «1941–1943, переехал»: когда именно, не сказано
            for i, step in enumerate(path):
                first, last = i == 0, i == len(path) - 1
                kind = {"move": "home" if last else "was", "temp": "was" if first else "temp", "back": "home" if last else "temp" if first else "was", None: "was"}[how]
                if loop:   # съездил и вернулся
                    kind = "was" if first or last else "temp"
                for x, q in step:   # срок пути — о том, куда приехал; откуда уехал — только его начало
                    add(x, y0, y0 if first and not span else y1, kind, "line", rough or span, q)
                if i and len(step) == len(path[i - 1]) == 1:
                    (a, qa), (b, qb) = path[i - 1][0], step[0]
                    a, b = self.spot(a), self.spot(b)
                    if a and b and not self.same(a, b):
                        legs.append({"from": y1 if loop and last and not span else y0, **({"to": y1} if span else {}), "a": a, "b": b, "kind": ("back" if last else "temp") if loop else how if how != "back" or last else None,
                                     "basis": "line", **flags(rough or span, qa or qb)})
                        away |= {id(legs[-1])} if AWAY.search(text) else set()
                        loops |= {id(legs[-1])} if loop else set()
        # «А → Б» без слов, но с этого года там записан его дом — переезд
        for leg in legs:
            if not leg["kind"] and any(abs(y - leg["from"]) <= 1 and self.same(b, leg["b"]) for y, b, _ in starts):
                leg["kind"] = "move"
                leg.pop("to", None)
        homes = sorted((r for r in rows if r["kind"] == "home"), key=lambda r: r.get("to", r["from"]))
        for y, b, rough in sorted(starts, key=lambda x: (x[0], str(x[1]))):
            if any((rough or self.same(x["b"], b)) and abs(x["from"] - y) <= 1 for x in legs):
                continue
            before = [r for r in homes if r["from"] < y]
            a = before and max(before, key=lambda r: (min(r.get("to", r["from"]), y), r["from"]))
            left = a and a.get("to", a["from"])
            # между прежним домом и новым был где-то ещё — откуда приехал, неясно
            other = a and any(left < r.get("to", r["from"]) and r["from"] <= y and not self.same(r, a) and not self.same(r, b) for r in rows)
            if a and not self.same(a, b) and not other and y - NEAR <= left <= y + 1:
                legs.append({"from": y, "a": {k: a[k] for k in ("place", "name", "at") if k in a}, "b": b, "kind": "move", "basis": "ev_residence",
                             **flags(rough, False)})
        for leg in legs:   # уехал — и там же записан его дом: лагерь или служба до STAY лет — отъезд, иначе — переезд
            for r in homes if leg["kind"] == "temp" and id(leg) not in loops else ():
                if abs(r["from"] - leg["from"]) <= 1 and r["place"] == leg["b"].get("place"):
                    if id(leg) in away and r.get("to", r["from"]) - r["from"] <= STAY:
                        r["kind"] = "temp"
                    else:
                        leg["kind"] = "move"
        homes = [r for r in homes if r["kind"] == "home"]
        for r in rows:   # работа и школа там же, где дом, — не отъезд
            home = max((h for h in homes if h["from"] <= r["from"]), key=lambda h: h["from"], default=None)
            if r["kind"] == "temp" and home and self.same(home, r):
                r["kind"] = "was"
        born, died = (p.born.first_year if p.born and p.born.first else 0), (p.died.last_year if p.died and p.died.first and p.died.kind != "AFT" else 9999)
        rows = [r for r in rows if born <= r["from"] <= died]
        legs = [x for x in legs if born <= x["from"] <= died]
        for r in rows:
            if r.get("to", 0) > died:
                r["to"] = died
        legs = [{k: v for k, v in x.items() if v is not None} for x in legs]
        return self._merge(rows), sorted(legs, key=lambda x: x["from"])   # в одном году — порядок «Линии жизни»

    @staticmethod
    def _merge(rows):
        """Повтор — не новая запись: то же место внутри уже записанных лет (ребёнок родился там, где семья и жила)."""
        def spot(r):
            return r.get("place"), r.get("name")
        out = []
        rank = {"home": 0, "was": 1, "temp": 2}
        for r in sorted(rows, key=lambda r: (r["from"] - r.get("to", r["from"]), "unsure" in r, "approx" in r, rank[r["kind"]], r["from"], r["basis"], str(r))):
            if not any(spot(x) == spot(r) and x["from"] <= r["from"] and x.get("to", x["from"]) >= r.get("to", r["from"])
                       and rank[x["kind"]] <= rank[r["kind"]] and all(k not in x or k in r for k in ("approx", "unsure")) for x in out):
                out.append(r)
        return sorted(out, key=lambda r: (r["from"], r.get("to", r["from"]), str(spot(r))))
