"""Чья почта привязана к человеку в дереве — для входа на сайт через Google (решено 23.12.2026).

В карточке, в разделе «Контакты (не публикуются)», отдельной строкой:

    - **Вход через Google:** имя@example.com — *источник: … · уверенность: …*

Строка своя, а не «Почта»: почт в карточках бывает много, а такая открывает всё закрытое на сайте — её вписывают нарочно.
Почт у человека может быть несколько, по строке на каждую; одна почта у двух людей — ошибка, выгрузка останавливается.

На сайт почта не идёт никуда. В site.json и в проверку входа (web/site_assets/functions/_middleware.js) попадает её отпечаток —
SHA-256; так же его считает и проверка, когда Google назвал почту вошедшего. Убрали строку, выложили сайт — доступа нет.
"""
import hashlib
import re

from cards.layout import CONTACTS
from cards.notes import section

LABEL = "Вход через Google"
ROW = re.compile(rf"^\s*[-*] \*\*{LABEL}:?\*\*:?[ \t]*(\S*)", re.M | re.I)
MAIL = re.compile(r"[^\s@<>\[\]()]+@[\w-]+(?:\.[\w-]+)+")


def mail_print(mail):
    return hashlib.sha256(("ftree:" + mail.strip().lower()).encode()).hexdigest()


def linked(tree):
    """→ {отпечаток почты: номер человека}. Ошибки — все сразу, без самих почт: вывод бывает в журналах."""
    out, owner, bad = {}, {}, []
    for p in tree.people.values():
        rows = ROW.findall(section(p.body, CONTACTS)[0])
        if len(ROW.findall(p.body)) != len(rows):
            bad.append(f"{p.stem}: строка «{LABEL}» — не в разделе «{CONTACTS}»")
        for mail in rows:
            if not MAIL.fullmatch(mail):
                bad.append(f"{p.stem}: в строке «{LABEL}» сразу после двоеточия нужна почта")
                continue
            key = mail_print(mail)
            if out.get(key, p.id) != p.id:
                bad.append(f"одна и та же почта в строке «{LABEL}» у двух людей: {owner[key]} и {p.stem}")
            out[key], owner[key] = p.id, p.stem
    if bad:
        raise SystemExit("Привязка почты к людям — выгрузка не сделана:\n  " + "\n  ".join(bad))
    return out
