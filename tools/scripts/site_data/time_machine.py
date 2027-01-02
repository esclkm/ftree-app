"""«Машина времени»: data/time.json — кто когда жил, с кем был в паре, где жил, что с ним было и на каких снимках он какого года.

Страница (web/src/app/time/) по выбранным пяти годам решает, кто на экране; здесь — только годы и то, на чём каждый держится.
Выключатель — ftree.toml, [site] time_machine = true; нет строки или false — нет ни файла, ни страницы.

Правила, чтобы не выдумывать (карточки только читаем, ни одна оценка в них не пишется):
- рождение: год из карточки (basis: card); нет — оценка по родне: на 25 лет раньше старшего ребёнка (child), как у супруга (spouse),
  на 25 позже родителя (parent), как у брата или сестры (sibling). Сначала — по тем, у кого год записан; остальные — по уже
  оценённым, цепочкой, и каждый шаг прибавляет SPREAD лет разброса (spread). Спорит с датами его, детей или родителей — оценки нет;
- смерть неизвестна: last — последний год, когда он точно жив; likely — докуда предположительно жив: у кого были дети — до USUAL лет и
  не раньше рождения последнего ребёнка, при примерной смерти — до неё; дальше «судьба неизвестна», а после until (90 лет) его нет.
  Без детей не предполагаем: о многих известно только рождение, они могли умереть в детстве.
  Живых (нет смерти и нет 90 лет) это не касается;
- свадьба: год из факта или события (card); нет — «не позже» рождения первого общего ребёнка (child); нет и его — none;
- возраст на снимке с лицом (photos[].age) — только от года рождения из карточки и всегда промежутком «от — до», см. _age;
- в тексте события нет того, что было позже него: куски с более поздним годом вырезаются (then).
Где был и куда переезжал — whereabouts.py.
Личное: всё проходит через ту же очистку, что файлы людей (Export.text), закрытые паролем снимки сюда не попадают вовсе.
"""
import datetime
import re

import dates
import paths
from cards.notes import as_list, link_target
from . import eras
from .family_dates import BIRTH, DEATH, WEDDING
from .privacy import social_only
from .whereabouts import Whereabouts

GENERATION, OLD = 25, 90
WIDE, WIDE_GUESS = 10, 20   # возраст известен хуже, чем «от и до» в столько лет, — лица не сравниваем; второе — если год оценила программа
SPREAD, USUAL, PARENT_AGE = 10, 60, 14
FILE = "time.json"

# факт с датой, но не о жизни человека: о снимке, странице в соцсети, имени, родстве
ABOUT_RECORD = re.compile(r"(снимок|фото|профиль|ссылка|заметка|родств|фамили|имя|возраст|кто\b|крёстн|поручител|датировка|как его|как её)", re.I)
DAY_WORDS = re.compile(rf"\d|({'|'.join(dates.MONTHS_RU + dates.MONTHS_GEN)})\b", re.I)  # «12 мая», «июль» — в самой дате или к ней
KINDS = (("birth", r"(рождение|родил(ся|ась))(?! (сын|доч|внук|внуч|реб|дет|перв|втор|трет|млад|старш|близн|двойн))"),
         ("death", r"(смерть|умер(ла)?|погиб(ла)?|скончал|похорон)(?! (сын|доч|муж|жен|отц|мат|брат|сест|ребёнк))"),
         ("child", r"(рождение|родил(ся|ась|ись|а)?) (сын|доч|реб|дет|перв|втор|трет|млад|старш|близн|двойн)"),
         ("wedding", r"(брак|свадьба|венчани|венчал|женил(ся|ась)|женитьба|вышла замуж|замужество|расписал)"),
         ("work", r"(работ|служ(ба|ил)|учёба|учи(лся|лась|тся)|школа|класс\b|институт|техникум|училище|образование|должность|назначен|принят"
                  r"|поступил|окончил|машинист|учител|врач|мастер|инженер|призван|армия|занятие|профессия|уволен|перевед)"))
KINDS = tuple((k, re.compile(r"[\W\d_]*" + rx, re.I)) for k, rx in KINDS)
YEAR = re.compile(r"(?<!\d)(1[6-9]\d\d|20\d\d)(?!\d)")
LATER = re.compile(r"\b(позже|позднее|впоследствии|спустя|будущ\w+|через (?:\S+ )?(?:год|года|лет)\b|później|przyszł\w+|más tarde|futur[oa]s?\b"
                   r"|later\b|future\b)", re.I)


def enabled():
    v = paths.tree_conf("site.time_machine", False)
    if type(v) is not bool:
        raise SystemExit(f"ftree.toml: [site] time_machine = {v!r} — нужно true или false")
    return v


# ---------- текст, каким он был тогда ----------

def _late(s, year):
    return bool(LATER.search(s)) or any(int(y) > year for y in YEAR.findall(s))


_LINK = re.compile(r"\[([^\]]*)\]\((?:person|place):[^)\s]+\)")
_FILE_LINK = re.compile(r"\[([^\]]*)\]\((?!person:|place:)[^)\s]*\)")


MARKS = re.compile("[\u2600-\u27bf\u2b50\ufe0f\U0001f300-\U0001faff]")   # пометки исследователя: ⭐ важное, ✓ проверено, 🟡 под вопросом
NOTE = re.compile(r"\s*\([^()]*`\[[^`]*\]`[^()]*\)")   # «(датировка `[вывод проекта]`)» — как исследователь пришёл к дате
REFERENCE = re.compile(r"\s*\(\s*(?:[АA]\d\d\b|Аудио \d|Audio \d|Doc ?\d|зап\. ?\d)[^()]*\)")   # «(А08, 50:40)» — минута записи, номер страницы архива


def then(text, year):
    """Текст события без того, что было после года year: «служил на заставе (умер в 1980)» → «служил на заставе». Режем скобками и
    предложениями; ссылку не рвём. Год при имени тёзки — «[Анна (1950)](…)» — тоже позднее знание, убираем его из подписи."""
    kept = []

    def hide(m):
        kept.append(m[0].replace(m[1], re.sub(r"\s*\(([^()]*)\)", lambda x: "" if _late(x[1], year) else x[0], m[1]), 1))
        return f"\x00{len(kept) - 1}\x00"

    def show(s):
        return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m[1])], s)
    s = REFERENCE.sub("", NOTE.sub("", MARKS.sub("", re.sub(r"\[\[[^\]|]*\|", "", text).replace("[[", "").replace("]]", ""))))
    s = _FILE_LINK.sub(r"\1", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s))   # снимок в тексте — убрать, от ссылки на файл и сайт — слова
    s = re.sub(r"`\[[^`]*\]`", "", _LINK.sub(hide, s))
    while (cut := re.sub(r"\s*[(⟨]([^()⟨⟩]*)[)⟩]", lambda m: "" if _late(show(m[1]), year) else "\x01" + m[0].replace("(", "\x02").replace(
            ")", "\x03").replace("⟨", "\x04").replace("⟩", "\x05"), s)) != s:
        s = cut
    s = s.translate({1: None, 2: "(", 3: ")", 4: "⟨", 5: "⟩"})
    parts = re.split(r"(;\s+|(?<=[.!?])\s+(?=[«\"A-ZА-ЯЁ\x00*]))", s)
    out = ""
    for i in range(0, len(parts), 2):
        if parts[i].strip() and not _late(show(parts[i]), year):
            out += (parts[i - 1] if i and out else "") + parts[i]
    out = show(out)
    if out.count("**") % 2:   # вырезали половину жирного
        out = out.replace("**", "")
    return _tidy(out)


def _tidy(s):
    """Хвосты вырезанного: «(; годы — )», «(, разв. 5)», «(книга:)», пустые скобки и кавычки, знак в конце строки."""
    old = None
    while s != old:
        old = s
        s = re.sub(r"[;,]\s*[^;,()]*\s[—–-]\s*\)", ")", s)          # «; годы — )» — слово без ответа ни к чему
        s = re.sub(r"\(\s*[,;:.—–]+\s*", "(", s)
        s = re.sub(r"(?:[,;:\s]|\s[—–-])+\)", ")", s)
        s = re.sub(r"\*\(\s*\)?\*|\(\s*\)|«\s*»|\*\*\s*\*\*", "", s)
    return re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", s)).strip(" ;:,—–")


def _brief(s, limit=280):
    """Не длиннее limit знаков, по слову; ссылку [подпись](вид:номер) не рвём."""
    if len(s) <= limit:
        return s
    end = limit
    for m in _LINK.finditer(s):
        if m.start() < end < m.end():
            end = m.start()
    s = s[:end].rsplit(" ", 1)[0]
    opened = []
    for i, c in enumerate(s):
        if c == "(":
            opened.append(i)
        elif c == ")" and opened:
            opened.pop()
    if opened and opened[0] > limit // 2:   # скобка не закрылась — без неё
        s = s[:opened[0]]
    if s.count("**") % 2:
        s = "".join(s.rsplit("**", 1))
    return s.rstrip(" ,;:—–(«*" if not s.endswith("**") else " ") + "…"


# ---------- годы жизни ----------

def _born_card(p):
    return p.born.first_year if p.born and p.born.first else None


def _died(p):
    """Последний возможный год смерти; «после 1945» — года нет."""
    return p.died.last_year if p.died and p.died.first and p.died.kind != "AFT" else None


def _born_by_kin(p, people, known):
    """[(год, basis, номер родственника)] — оценки по родне с известным годом (known: {номер: год}), сначала самая надёжная."""
    def years(ids):
        return sorted((known[i], i) for i in ids if i in known)
    out = [(y - GENERATION, "child", i) for y, i in years(p.children)[:1]]
    out += [(known[i], "spouse", i) for i in p.spouses if i in known][:1]
    out += [(y + GENERATION, "parent", i) for y, i in years(p.father + p.mother)[-1:]]   # младший из родителей: от старшего вышло бы рано
    if kin := years({i for par in p.father + p.mother for i in people[par].children if i != p.id}):
        y, i = kin[len(kin) // 2]
        out.append((y, "sibling", i))
    return out


def ages(people):
    """{cr_id: возрасты [от, до] на снимках с лицом} — в index.json, чтобы страница знала, есть ли что сравнивать, без time.json"""
    found = {p["id"]: sorted({tuple(x["age"]) for x in p.get("photos", []) if "age" in x}) for p in people}
    return {i: [list(a) for a in rows] for i, rows in found.items() if rows}


class TimeMachine:
    def __init__(self, ex, today=None):
        self.ex, self.tree, self.people = ex, ex.tree, ex.tree.people
        self.today = today or datetime.date.today().year
        self.states, self.state_no = [], {}
        self.pairs, self.where = self._pairs(), Whereabouts(ex.tree)
        self.wed = {}
        for w in self.pairs:
            if w["basis"] == "card":
                for i in (w["a"], w["b"]):
                    self.wed.setdefault(i, []).append(w["year"])

    # ---------- пары ----------

    def _weddings(self):
        """{пара: дата}: карточки событий, затем факты «брак» — где назван супруг (ссылкой) или он один."""
        stems, found = {p.stem: p.id for p in self.people.values()}, {}

        def add(a, b, g):
            if g and g.first and b in self.people[a].spouses:
                old = found.get(frozenset((a, b)))
                if not old or (old.approx, old.first.key()) > (g.approx, g.first.key()):
                    found[frozenset((a, b))] = g
        for e in self.tree.events:
            if e.get("event_type") == "marriage":
                pair = sorted({stems[t] for t in map(link_target, as_list(e.get("persons"))) if t in stems})
                if len(pair) == 2:
                    add(*pair, dates.card_or_none(e.get("date")))
        for p in self.people.values():
            rows = [(f.date, f.text) for f in p.facts if WEDDING.match(f.label) or dict(KINDS)["wedding"].match(f.text)]
            for g, text in rows:
                named = [stems[t] for t in map(link_target, re.findall(r"\[\[[^\]]+\]\]", text)) if t in stems]
                mates = [s for s in p.spouses if s in named] or (p.spouses if len(p.spouses) == 1 and not named else [])
                if len(mates) == 1:
                    add(p.id, mates[0], g)
        return found

    def _pairs(self):
        wed, out = self._weddings(), []
        for p in self.people.values():
            for s in p.spouses:
                if p.id > s:
                    continue
                pair, q = frozenset((p.id, s)), self.people[s]
                kids = [y for c in p.children if c in q.children and (y := _born_card(self.people[c]))]
                row = {"a": p.id, "b": s, "basis": "none"}
                if g := wed.get(pair):
                    row |= {"basis": "card", "year": g.first_year, "date": g.card(), "approx": g.approx or None}
                    if g.kind == "BEF" and kids and min(kids) < g.first_year:
                        row |= {"basis": "child", "year": min(kids), "date": None, "approx": None}
                elif kids:
                    row |= {"basis": "child", "year": min(kids)}
                if pair in self.tree.divorces:
                    row |= {"divorced": True, "to": self.tree.divorces[pair]}
                out.append({k: v for k, v in row.items() if v is not None})
        return out

    # ---------- события ----------

    def _event(self, g, text, tr, label="", where="", low=False):
        """Строка события или None, если после очистки от позднего ничего не осталось. text, tr, where — уже через очистку личного."""
        first, last = g.first_year, g.last_year
        kind = next((k for k, rx in KINDS if rx.match(label or text)), None) or next((k for k, rx in KINDS if rx.match(text)), None)
        head = "" if not label or DAY_WORDS.match(label) or _late(label, first) else label
        out = {"from": first, "to": last if last != first else None, "date": g.card(), "kind": kind,
               "where": where if where and not _late(where, first) else None, "low": low or None}
        words = [w for w in (g.phrase,) if w and not _late(w, first)]
        if words:
            out["words"] = words[0]
        if not (now := then(text, first)):
            return None
        out["text"] = _brief(f"{head}: {now}" if head else now)
        if last != first and (whole := then(text, last)) != now:   # промежуток кончился — можно и то, чем он кончился
            out["whole"] = _brief(f"{head}: {whole}" if head else whole)
        out["tr"] = {lang: _brief(t) for lang, x in tr.items() if (t := then(x, first))} or None
        return {k: v for k, v in out.items() if v is not None}

    def _lines(self, p):
        """«Линия жизни»: строки, как в биографии, и они же после очистки личного."""
        bio = self.ex.extras.biography(p.id)
        return (bio["lifeline"], self.ex.lifeline(bio["lifeline"])) if bio else ([], [])

    def events(self, p):
        """Что с ним было: «Линия жизни», а у кого её нет — факты с датой. Рождение и смерть — отдельно (born, died)."""
        out, clean = [], self.ex.text
        bio, (_, lines) = self.ex.extras.biography(p.id), self._lines(p)
        if lines:
            tr = {lang: rows for lang, x in bio["tr"].items() if len(rows := self.ex.lifeline(x[3], ru=False)) == len(lines)}
            for i, row in enumerate(lines):
                try:
                    g = dates.parse_ru(bio["lifeline"][i][0])
                except dates.DateError:
                    continue
                if g.first:
                    out.append(self._event(g, row["text"], {k: rows[i]["text"] for k, rows in tr.items()}, where=row.get("where", "")))
        else:
            for f in p.facts:
                if not f.date or not f.date.first or ABOUT_RECORD.match(f.label) or BIRTH.match(f.label) or DEATH.match(f.label) \
                        or social_only(f.text):   # профиль в соцсети — только своим, как и в файле человека
                    continue
                tr = {k: clean(v["text"]) for k, v in self.ex.extras.fact_tr(f).items() if v.get("text")}
                out.append(self._event(f.date, clean(f.text), tr, clean(f.label) if f.label else "", low=f.confidence == "low"))
        died = _died(p)
        # «Рождение Анны» в линии жизни матери — о ребёнке, а не о ней: своё — только в год своего рождения или смерти
        own = {"birth": _born_card(p), "death": died}
        out = [e for e in out if e and not (died and e["from"] > died)]
        out = [e for e in out if e.get("kind") not in own or
               own[e["kind"]] and not e["from"] - 1 <= own[e["kind"]] <= e.get("to", e["from"]) + 1]
        out = [e for e in out if not own["birth"] or e["from"] >= own["birth"]]   # «родился (оценка: 1947–58)» и жизнь родителей до него
        for e in out:
            if e.get("kind") in own:
                e.pop("kind")
        return sorted(out, key=lambda e: dates.parse_card(e["date"]).first.key())

    # ---------- где был ----------

    def whereabouts(self, p):
        """(places, moves) человека — whereabouts.py; колонка «Где» и слова строки — после той же очистки личного, что и события."""
        rows = []
        for (when, *_), row in zip(*self._lines(p)):
            try:
                rows.append((dates.parse_ru(when), row.get("where", ""), row["text"]))
            except dates.DateError:
                continue
        return self.where.of(p, rows, _late)

    def eras(self, people):
        """Государства мест, которые названы у людей: {место: [[с какого года, номер в states]]}."""
        spots = [s for p in people for s in p.get("places", []) + [s for m in p.get("moves", []) for s in (m["a"], m["b"])]]
        first = min((s["from"] for p in people for s in p.get("places", [])), default=self.today)
        out = {}
        for place in sorted({s["place"] for s in spots if "place" in s}):
            for y in range(first, self.today + 1):
                n, rows = self._state(place, y), out.setdefault(place, [])
                if n is not None and (not rows or rows[-1][1] != n):
                    rows.append([y, n])
        return {k: v for k, v in out.items() if v}

    def _state(self, place, y):
        era = self.ex.extras.state_at(place, y)
        if not era:
            return None
        if era not in self.state_no:
            self.state_no[era] = len(self.states)
            self.states.append(eras.translate(self.ex.text.clean(era)))
        return self.state_no[era]

    # ---------- годы ----------

    def _seen(self, p, events, places):
        """Годы, когда он точно жив, по порядку."""
        seen = [y for e in events if not e.get("low") for y in (e["from"], e.get("to", e["from"]))]
        seen += [y for s in places if s["basis"] != "ev_death" for y in (s["from"], s["from"] if s.get("approx") else s.get("to", s["from"]))]
        seen += self.wed.get(p.id, []) + [y for c in p.children if (y := _born_card(self.people[c]))]
        exact = _died(p)
        return sorted(y for y in seen if not exact or y <= exact)

    def estimate(self, seen):
        """Год рождения без записи — по родне, цепочкой: {номер: {year, basis, by, spread}}. seen — {номер: годы, когда жив}."""
        known = {i: y for i, p in self.people.items() if (y := _born_card(p))}
        self.years, out, step = known, {}, 0

        def fits(p, y):
            exact = _died(p)
            return y <= min(seen[p.id], default=y) and (not exact or y <= exact) \
                and all(known[c] - y >= PARENT_AGE for c in p.children if c in known) \
                and all(y - known[x] >= PARENT_AGE for x in p.father + p.mother if x in known)
        while True:
            step += 1
            new = {}
            for i, p in self.people.items():
                if i not in known and (got := next((g for g in _born_by_kin(p, self.people, known) if fits(p, g[0])), None)):
                    new[i] = dict(zip(("year", "basis", "by"), got)) | {"spread": SPREAD * step}
            if not new:
                return out
            out |= new
            known |= {i: x["year"] for i, x in new.items()}

    def _likely(self, p, born, last, died):
        """Докуда предположительно жив (правило — в шапке) или None."""
        if died and died.kind not in ("AFT", "BEF"):
            return died.first_year
        if not born or not p.children:
            return None
        year = max([born + USUAL, last, *(self.years[c] for c in p.children if c in self.years)])
        return min(year, died.last_year) if died and died.kind == "BEF" else year

    # ---------- человек ----------

    def person(self, p, events, places, moves, seen, guess):
        out = {"id": p.id}
        born = _born_card(p)
        died = p.died if p.died and p.died.first else None
        exact = _died(p)
        if born:
            place = {"place": p.birth_place} if p.birth_place else {}
            out["born"] = {"year": born, "basis": "card", "date": p.born.card(), **({"approx": True} if p.born.approx else {}), **place}
        elif guess:
            born = guess["year"]
            out["born"] = {**guess, "approx": True}
        if exact:
            out["died"] = {"year": exact, "date": died.card(), **({"approx": True} if died.approx else {}),
                           **({"place": p.death_place} if p.death_place else {})}
        # нет смерти, но подпись «1950–?» — о смерти знаем, года нет; старше 90 — тоже не считаем живым
        gone = "–" in self.ex.life.get(p.id, "")
        if not died and not gone and born and born > self.today - OLD:
            out["living"] = True
        elif not exact or died.approx:
            last = max([*seen, *([died.first_year] if died and died.kind == "AFT" else []), *([born] if born else [])], default=None)
            if last:
                out["last"] = min(last, exact or last)
                if (likely := self._likely(p, born, last, died)) and likely > out["last"]:
                    out["likely"] = likely
            if not exact and (born or seen):
                out["until"] = max((born or min(seen)) + OLD, last, out.get("likely", 0))
        if not born and seen:
            out["seen"] = [min(seen), max(seen)]
        photos = [self._photo(p, x) for x in self.ex.extras.portraits(p.id)]
        return {**out, **{k: v for k, v in (("places", places), ("moves", moves), ("events", events), ("photos", photos),
                                                 ("shots", self._shots(p, exact))) if v}}

    def _photo(self, p, x):
        w = x.when
        age = self._age(p, w.lo, w.hi, WIDE_GUESS if w.guess else WIDE) if w else None
        return {"url": x.url, **(w.fields() if w else {}), **{k: v for k, v in (("age", age), ("whole", x.whole), ("box", x.box)) if v}}

    def _age(self, p, first, last, wide):
        """Сколько ему на снимке, снятом с года first по год last: [от, до]; сравнивать нельзя — None. Год рождения — только из
        карточки, «до 1900» и «после 1900» не годятся. Годы до рождения, после смерти и ещё не наступившие из промежутка вычитаем: «1960-е»
        у рождённого в 1964 — от 0 до 5 лет; не осталось ничего — снимок не о нём. Промежуток шире wide лет ничего не говорит о лице."""
        if not first or not last:   # год открыт с одной стороны («до 1965») — сколько ему лет, не сказать
            return None
        if not (p.born and p.born.first) or p.born.kind not in ("", "ABT", "CAL", "EST", "BET"):
            return None
        first, last = max(first, p.born.first_year), min(last, _died(p) or self.today, self.today)
        if first > last:
            return None
        age = [max(first - p.born.last_year, 0), last - p.born.first_year]
        return age if age[1] - age[0] <= wide else None

    def _shots(self, p, died):
        """Снимки с ним целиком, только из его жизни: место съёмки в наши дни и похороны — не о том, каким он был."""
        out = []
        for url, w, maybe in self.ex.extras.shots(p.id):
            if (w.hi or w.year) >= (_born_card(p) or 0) and (not died or (w.lo or w.year) <= died):
                about = then(self.ex.text((self.ex.extras.photo_info(url) or {}).get("caption", "")), w.hi or w.year)
                out.append({"url": url, **w.fields(), **({"unsure": True} if maybe else {}),
                            **({"text": _brief(about)} if about else {})})
        return out

    def collect(self):
        known = {i: (self.events(p), *self.whereabouts(p)) for i, p in self.people.items()}
        seen = {i: self._seen(self.people[i], events, places) for i, (events, places, _) in known.items()}
        guess = self.estimate(seen)
        people = [self.person(p, *known[i], seen[i], guess.get(i)) for i, p in self.people.items()]
        return {"schema": "time/1", "people": people, "pairs": self.pairs, "eras": self.eras(people), "states": self.states}
