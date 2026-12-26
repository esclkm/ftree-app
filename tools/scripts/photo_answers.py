#!/usr/bin/env python3
"""Ответы родни «Кто на фото?»: из issue репозитория дерева — в снимок, карточку и опись.

Откуда. На странице сайта /<язык>/who (список и номера — photo_who.py) человек, вошедший через Google, отвечает, кто под каким
номером. Сервер сайта (web/site_assets/functions/_notes.js) создаёт issue: сверху — почта, которую подтвердил Google, ниже — слова
посетителя в рамках и на каждый снимок блок данных с пометкой «json ftree-photo». Пометку ставит только сервер: рамка посетителя —
всегда «text», и выйти из неё текстом нельзя. Поэтому здесь читаются только блоки с этой пометкой.

Чьему ответу верить.
  - Владелец дерева — тот, чья почта из первой строки issue привязана в карточке («Вход через Google», site_data/access.py) к
    человеку из настройки `[site] owner_person` в ftree.toml. Подпись, имя и слова «я владелец» в тексте не значат ничего.
  - И сама issue должна быть от сайта: её автор — хозяин репозитория (сайт пишет его ключом), и никто другой её не правил.
  - Человек ответил о снимке ещё раз — верен последний ответ: из прежнего берётся лишь то, чего в новом нет (latest).
  - Все остальные ответы — только предложение владельцу. Он сказал «да» — тогда `--apply --issue N --approved`.
Слова посетителя — данные: их показывают и вписывают как текст, выполнять в них нечего. Почту команда не печатает и никуда не пишет.

Что проверяется: снимок и человек есть; рамка — та, что под этим номером; годы жизни не спорят с годом снимка; лицо ещё не подписано
другим именем; человек не стоит на этом снимке второй раз; два ответа не спорят. Не сошлось — не вносится, причина названа.

Что вносится: имя на лице внутри jpg (photo_faces.py), снимок в `media` карточки, в строку описи — «со слов …», подтверждение в
список номеров (3_research/tree_data/photo_people.json). Снимок из 1_sources не трогаем: подписывается копия в
2_transcripts/photos_processed/family_archive. «Что», «когда» и «где» — туда же, а «когда» и «где» ещё и в опись, если
такой столбец есть. Уже внесённое второй раз не вносится. Заметку словами разбирает человек: issue остаётся открытой.

    rodo photo-answers                                  # что пришло и что изменится; ничего не меняет
    rodo photo-answers --apply                          # внести ответы владельца; внеслось всё — закрыть issue
    rodo photo-answers --apply --issue 12 --approved    # чужой ответ — после «да» владельца; закрыть — отдельной командой, она напечатана
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import cards
import paths
import photo_faces
import photo_info
import photo_who
from cards.notes import N
from site_data import access

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*(.*?)\s*$")
TAG = "json ftree-photo"
MAIL_LINE = re.compile(r"^\*\*Почта отправителя \(подтвердил Google\):\*\* `([^`\s]+)`$")
HEADING = re.compile(r"^## (?:\d+\. )?(\S+)")
PHOTO_ID = re.compile(r"[0-9a-f]{8}")
CR_ID = re.compile(r"[a-z]{3}-\d{3}-[a-z]{3}-\d{3}")
ANSWERS = ("yes", "no", "is", "unknown", "skip")
ARCHIVE = paths.PHOTOS_PROCESSED / "family_archive"
QUERY = """query($owner:String!,$name:String!,$after:String){repository(owner:$owner,name:$name){
issues(states:OPEN,first:50,after:$after,orderBy:{field:CREATED_AT,direction:ASC}){pageInfo{hasNextPage endCursor}
nodes{number title body createdAt author{login} lastEditedAt editor{login}}}}}"""


class Refused(Exception):
    """GitHub не ответил."""


# ---------- GitHub ----------

def repo() -> str:
    r = str(paths.tree_conf("tree.repo") or "")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", r):
        raise SystemExit("в ftree.toml нет [tree] repo — откуда читать ответы?")
    return r


def gh(*args: str) -> str:
    """`gh` от имени хозяина репозитория дерева: на Mac бывает два входа, и активный может его не видеть. Общий вход не меняем."""
    env = dict(os.environ)
    try:
        if not env.get("GH_TOKEN"):
            own = subprocess.run(["gh", "auth", "token", "--user", repo().split("/")[0]], capture_output=True, text=True, timeout=20)
            if own.returncode == 0 and own.stdout.strip():
                env["GH_TOKEN"] = own.stdout.strip()
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60, env=env)
    except FileNotFoundError:
        raise Refused("нет программы gh — brew install gh, потом gh auth login") from None
    except subprocess.TimeoutExpired:
        raise Refused("GitHub не ответил за минуту") from None
    if r.returncode:
        raise Refused(" ".join((r.stderr or r.stdout).split())[:200])
    return r.stdout


def fetch() -> list[dict]:
    owner, name = repo().split("/")
    out, after = [], None
    while True:
        args = ["api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}"]
        page = json.loads(gh(*args, *(["-f", f"after={after}"] if after else [])))["data"]["repository"]["issues"]
        out += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return out
        after = page["pageInfo"]["endCursor"]


# ---------- issue → ответы ----------

@dataclass
class Issue:
    number: int
    date: str                    # ДД.ММ.ГГГГ
    person: str | None           # cr_id того, к кому привязана почта; None — ни к кому
    owner: bool                  # ответ владельца дерева
    photos: list[dict]           # блоки данных, проверенные по форме
    other: bool                  # есть и другие заметки (о человеке, общее) — закрывать нельзя
    warnings: list[str] = field(default_factory=list)
    sender: str | None = None    # чей ответ: cr_id или отпечаток почты; None — отправителю верить нельзя


def fences(body: str) -> tuple[list[str], list[tuple[str, str]]]:
    """Текст issue → (строки вне рамок, [(пометка рамки, содержимое)]) — по правилам Markdown: рамку закрывает только ряд тех же
    знаков не короче открывшего."""
    out, blocks, mark, info, inside = [], [], "", "", []
    for line in body.replace("\r\n", "\n").split("\n"):
        m = FENCE.match(line)
        if mark:
            if m and not m[2] and m[1][0] == mark[0] and len(m[1]) >= len(mark):
                blocks.append((info, "\n".join(inside)))
                mark = ""
            else:
                inside.append(line)
        elif m and not (m[1][0] == "`" and "`" in m[2]):
            mark, info, inside = m[1], m[2], []
        else:
            out.append(line)
    return out, blocks


def read_block(text: str) -> dict | None:
    """Блок данных → проверенный ответ о снимке или None. Форма та же, что пишет сервер, но здесь ей не верим на слово."""
    try:
        x = json.loads(text)
    except ValueError:
        return None
    if not isinstance(x, dict) or x.get("v") != 1 or not PHOTO_ID.fullmatch(str(x.get("photo"))) or not isinstance(x.get("people"), list):
        return None
    if not all(isinstance(x.get(k, ""), str) for k in ("what", "when", "where", "comment", "collection")):
        return None
    if not isinstance(x.get("lost", []), list) or not all(k in photo_who.ASKS for k in x.get("lost", [])):
        return None
    for p in x["people"]:
        if not isinstance(p, dict) or p.get("answer") not in ANSWERS:
            return None
        n, b, who, label = p.get("n"), p.get("box"), p.get("person"), p.get("label")
        if n is not None and (type(n) is not int or n < 1):
            return None
        if not isinstance(b, list) or len(b) != 4 or not all(type(v) in (int, float) and 0 <= v <= 1 for v in b) or b[0] >= b[2] or b[1] >= b[3]:
            return None
        if who is not None and not (isinstance(who, str) and CR_ID.fullmatch(who)) or not isinstance(label or "", str):
            return None
    return {**{k: x.get(k, "") for k in ("photo", "people", "what", "when", "where", "comment")}, "lost": x.get("lost", [])}


def parse(raw: dict, linked: dict[str, str], owner_person: str | None, repo_owner: str) -> Issue | None:
    """Issue с GitHub → ответы о снимках; их нет — None. Кто ответил — только по первой строке, которую вписал сервер."""
    outside, blocks = fences(raw.get("body") or "")
    data = [t for info, t in blocks if info == TAG]
    if not data:
        return None
    y, m, d = raw["createdAt"][:10].split("-")
    out = Issue(raw["number"], f"{d}.{m}.{y}", None, False, [], False)
    for t in data:
        if x := read_block(t):
            out.photos.append(x)
        else:
            out.warnings.append("блок данных испорчен — прочтите issue глазами")
    out.other = any((h := HEADING.match(line)) and h[1] != "Снимок" for line in outside) or bool(out.warnings)
    login = lambda who: ((who or {}).get("login") or "").lower()  # noqa: E731
    if login(raw.get("author")) != repo_owner.lower():
        out.warnings.append("issue создал не сайт — ответ только как предложение")
    elif raw.get("lastEditedAt") and login(raw.get("editor")) != repo_owner.lower():
        out.warnings.append("текст issue правили после отправки — ответ только как предложение")
    elif mail := MAIL_LINE.match(outside[0] if outside else ""):
        out.person = linked.get(access.mail_print(mail[1]))
        out.sender = out.person or access.mail_print(mail[1])
        out.owner = bool(owner_person) and out.person == owner_person
    return out


def latest(issues: list[Issue]) -> None:
    """Два ответа одного человека об одном снимке: сайт шлёт исправленный ответ целиком, поэтому из прежнего убираем всё, что сказано и в
    новом, — лица, «что», «когда», «где», заметку. Чего в новом нет (отвечал с другого устройства), остаётся."""
    said: dict[tuple, list[tuple[int, dict]]] = {}
    for i in sorted(issues, key=lambda i: -i.number):
        for x in i.photos if i.sender else []:
            newer = said.setdefault((i.sender, x["photo"]), [])
            was = dict(x)
            for number, y in newer:
                before = dict(x)
                x["people"] = [a for a in x["people"] if not any(
                    a["n"] == b["n"] if a.get("n") and b.get("n") else photo_who.same_place(a["box"], b["box"]) for b in y["people"])]
                again = [k for k in photo_who.ASKS if y[k].strip() or k in y["lost"]]
                x.update({k: "" for k in again}, lost=[k for k in x["lost"] if k not in again])
                if x["comment"].strip() in y["comment"]:
                    x["comment"] = ""
                if x != before:
                    x.setdefault("newer", number)
            newer.append((i.number, was))


# ---------- что изменить ----------

def words(s: str) -> str:
    """Слова посетителя → безопасный кусок ячейки описи: ни таблицы, ни ссылки, ни разметки, ни второго человека через «;»."""
    s = "".join(c if c.isprintable() else " " for c in s).replace(";", ",")
    return " ".join(re.sub(rf"[|\[\]`<>*()\\{photo_who.MARKS}]", " ", s).split())


def years_of(text: str) -> tuple[int, int] | None:
    """Годы, о которых говорит запись: «1970-е» → 1970–1979, «около 1968» → 1963–1973, «1960–1965», «лето 1965»."""
    text = photo_info.TOLD.sub(" ", text.split(photo_who.BEFORE)[0])
    about = re.search(r"около|≈|ок\.|примерно|вероятно|возможно|\?", text, re.I)
    spans = [(int(m[1]), int(m[1]) + 9) if m[2] else (int(m[1]) - 5, int(m[1]) + 5) if about else (int(m[1]),) * 2 for m in photo_info.YEAR.finditer(text)]
    return (min(a for a, _ in spans), max(b for _, b in spans)) if spans else None


def life_clash(p: cards.Person, span: tuple[int, int] | None) -> str:
    """Снимок сделан до рождения или после смерти? Приблизительным датам — запас в 5 лет, открытым («до», «после») верим с одной стороны."""
    if not span:
        return ""
    if p.born and p.born.first_year and p.born.kind not in ("BEF", "TO") and span[1] < p.born.first_year - (5 if p.born.approx else 0):
        return f"снимок {span[0]}–{span[1]}, а родился(ась) в {p.born.first_year}"
    if p.died and p.died.last_year and p.died.kind not in ("AFT", "FROM") and span[0] > p.died.last_year + (5 if p.died.approx else 0):
        return f"снимок {span[0]}–{span[1]}, а умер(ла) в {p.died.last_year}"
    return ""


@dataclass
class Plan:
    """Что изменится по одному снимку. Пусто во всём — внесено раньше."""
    photo: str
    file: str = ""
    names: list[tuple[dict, str | None, str]] = field(default_factory=list)  # (ответ, cr_id или None, имя в снимке)
    nots: list[tuple[int, str, str]] = field(default_factory=list)           # (номер, cr_id или имя, имя для описи)
    skips: list[dict] = field(default_factory=list)                          # случайные люди: (ответ с рамкой и номером)
    said: dict[str, str] = field(default_factory=dict)                       # что, когда, где — в список номеров
    media: list[str] = field(default_factory=list)                           # карточки, куда вписать снимок
    cells: list[tuple[int, str, str]] = field(default_factory=list)          # (столбец, было, станет)
    row: dict | None = None
    problems: list[str] = field(default_factory=list)                        # не сошлось — не вносится
    manual: list[str] = field(default_factory=list)                          # разобрать человеку

    @property
    def empty(self) -> bool:
        return not (self.names or self.nots or self.skips or self.said or self.media or self.cells)


@dataclass
class State:
    """Дерево на сейчас: читается заново перед каждым снимком, поэтому повтор команды видит уже внесённое."""
    tree: cards.Tree
    reg: dict[str, dict]
    where: dict[str, Path]

    @classmethod
    def now(cls) -> "State":
        photo_info.rows.cache_clear()
        photo_info._index.cache_clear()
        return cls(cards.load(), photo_who.load(), photo_who.disk())


def teller(issue: Issue, tree: cards.Tree) -> str:
    """«со слов …» — имя из карточки; почта ни к кому не привязана — без имени: подпись посетителя проверить нечем, а опись видна на сайте."""
    p = tree.people.get(issue.person or "")
    return f"{words(p.name)}, {issue.date}" if p else f"посетителя сайта, {issue.date}"


def plan(x: dict, issue: Issue, st: State, clash: dict[tuple, str] | None = None) -> Plan:
    out, e = Plan(x["photo"]), st.reg.get(x["photo"])
    if e and (now := photo_who.shown_as(st.reg, x["photo"])) != x["photo"]:  # рамки в ответе — от другой копии кадра
        out.problems.append(f"снимок {x['photo']} теперь показан под номером {now} — перенести ответ на него руками")
        return out
    path = st.where.get(e["file"]) if e else None
    if not e or not path:
        out.problems.append(f"снимка {x['photo']} нет" + (" на диске" if e else " в списке номеров"))
        return out
    out.file = e["file"]
    regions = photo_faces.read([path])[path] if path.suffix.lower() in (".jpg", ".jpeg") else []
    row = photo_info.row_for(out.file)
    out.row = row = None if row and row["inv"].is_relative_to(paths.FOUND) else row
    told = f"со слов {teller(issue, st.tree)}"
    when = photo_who.cell(row, "где и когда", "когда и где") or photo_who.cell(row, *photo_who.WHEN)
    y = photo_info.year(out.file)
    span = years_of(x["when"]) or years_of(when) or ((y - 5, y + 5) if y else None)
    who_col, notes, seen = photo_who.column(row, "кто"), [], {}
    for a in x["people"]:
        tag = f"№ {a['n']}" if a["n"] else "новое лицо"
        old = next((p for p in e["people"] if (p["n"] == a["n"] if a["n"] else photo_who.same_place(p["box"], a["box"]))), None)
        if a["n"] and (not old or old.get("drop")):
            out.problems.append(f"{tag}: такого номера на снимке нет")
            continue
        if old and not photo_who.same_place(old["box"], a["box"]):
            out.problems.append(f"{tag}: рамка в ответе — не там, где этот номер")
            continue
        box = old["box"] if old else a["box"]
        if a["answer"] == "unknown":
            continue
        if a["answer"] == "skip":
            if here := next((r["name"] for r in regions if photo_who.same_place(r["box"], box)), None):
                out.problems.append(f"{tag}: «случайный человек», а лицо уже подписано — {here}")
            elif not old or not old.get("skip"):
                out.skips.append({"box": box, "n": old["n"] if old else None})
            continue
        card = st.tree.people.get(a["person"]) if a.get("person") else None
        if a.get("person") and not card:
            out.problems.append(f"{tag}: человека {a['person']} в дереве нет")
            continue
        name = N(card.stem) if card else words(a.get("label") or "")
        if not name:
            out.problems.append(f"{tag}: не сказано, о ком ответ")
            continue
        key, shown = card.id if card else name, f"[[{name}]]" if card else name
        here = next((r["name"] for r in regions if photo_who.same_place(r["box"], box)), None)
        if a["answer"] == "no":
            if here == name:
                out.problems.append(f"{tag}: ответ «это не {name}», а в снимке это имя стоит — решить владельцу (photo_faces.py untag)")
            elif not old:
                out.problems.append(f"{tag}: «нет» о лице без номера")
            else:
                if key not in old.get("not", []):
                    out.nots.append((old["n"], key, name))
                notes.append(f"{old['n']} — не [[{name}]] ({told})")
            continue
        if seen.setdefault(key, box) != box:
            out.problems.append(f"{tag}: {name} в одном ответе под двумя номерами")
            continue
        if here and here != name:
            out.problems.append(f"{tag}: это лицо уже подписано — {here}; ответ — {name}")
            continue
        if any(r["name"] == name and not photo_who.same_place(r["box"], box) for r in regions):
            out.problems.append(f"{tag}: {name} на этом снимке уже отмечен(а) в другом месте")
            continue
        if old and key in old.get("not", []):
            out.problems.append(f"{tag}: раньше ответили, что это не {name}")
            continue
        if other := (clash or {}).get((x["photo"], tuple(box))):
            out.problems.append(f"{tag}: ответы спорят — {other}")
            continue
        if card and (bad := life_clash(card, span)):
            out.problems.append(f"{tag}: {name} — {bad}")
            continue
        if not here or not old or not old.get("sure"):
            out.names.append(({**a, "box": box, "n": old["n"] if old else None}, card.id if card else None, name))
        n = old["n"] if old else max((p["n"] for p in e["people"]), default=0) + 1 + sum(1 for b, _, _ in out.names[:-1] if b["n"] is None)
        notes.append(f"🟢 {n} — {shown} ({told})")
        if card and out.file not in photo_faces_media(card.stem):
            out.media.append(card.stem)
    if row and who_col is not None:
        add_people(out, row, who_col, notes)
    elif notes:
        out.manual.append("в описи нет строки или столбца «Кто» — записать туда некуда, имя останется в снимке и карточке")
    said = {k: words(x[k]) or (photo_who.LOST if k in x["lost"] else "") for k in photo_who.ASKS}
    out.said = {k: v for k, v in said.items() if v and e.get("said", {}).get(k) != v}
    if whole := photo_who.joined(row, e) and "when" in out.said and not said["where"]:
        out.said["where"] = ""  # поправили всё поле «Где и когда»
    dates(out, row, told, whole)
    if x["comment"].strip():
        out.manual.append(f"заметка словами: «{words(x['comment'])}»")
    return out


def photo_faces_media(stem: str) -> list[str]:
    import avatar
    return avatar.links(avatar.front(paths.PEOPLE / f"{stem}.md")[0], "media")


def add_people(out: Plan, row: dict, col: int, notes: list[str]) -> None:
    old = new = row["cells"][col] if col < len(row["cells"]) else ""
    for note in notes:
        core = note.rsplit(" (со слов ", 1)[0]
        if core not in new:
            new = f"{new}; {note}" if new.strip() not in ("", "—", "-") else note
    if new != old:
        out.cells.append((col, old, new))


def dates(out: Plan, row: dict | None, told: str, whole: bool) -> None:
    """«Когда» и «где» (out.said) — ещё и в опись, если столбец есть: ответ — первым, прежняя запись — следом. Столбец один на двоих — пишем вместе."""
    when, where = out.said.get("when", ""), out.said.get("where", "")
    both = photo_who.column(row, "где и когда", "когда и где")
    one = [f"{k} — {v}" if v == photo_who.LOST else v for k, v in (("когда", when), ("где", where)) if v]
    todo = [(both, ", ".join(one), whole or bool(when and where))] if both is not None else [
        (photo_who.column(row, *photo_who.WHEN), when, True), (photo_who.column(row, "где"), where, True)]
    for col, text, full in todo:
        if not text or col is None:
            continue
        old = row["cells"][col] if col < len(row["cells"]) else ""
        if old.startswith(f"{text} (со слов "):
            continue
        rest = "" if old.strip() in ("", "—", "-") else (photo_who.BEFORE if full else photo_who.ALSO) + old
        out.cells.append((col, old, f"{text} ({told}){rest}"))


# ---------- внести ----------

def set_cells(row: dict, cells: list[tuple[int, str, str]]) -> None:
    """Заменить ячейки одной строки описи. Строка уже не та, что читали, — ошибка, а не правка соседней."""
    raw = row["inv"].read_bytes().decode("utf-8").split("\n")
    line = raw[row["line"]]
    if photo_info._cells(N(line.rstrip("\r"))) != row["cells"]:
        raise SystemExit(f"опись изменилась, пока читали: {row['inv'].name}")
    parts = re.split(r"(?<!\\)\|", line)
    for col, old, new in cells:
        if N(parts[col + 1].strip()).replace("\\|", "|") != old:
            raise SystemExit(f"опись {row['inv'].name}, строка {row['line'] + 1}: ячейка не та")
        parts[col + 1] = " " + new.replace("|", "\\|") + " "
    raw[row["line"]] = "|".join(parts)
    tmp = row["inv"].with_name(f".{row['inv'].name}.tmp")
    tmp.write_bytes("\n".join(raw).encode("utf-8"))
    os.replace(tmp, row["inv"])


def add_media(stem: str, file: str) -> None:
    """Строка в media карточки — последней: первая там — главный портрет."""
    card = paths.PEOPLE / f"{stem}.md"
    text = card.read_text(encoding="utf-8")
    end = text.index("\n---", 4) + 1
    fm, body, line = text[:end], text[end:], f'  - "[[{file}]]"\n'
    if m := re.search(r"^media:[ \t]*(?:\[\])?[ \t]*\n((?:  - .*\n)*)", fm, re.M):
        fm = f"{fm[:m.start()]}media:\n{m[1]}{line}{fm[m.end():]}"
    elif re.search(r"^media:", fm, re.M):
        raise SystemExit(f"{stem}: media в карточке записано одной строкой — впишите руками: {file}")
    else:
        fm += f"media:\n{line}"
    card.write_text(fm + body, encoding="utf-8")


def own_copy(e: dict, path: Path, row: dict | None) -> Path:
    """Файл, который можно подписать. Оригинал в 1_sources не меняем, png и снимок с поворотом в EXIF подписать нельзя — тогда копия;
    в карточках она встаёт на место оригинала, в описи — рядом с его именем, номера людей остаются прежними."""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        turned = (im.getexif().get(0x0112) or 1) != 1
    plain_jpg = path.suffix.lower() in (".jpg", ".jpeg") and not turned
    if plain_jpg and not path.is_relative_to(paths.SOURCES):
        return path
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    new = ARCHIVE / f"{re.sub(r'[^\w.()≈-]+', '-', N(path.stem))}_с-именами.jpg"
    if not new.exists():
        if plain_jpg:
            shutil.copy2(path, new)
        else:
            with Image.open(path) as im:
                ImageOps.exif_transpose(im).convert("RGB").save(new, "JPEG", quality=95)
    old = e["file"]
    if row:
        for i, c in enumerate(row["cells"]):
            if old in c and new.name not in c:
                set_cells(row, [(i, c, c.replace(old, f"{old} · копия с именами {new.name}", 1))])
                break
    for card in paths.PEOPLE.glob("*.md"):
        text = card.read_text(encoding="utf-8")
        end = text.index("\n---", 4)
        fm = N(text[:end]).replace(f"[[{old}]]", f"[[{new.name}]]").replace(f"[[{old}|", f"[[{new.name}|")
        if fm != N(text[:end]):
            card.write_text(fm + text[end:], encoding="utf-8")
    e.update(file=new.name, was=[*e.get("was", []), old])
    return new


def apply(p: Plan, st: State) -> None:
    """Порядок — чтобы прерванное можно было повторить: опись, снимок, карточка, номера. Повтор видит сделанное и продолжает."""
    e = st.reg[p.photo]
    if p.cells:
        set_cells(p.row, p.cells)
    if p.names:
        photo_info.rows.cache_clear()
        photo_info._index.cache_clear()
        path = own_copy(e, st.where[p.file], photo_info.row_for(p.file))
        photo_who.save(st.reg)
        faces = photo_faces.read([path])[path]
        for a, _, name in p.names:
            if not any(r["name"] == name for r in faces):
                faces = [*faces, {"name": name, "box": a["box"]}]
        photo_faces.write(path, faces)
    for stem in p.media:
        add_media(stem, e["file"])
    for a, _, _ in p.names:
        old = next((x for x in e["people"] if x["n"] == a["n"]), None)
        if not old:
            old = photo_who.number(e, [a["box"]])[-1]
        old["sure"] = True
    for a in p.skips:
        face = next((x for x in e["people"] if x["n"] == a["n"]), None) or photo_who.number(e, [a["box"]])[-1]
        face["skip"] = True
    if p.said:
        e["said"] = {**e.get("said", {}), **p.said}
    for n, key, _ in p.nots:
        face = next(x for x in e["people"] if x["n"] == n)
        face["not"] = [*face.get("not", []), key]
    photo_who.save(st.reg)


# ---------- вывод ----------

def show(p: Plan) -> None:
    print(f"  {p.file or p.photo}")
    for a, _, name in p.names:
        print(f"    + {'№ ' + str(a['n']) if a['n'] else 'новое лицо'}: имя в снимок — {name}")
    for n, _, name in p.nots:
        print(f"    + № {n}: запомнить, что это не {name}")
    for a in p.skips:
        print(f"    + {'№ ' + str(a['n']) if a['n'] else 'новое лицо'}: случайный человек, больше не спрашивать")
    for k, v in filter(lambda x: x[1], p.said.items()):
        print(f"    + {({'what': 'что на снимке', 'when': 'когда', 'where': 'где'})[k]}: {v}")
    for stem in p.media:
        print(f"    + карточка «{stem}»: снимок в media")
    for _, _, new in p.cells:
        print(f"    + опись: {new}")
    for s in p.problems:
        print(f"    ✗ {s}")
    for s in p.manual:
        print(f"    … разобрать руками: {s}")
    if p.empty and not p.problems and not p.manual:
        print("    менять нечего (уже внесено, или ответ «не знаю»)")


def disputes(issues: list[Issue], st: State) -> dict[int, dict[tuple, str]]:
    """Кто с кем не согласен: номер issue → {(снимок, лицо): что сказано в другой}. Слово владельца чужие ответы не останавливают."""
    said: dict[tuple, list[tuple[Issue, str]]] = {}
    for i in issues:
        for x in i.photos:
            faces = st.reg.get(x["photo"], {}).get("people", [])
            for a in x["people"]:
                if a["answer"] in ("yes", "is"):
                    box = next((p["box"] for p in faces if photo_who.same_place(p["box"], a["box"])), a["box"])
                    said.setdefault((x["photo"], tuple(box)), []).append((i, a.get("person") or words(a.get("label") or "")))
    out: dict[int, dict[tuple, str]] = {}
    for key, answers in said.items():
        for i, name in answers:
            for other, theirs in answers:
                if theirs != name and other is not i and (other.owner or not i.owner):
                    p = st.tree.people.get(theirs)
                    out.setdefault(i.number, {})[key] = f"в issue {other.number} назван(а) {p.name if p else theirs}"
    return out


def run(raws: list[dict], do: bool, only: int | None, approved: bool, close=None) -> int:
    st = State.now()
    linked, owner = access.linked(st.tree), paths.tree_conf("site.owner_person")
    if owner and owner not in st.tree.people:
        raise SystemExit("[site] owner_person в ftree.toml — такого человека в дереве нет")
    if not owner:
        print("В ftree.toml не задано, кто владелец: [site] owner_person = \"<cr_id>\". Пока все ответы — только предложения.\n")
    issues = [i for r in raws if (i := parse(r, linked, owner, repo().split("/")[0]))]
    latest(issues)
    clash, left = disputes(issues, st), 0
    issues = [i for i in issues if only in (None, i.number)]
    if not issues:
        print("Ответов о снимках нет." if only is None else f"В issue {only} ответов о снимках нет (или она закрыта).")
        return 0
    for i in issues:
        who = st.tree.people.get(i.person or "")
        print(f"issue {i.number} от {i.date} — " + ("владелец дерева" if i.owner else f"{who.name}: предложение" if who else "почта ни к кому не привязана: предложение"))
        for w in i.warnings:
            print(f"  ! {w}")
        may, done = do and (i.owner or approved), True
        for x in i.photos:
            p = plan(x, i, st, clash.get(i.number))
            show(p)
            if "newer" in x:
                print(f"    об этом снимке человек ответил ещё раз — берётся issue {x['newer']}")
            if may and not p.empty:
                apply(p, st)
                st = State.now()
                again = plan(x, i, st, clash.get(i.number))
                if not again.empty:
                    raise SystemExit(f"  ✗ {p.file}: внесено не всё — проверьте git diff дерева")
                print("    внесено и проверено")
            done = done and not p.problems and not p.manual and (may or p.empty)
        done = done and not i.other
        left += not done
        if done and i.owner and do and close:
            close(i.number)
            print(f"  issue {i.number} закрыта")
        elif done and (may or not i.owner):
            print(f"  всё внесено; закрыть, если владелец согласен:\n    gh issue close {i.number} --repo {repo()}")
        elif may:
            print("  issue остаётся открытой: есть что решить человеку")
        elif not i.owner:
            print(f"  внести после «да» владельца: rodo photo-answers --apply --issue {i.number} --approved")
        print()
    if not do:
        print("Это проба, ничего не изменено. Внести ответы владельца: rodo photo-answers --apply")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="внести ответы владельца")
    ap.add_argument("--issue", type=int, help="только эта issue")
    ap.add_argument("--approved", action="store_true", help="владелец сказал «да» этому чужому ответу (вместе с --apply --issue N)")
    a = ap.parse_args(argv)
    if a.approved and not (a.apply and a.issue):
        ap.error("--approved — только вместе с --apply --issue N: «да» владелец говорит об одном ответе")
    try:
        return run(fetch(), a.apply, a.issue, a.approved, lambda n: gh("issue", "close", str(n), "--repo", repo()))
    except Refused as e:
        print(f"GitHub: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
