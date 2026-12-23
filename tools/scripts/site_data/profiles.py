"""Профили взрослых в Инстаграме и Фейсбуке — для родных, вошедших через Google (решено 23.12.2026).

Единственное исключение из правила «профили соцсетей на сайт не идут» (privacy.py: SOCIAL, no_contacts, social_only). Все
они лежат в одном файле data/private/profiles.json, и он всегда в social_files: хостинг отдаёт его только владельцу и тем,
чья почта привязана к человеку в дереве (access.py); остальным, и вошедшим по общему паролю тоже, — 403. Файл один на всех и есть всегда, даже пустой: будь он у каждого свой, по ответу «закрыто» или «нет
такого» посторонний узнал бы, у кого профиль есть. В остальные данные, в текст страниц и в код сайта не попадает ничего.

Берём строки карточки «- **Ссылка:** <адрес> — … · уверенность: …» и только если:
  • человек — точно взрослый по полю born, смерти в карточке нет; возраст не установить — не берём;
  • профиль подтверждён: уверенность не «низкая», в строке нет «кандидат», «под сомнением», «не проверено»;
  • адрес — сам профиль, а не запись, группа или чужая страница. На сайт идёт только имя аккаунта, адрес собирает приложение.
"""
import calendar
import datetime
import re
from collections import Counter
from urllib.parse import parse_qs, urlsplit

from cards.facts import CONFIDENCE, TAIL
from cards.notes import section

FILE = "private/profiles.json"   # от data/; на сайте — URL
URL = "/data/" + FILE
ADULT = 18
APPROX_YEARS = 5                 # «около 2002» — это до 2007-го: на столько лет не верим примерной дате

SECTIONS = ("Контакты (не публикуются)", "Факты (с источником)")
ROW = re.compile(r"^- \*\*Ссылка:\*\* (\S+)(.*)$", re.M)
DOUBT = re.compile(r"кандидат|под сомнением|не проверен", re.I)

INSTAGRAM = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9._]{0,28}[A-Za-z0-9_])?")
FACEBOOK = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.]{0,48}[A-Za-z0-9])?")
NOT_A_NAME = {"p", "tv", "reel", "reels", "explore", "stories", "accounts", "direct", "about", "share", "s", "web",
              "developer", "legal", "groups", "pages", "people", "events", "watch", "login", "marketplace", "photo", "media",
              "gaming", "hashtag", "help", "policies", "privacy", "messages", "profile", "public", "story", "sharer"}


def account(address):
    """Адрес → ("instagram" | "facebook", имя аккаунта) или None: не профиль. У Фейсбука без имени — «profile.php?id=<номер>»."""
    try:
        u = urlsplit(address if "://" in address else "https://" + address)
        host = (u.hostname or "").removeprefix("www.").removeprefix("m.")
    except ValueError:
        return None
    name = u.path.strip("/")
    if u.scheme not in ("http", "https") or name.lower() in NOT_A_NAME:
        return None
    if host == "instagram.com":
        return ("instagram", name) if INSTAGRAM.fullmatch(name) else None
    if host != "facebook.com":
        return None
    if name == "profile.php":
        number = parse_qs(u.query).get("id", [""])[0]
        return ("facebook", f"profile.php?id={number}") if re.fullmatch(r"[0-9]{5,20}", number) else None
    return ("facebook", name) if FACEBOOK.fullmatch(name) and not name.endswith(".php") else None


def accounts(body):
    """Текст карточки → ({"instagram": […], "facebook": […]}, сколько строк с этими сетями не взяли)."""
    out, refused = {}, 0
    for title in SECTIONS:
        for address, rest in ROW.findall(section(body, title)[0]):
            if not re.search(r"(?:instagram|facebook)\.com", address, re.I):
                continue
            sure = (t := TAIL.search(rest.rstrip(" *"))) and CONFIDENCE.get(t[1].strip()) in ("high", "normal")
            found = account(address)
            if not found or not sure or DOUBT.search(rest):
                refused += 1
            elif found[1] not in out.setdefault(found[0], []):
                out[found[0]].append(found[1])
    return out, refused


ANY_ADDRESS = re.compile(r"(?:https?://)?(?:www\.|m\.)?(?:instagram|facebook)\.com/[^\s)\]|,;*]+", re.I)
BARE = re.compile(r"`([A-Za-z0-9._]{4,30})`")       # «на него подписан `maria_k`» — в разделе контактов
AT = re.compile(r"(?<![\w.@])@([A-Za-z][A-Za-z0-9._]{2,}[A-Za-z0-9_])(?![\w@])")


def hide_known(tree):
    """→ функция, которая прячет в открытом тексте имена аккаунтов, известные из карточек: «в подписчиках maria_k» —
    адреса тут нет, и privacy.SOCIAL такое не узнаёт. Все, какие есть, — и чужие, и неподтверждённые."""
    names = set()
    for p in tree.people.values():
        names |= {a[1] for u in ANY_ADDRESS.findall(p.body) if (a := account(u.rstrip("."))) and "=" not in a[1]}
        names |= set(AT.findall(p.body)) | set(BARE.findall(section(p.body, SECTIONS[0])[0]))
    if not names:
        return lambda s: s
    known = re.compile(rf"(?<![\w.-])@?(?:{'|'.join(sorted(map(re.escape, names), key=len, reverse=True))})(?![\w-]|\.\w)")
    return lambda s: known.sub("[профиль скрыт]", s)


def _birthday(y, m, d):
    """День совершеннолетия; у родившихся 29 февраля в невисокосный год — 1 марта."""
    y += ADULT
    return datetime.date(y, m, d) if d <= calendar.monthrange(y, m)[1] else datetime.date(y, m + 1, 1)


def age_group(born, today):
    """adult — 18 уже исполнилось, даже если родился в самый поздний из возможных дней; minor — ещё точно нет;
    unknown — по карточке не понять (даты нет, «после 1990», «2008», когда день рождения мог ещё не наступить)."""
    first, last = (born.a, born.b or born.a) if born else (None, None)
    if born and born.kind == "TO":
        first, last = None, born.b
    elif born and born.kind == "BEF":
        first = None
    elif born and (born.kind == "AFT" or (born.kind == "FROM" and not born.b)):
        last = None
    spread = APPROX_YEARS if born and born.kind in ("ABT", "CAL", "EST") else 0
    if last:
        y, m = last.y + spread, (last.m if not spread and last.m else 12)
        if _birthday(y, m, (not spread and last.d) or calendar.monthrange(y, m)[1]) <= today:
            return "adult"
    if first and _birthday(first.y - spread, (not spread and first.m) or 1, (not spread and first.d) or 1) > today:
        return "minor"
    return "unknown"


def collect(tree, today=None):
    """→ (содержимое файла, итог для владельца дерева). В итоге имён аккаунтов нет — только карточки и числа."""
    today = today or datetime.date.today()
    people, skipped, refused = {}, {"minor": [], "unknown": [], "dead": [], "unconfirmed": []}, 0
    for p in tree.people.values():
        found, bad = accounts(p.body)
        refused += bad
        if not found:
            if bad:
                skipped["unconfirmed"].append(p.stem)
            continue
        group = "dead" if p.died or p.fm.get("died") else age_group(p.born, today)
        if group == "adult":
            people[p.id] = found
        else:
            skipped[group].append(p.stem)
    count = Counter(net for x in people.values() for net in x)
    return {"schema": "profiles/1", "people": people}, {"people": len(people), "instagram": count["instagram"],
                                                       "facebook": count["facebook"], "refused": refused, "skipped": skipped}


def summary(s):
    """Итог словами — печатает выгрузка."""
    why = {"unknown": "возраст по карточке не установить", "minor": "младше 18", "dead": "умерли",
           "unconfirmed": "профиль не подтверждён или адрес не профиля"}
    lines = [f"Профили соцсетей (только владельцу и вошедшим через Google): людей {s['people']}, с Инстаграмом {s['instagram']}, с Фейсбуком {s['facebook']}; "
             f"строк не взято {s['refused']}"]
    return "\n".join(lines + [f"  без профиля на сайте — {why[k]}: {len(v)} ({', '.join(v)})" for k, v in s["skipped"].items() if v])
