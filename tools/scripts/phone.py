#!/usr/bin/env python3
"""Viber и WhatsApp на телефоне Android, подключённом по USB: экран читается текстом, без картинок.

  rodo phone status                       подключён ли, разблокирован ли, что открыто, давно ли трогали экран
  rodo phone screen                       текущий экран: текст, описание, координаты
  rodo phone open viber|whatsapp          открыть приложение
  rodo phone chats viber|whatsapp         список чатов на экране (чаты не открывает)
  rodo phone chat viber|whatsapp "Имя"    найти чат по точному имени и открыть (сообщения станут прочитанными!)
  rodo phone read [N]                     переписка на экране; N — прокрутить назад ещё на N экранов, но не выше прочитанного раньше
  rodo phone photos viber "Имя" --out папка   забрать новые присланные снимки (свои пропускает) на Mac с соседними подписями;
                                          --last N — только N последних
                                          read и photos останавливаются там, где закончили прошлый раз; --all — идти дальше
  rodo phone draft "Текст" --to "Имя"     вставить черновик в поле, НЕ отправляя (--file путь — текст из файла)
  rodo phone clear                        стереть черновик
  rodo phone send --to "Имя" --text "Текст" --yes-send         отправить то, что в поле
  rodo phone attach файл --to "Имя" --yes-send                 приложить файл: выбор файла — уже отправка
  rodo phone bench [N]                    замер: чтение экрана старым способом и новым
  rodo phone cleanup                      остановить и удалить с телефона служебный файл u2.apk

Несколько команд за один запуск — через «+» (подключение к телефону делается один раз):
  rodo phone chat whatsapp "Имя" + read 2 + screen
Программа на телефоне живёт только на время команды: пока она работает, ею может управлять любой в той же сети Wi-Fi.

Отправка: имя открытого чата и текст в поле сверяются с --to и --text буква в букву; не совпало, не видно или нет
--yes-send — отказ, ничего не нажато. Клавиатуру на телефоне не меняем: текст кладётся прямо в поле (set_text).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import paths

U2_APK = "/data/local/tmp/u2.apk"
SERVER_LIFE = 120                    # с: дольше программа на телефоне не живёт, даже если выдернули кабель
PHONE_DIR = "/sdcard/Download"
# Не приложение: часы, батарея, кнопки «назад/домой» и клавиатуры — при показе экрана это шум
NOISE = ("com.android.systemui", "com.samsung.android.honeyboard", "com.google.android.inputmethod.latin",
         "com.touchtype.swiftkey")
FILE_PICKERS = ("com.google.android.documentsui", "com.android.documentsui")
PICK_SECONDS = 3                     # с: столько ждём, пока окно выбора закроется после нажатия на файл


class Refused(Exception):
    """Дальше нельзя: что-то не совпало или телефон не готов. Текст — для человека."""


class AlreadySaved(Refused):
    """Этот снимок уже в галерее телефона: Viber убирает «Save to gallery» у сохранённых."""


class WrongScreen(Refused):
    """Открыто не то окно, что ждали. Вся цепочка останавливается: ни касаний, ни «назад» дальше не будет."""


class NotPressed(WrongScreen):
    """Телефон ответил «не нажал». Бывает и ложно: окно исчезло в миг нажатия, а касание сработало."""


@dataclass(frozen=True)
class App:
    title: str                       # как зовём в сообщениях
    package: str
    chat_title: tuple[str, ...]      # имя открытого чата в шапке
    bar: tuple[str, ...]             # шапка: имя брать только в ней (пусто — номер имени и так один на экране)
    row_name: tuple[str, ...]        # имя в строке списка чатов
    found_name: tuple[str, ...]      # имя в результатах поиска
    entry: tuple[str, ...]           # поле ввода сообщения
    send: tuple[str, ...]            # кнопка «отправить»
    search: tuple[str, ...]          # кнопка или строка поиска в списке чатов
    search_field: tuple[str, ...]    # поле, куда писать имя
    attach: tuple[str, ...]          # кнопка «приложить»
    attach_file: tuple[str, ...]     # подписи пункта «файл»
    browse: tuple[str, ...]          # «другие файлы» — из своего списка приложения в системное окно выбора
    empty_sign: tuple[str, ...]      # кнопка, которая есть, только пока поле пустое
    file_sends_at_once: bool         # выбор файла сразу отправляет, без просмотра
    menu_stays: bool                 # меню вложений после отправки остаётся открытым


# Номера элементов (resource-id) без имени пакета
APPS = {
    "viber": App("Viber", "com.viber.voip",
                 chat_title=("title",), bar=("toolbar",), row_name=("from",), found_name=("title",),
                 entry=("send_text",), send=("btn_send",),
                 search=("menu_search",), search_field=("search_src_text",),
                 attach=("options_menu_open_more",), attach_file=("File", "Файл", "Plik"),
                 browse=(), empty_sign=(), file_sends_at_once=True, menu_stays=True),
    "whatsapp": App("WhatsApp", "com.whatsapp",
                    chat_title=("conversation_contact_name",), bar=(), row_name=("conversations_row_contact_name",),
                    found_name=("conversations_row_contact_name",),
                    entry=("entry",), send=("send",),
                    search=("search_bar_inner_layout", "menuitem_search"), search_field=("search_input", "search_src_text"),
                    attach=("input_attach_button",), attach_file=("Document", "Документ", "Dokument"),
                    browse=("browseOtherDocs",), empty_sign=("voice_note_btn",), file_sends_at_once=False,
                    menu_stays=False),
}


# Снимки: только Viber. В WhatsApp чат с собой пуст, проверить не на чем — наугад не нажимаем
PHOTOS_DIR = "/sdcard/Pictures/Viber"      # сюда Viber кладёт «Save to gallery»
PHOTO_BOX = ("imageView", "forwardRootView", "balloonView")
PHOTO_TIME, PHOTO_DAY, CHAT_TEXT = "timestampView", "dateHeaderView", "textMessageView"
VIEWER_IMAGE, VIEWER_LOAD, VIEWER_MENU = "image", "downloadButton", "toolbar_overflow_button"
VIEWER_SIGN = "menu_share"                 # есть только в просмотре; в чате на том же месте — кнопка звонка
SAVE_ITEM = "Save to gallery"              # единственный пункт меню, который нажимаем
MENU_SIGNS = (SAVE_ITEM, "Show in chat")   # по ним узнаём меню просмотра
SAVE_DIRECT = "menu_save_to_gallery"       # телефон лежит боком: кнопка видна сразу, а пункта в меню нет
LOAD_SECONDS, SAVE_SECONDS = 45, 5         # сохранённый файл появляется за 1–2 с
SMALL = 1000                               # длинная сторона меньше — возможно, превью, а не снимок (обычно 1600)
SCROLL_PART = 0.55                         # на какую часть переписки тянуть за раз: остальное — запас на разгон
MESSAGE_HITS = ("search_message_list_result",)
MESSAGE_TEXT = (CHAT_TEXT, "message_text")  # текст сообщения в Viber и WhatsApp
CLOCK = re.compile(r"\d{1,2}:\d{2}(?:\s*[AP]M)?", re.I)
PHOTOS_AT_ONCE = 60                        # без --last: столько новых снимков за один запуск, не больше
MARKS = paths.CACHE / "phone_read.json"    # докуда прочитан каждый чат; самой переписки здесь нет, в git не попадает


# ---------- разбор экрана (без телефона) ----------

@dataclass(frozen=True)
class Node:
    text: str
    desc: str
    id: str            # без «пакет:id/»
    cls: str
    package: str
    box: tuple[int, int, int, int]
    clickable: bool = False
    hint: str = ""
    full_id: str = ""  # как на телефоне: у системных окон пакет в номере чужой — «android:id/title»

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.box
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def editable(self) -> bool:
        return self.cls.endswith(("EditText", "AutoCompleteTextView"))

    @property
    def value(self) -> str:
        """Что набрано в поле; серая подсказка пустого поля — не текст."""
        return "" if self.hint and self.text == self.hint else self.text


def parse(xml: str) -> list[Node]:
    """Узлы экрана по порядку. Пароль не читаем; то, у чего нет площади, на экране не видно."""
    out, screen = [], None
    for e in ET.fromstring(xml).iter("node"):
        m = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", e.get("bounds", ""))
        box = tuple(map(int, m.groups())) if m else (0, 0, 0, 0)
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        screen = screen or box                               # первый узел — всё окно
        if not (screen[0] <= (box[0] + box[2]) // 2 < screen[2]):
            continue                                          # ещё едет из-за края: нажимать некуда
        secret = e.get("password") == "true"
        out.append(Node(text="" if secret else e.get("text", ""), desc=e.get("content-desc", ""),
                        id=e.get("resource-id", "").rpartition("/")[2], cls=e.get("class", ""),
                        package=e.get("package", ""), box=box, clickable=e.get("clickable") == "true",
                        hint=e.get("hint", ""), full_id=e.get("resource-id", "")))
    return out


def compact(nodes: list[Node]) -> list[str]:
    """Экран в строках: только узлы, где есть что прочитать или куда нажать (кнопка без подписи — по номеру)."""
    out = []
    nodes = [n for n in nodes if n.package not in NOISE] or nodes
    for n in nodes:
        words = " | ".join(dict.fromkeys(w for w in (one_line(n.text), one_line(n.desc)) if w))
        if not words and not (n.editable or n.clickable and n.id):
            continue
        kind = "поле" if n.editable else "кнопка" if n.clickable else ""
        out.append(" ".join(p for p in (f"{n.center[0]},{n.center[1]}", kind, f"#{n.id}" if n.id else "", words) if p))
    return out


def one_line(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def norm_name(s: str) -> str:
    """Имя для сравнения: невидимые знаки направления письма и лишние пробелы — не различие; буквы — различие."""
    s = unicodedata.normalize("NFC", s)
    return one_line("".join(c for c in s if unicodedata.category(c) != "Cf"))


def norm_text(s: str) -> str:
    return unicodedata.normalize("NFC", s).replace("\r\n", "\n").strip()


def by_id(nodes: list[Node], app: App, ids: tuple[str, ...]) -> list[Node]:
    return [n for i in ids for n in nodes if n.id == i and n.package == app.package]


def app_on_screen(nodes: list[Node]) -> App | None:
    packages = {n.package for n in nodes}
    return next((a for a in APPS.values() if a.package in packages), None)


def title_nodes(nodes: list[Node], app: App) -> list[Node]:
    found = [n for n in by_id(nodes, app, app.chat_title) if n.text.strip()]
    if app.bar:                                               # Viber зовёт «title» и имя чата, и заголовки внутри него
        bars = by_id(nodes, app, app.bar)
        found = [n for n in found if any(b.box[1] <= n.center[1] < b.box[3] for b in bars)]
    return found


def chat_title(nodes: list[Node], app: App) -> str | None:
    """Имя открытого чата. Нет поля ввода сообщения — это не чат (список, профиль, поиск)."""
    if not by_id(nodes, app, app.entry):
        return None
    names = {norm_name(n.text) for n in title_nodes(nodes, app)}
    return names.pop() if len(names) == 1 else None


def chat_rows(nodes: list[Node], app: App, found: bool = False) -> list[Node]:
    """Имена чатов на экране: в списке или (found) в результатах поиска."""
    hits = [n for n in nodes if n.id in MESSAGE_HITS]        # поиск показывает и отдельные сообщения — это не чаты
    return [n for n in by_id(nodes, app, app.found_name if found else app.row_name) if n.text.strip()
            and not any(m.box[1] <= n.center[1] < m.box[3] for m in hits)]


def find_row(nodes: list[Node], app: App, name: str, found: bool = False) -> Node | None:
    """Строка с точным именем. Двое с одним именем — отказ: кто из них кто, решает человек."""
    hits = [n for n in chat_rows(nodes, app, found) if norm_name(n.text) == norm_name(name)]
    if len(hits) > 1:
        raise Refused(f"чатов с именем «{name}» — {len(hits)}: откройте нужный на телефоне сами")
    return hits[0] if hits else None


def check_send(nodes: list[Node], to: str, text: str | None, confirmed: bool) -> App:
    """Можно ли отправлять: разрешение, приложение, имя чата, текст поля (text=None — отправляем файл, поле пустое)."""
    if not confirmed:
        raise Refused("нет --yes-send: отправка — только после «отправляй» на показанный текст")
    app = app_on_screen(nodes)
    if app is None:
        raise Refused("на экране не Viber и не WhatsApp")
    title = chat_title(nodes, app)
    if title is None:
        raise Refused("не видно, какой чат открыт: имя в шапке не прочиталось")
    if title != norm_name(to):
        raise Refused(f"открыт чат «{title}», а отправлять велено «{to}»")
    fields = by_id(nodes, app, app.entry)
    if len(fields) != 1:
        raise Refused("поле ввода не одно — непонятно, что уйдёт")
    typed = typed_text(nodes, app, fields[0])
    if text is None:
        if typed:
            raise Refused("в поле уже есть черновик: файл может уйти вместе с ним — сначала rodo phone clear")
    elif not norm_text(text):
        raise Refused("текст пустой")
    elif typed != norm_text(text):
        raise Refused("в поле не тот текст, что в --text")
    return app


def typed_text(nodes: list[Node], app: App, field: Node) -> str:
    """Что набрано в поле сообщения. WhatsApp отдаёт подсказку пустого поля («Message») как обычный текст, без пометки —
    пустоту там видно по кнопке голосового сообщения: появился текст — вместо неё «отправить»."""
    return "" if by_id(nodes, app, app.empty_sign) else norm_text(field.value)


def messages(nodes: list[Node], app: App) -> list[str]:
    """Строки переписки сверху вниз: всё с текстом между шапкой чата и полем ввода."""
    top = max((n.box[3] for n in title_nodes(nodes, app)), default=0)
    bottom = min((n.box[1] for n in by_id(nodes, app, app.entry)), default=10 ** 6)
    seen = [n for n in nodes if n.package == app.package and top <= n.center[1] < bottom
            and (n.text.strip() or n.desc.strip())]
    return [one_line(n.text) or f"[{one_line(n.desc)}]" for n in sorted(seen, key=lambda n: (n.box[1], n.box[0]))]


def join_back(older: list[str], newer: list[str]) -> list[str]:
    """Склеить экран выше с тем, что уже прочитано: общий кусок (конец старого = начало нового) — один раз.
    Верхнее сообщение могло быть обрезано краем экрана, поэтому первые строки нового можно пропустить."""
    best = (0, 0)                                            # (длина общего куска, сколько строк нового пропустить)
    for skip in range(min(3, len(newer))):
        for size in range(min(len(older), len(newer) - skip), best[0], -1):
            if older[-size:] == newer[skip:skip + size]:
                best = (size, skip)
                break
    size, skip = best
    return older + newer[skip + size:] if size else older + ["…"] + newer


def message_marks(nodes: list[Node], app: App) -> list[dict]:
    """Сообщения на экране сверху вниз как отметки: время и короткий отпечаток текста, без самого текста. Время не видно —
    сообщение пропускаем: одинаковых «да» в чате много, по одному тексту границу не узнать."""
    top, bottom = chat_body(nodes, app)
    body = [n for n in nodes if n.package == app.package and top <= n.center[1] < bottom]
    out = []
    for n in sorted(by_id(body, app, MESSAGE_TEXT), key=lambda n: n.box[1]):
        clock = next((t.text.strip() for t in sorted(body, key=lambda t: t.box[1]) if CLOCK.fullmatch(t.text.strip())
                      and t is not n and n.box[1] <= t.center[1] <= n.box[3] + 60), "")
        if clock and n.text.strip():
            out.append({"time": clock, "text": hashlib.sha256(norm_text(n.text).encode()).hexdigest()[:12]})
    return out


def all_marks() -> dict:
    try:
        return json.loads(MARKS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def chat_key(app: App, name: str) -> str:
    return f"{app.title}: {norm_name(name)}"


def get_mark(app: App, name: str, what: str) -> dict:
    """Прошлая отметка чата; what — read (сообщения) или photos (снимки). Отдельно: снимки забирают, не читая переписку."""
    return all_marks().get(chat_key(app, name), {}).get(what, {})


def put_mark(app: App, name: str, what: str, mark: dict) -> None:
    marks = all_marks()
    marks.setdefault(chat_key(app, name), {})[what] = {"when": time.strftime("%d.%m.%Y %H:%M"), **mark}
    MARKS.parent.mkdir(parents=True, exist_ok=True)
    MARKS.write_text(json.dumps(marks, ensure_ascii=False, indent=1), encoding="utf-8")


# Не нажимаем никогда, ни одной командой: звонки (в Viber они в шапке чата, прямо под «Save to gallery» просмотра) и
# удаление. Лучше лишний отказ, чем лишнее касание
CALL_ID = re.compile(r"call|voip", re.I)
NEVER_WORDS = re.compile(r"(?:(?:free|voice|video|audio|viber(?: out)?)[ -]*)?call|delete(?: .*)?|remove(?: .*)?|clear chat"
                         r"|(?:видео|аудио)?звонок|(?:по)?звонить|позвонить|удалить(?: .*)?|usuń(?: .*)?|zadzwoń", re.I)
# Отправляет: кнопки «отправить», голосовое и любая строка в окне выбора файла. Только из send и attach
SEND_IDS = {i for a in APPS.values() for i in a.send} | {"voice_note_btn"}


def never(n: Node) -> bool:
    return bool(CALL_ID.search(n.id)) or any(NEVER_WORDS.fullmatch(one_line(w)) for w in (n.text, n.desc) if w)


def sends(n: Node) -> bool:
    return n.id in SEND_IDS or n.package in FILE_PICKERS


def guard_tap(nodes: list[Node], n: Node, where=None, sending: bool = False) -> int:
    """Последняя проверка перед касанием — по экрану, прочитанному только что. where(узлы) — то ли окно открыто. Вернуть,
    который по счёту наш элемент среди одинаковых. Любое сомнение — отказ, и ничего не нажато.

    Откуда: 23.12.2026 касания по запомненным местам продолжались, когда просмотр фото уже закрылся, и вместо «Save to
    gallery» попали в «Free call» — собеседнику позвонили."""
    name = one_line(n.text or n.desc or n.id)
    if where is not None and not where(nodes):
        raise WrongScreen(f"открыто не то окно — «{name}» не нажато, дальше ничего не делаем")
    if n not in nodes:
        raise WrongScreen(f"«{name}» пропал с экрана или сдвинулся — не нажато, дальше ничего не делаем")
    if never(n) or sends(n) and not sending:
        raise WrongScreen(f"«{name}» — звонок, удаление или отправка: нажимать нельзя")
    x, y = n.center
    for other in nodes:
        hit = other.box[0] <= x < other.box[2] and other.box[1] <= y < other.box[3]
        if hit and (never(other) or other.id in SEND_IDS and not sending):
            raise WrongScreen(f"под «{name}» — кнопка звонка, удаления или отправки (#{other.id}): не нажато")
    alike = [m for m in nodes if (m.package, m.cls, m.full_id) == (n.package, n.cls, n.full_id)
             and (not n.text or m.text == n.text) and (not n.desc or m.desc == n.desc)]
    return alike.index(n)


@dataclass(frozen=True)
class Item:
    """Снимок или текст в переписке."""
    node: Node
    kind: str                        # photo / text
    text: str
    time: str
    side: str                        # слева — собеседник, справа — владелец телефона
    day: str


def inside(n: Node, box: tuple[int, int, int, int]) -> bool:
    return box[0] <= n.center[0] <= box[2] and box[1] <= n.center[1] <= box[3]


def chat_body(nodes: list[Node], app: App) -> tuple[int, int]:
    """Верх и низ переписки: между шапкой и полем ввода. Боком это всего около 650 точек."""
    mine = [n for n in nodes if n.package == app.package]
    top = max((n.box[3] for n in title_nodes(mine, app)), default=0)
    return top, min((n.box[1] for n in by_id(mine, app, app.entry)), default=max((n.box[3] for n in mine), default=0))


def chat_items(nodes: list[Node], app: App) -> list[Item]:
    """Снимки и тексты сверху вниз. Снимок — рамка, внутри которой нет ничего, кроме времени: звонок, файл, ссылка и
    голосовое подписаны, и касание их запустило бы (звонок — позвонил бы)."""
    nodes = [n for n in nodes if n.package == app.package]
    top, bottom = chat_body(nodes, app)
    body = [n for n in nodes if top <= n.center[1] < bottom]
    width = max((n.box[2] for n in nodes), default=0)
    boxes: list[Node] = []
    for i in PHOTO_BOX:
        for n in (n for n in body if n.id == i):
            words = [x for x in body if x.id != PHOTO_TIME and x is not n and inside(x, n.box)
                     and (x.text.strip() or x.id == "fileIconView")]
            if n.box[3] - n.box[1] >= 120 and not words and not any(inside(b, n.box) or inside(n, b.box) for b in boxes):
                boxes.append(n)
    days, times = [n for n in body if n.id == PHOTO_DAY], [n for n in body if n.id == PHOTO_TIME]
    out = []
    for n in boxes + [n for n in body if n.id == CHAT_TEXT and n.text.strip()]:
        near = [t for t in times if n.box[1] <= t.center[1] <= n.box[3] + 60]
        day = [d for d in days if d.center[1] <= n.center[1]]
        out.append(Item(n, "text" if n.id == CHAT_TEXT else "photo", one_line(n.text),
                        near[0].text.strip() if near else "", "слева" if n.box[0] < width - n.box[2] else "справа",
                        day[-1].text.strip() if day else ""))
    return sorted(out, key=lambda x: x.node.box[1])


def captions(items: list[Item], photo: Item) -> tuple[Item | None, Item | None]:
    """Ближайшие тексты выше и ниже снимка. Чья это подпись — не решаем: показываем оба."""
    at = items.index(photo)
    return (next((x for x in reversed(items[:at]) if x.kind == "text"), None),
            next((x for x in items[at + 1:] if x.kind == "text"), None))


@dataclass
class Taken:
    """Снимок, который открывали: что вышло и что вокруг."""
    head: str
    up: Item | None
    down: Item | None
    old: bool = False                # уже лежит в галерее телефона


def fill_captions(taken: list[Taken]) -> None:
    """Текст выше снимка ушёл за край экрана — взять через соседа. taken — от новых к старым: ближайший текст над новым
    снимком — тот, что под следующим старым; если под обоими один и тот же, между ними текста нет, и он же — над старым."""
    def same(a, b):
        return a is not None and b is not None and (a.text, a.time, a.side) == (b.text, b.time, b.side)
    for newer, older in reversed(list(zip(taken, taken[1:]))):
        if newer.up is None and older.down is not None:
            newer.up = older.up if same(older.down, newer.down) else older.down


def is_viewer(nodes: list[Node], app: App) -> bool:
    return bool(by_id(nodes, app, (VIEWER_IMAGE,)) and by_id(nodes, app, (VIEWER_SIGN,))
                and not any(CALL_ID.search(n.id) for n in nodes if n.package == app.package)
                and not by_id(nodes, app, app.entry))


def viewer_number(nodes: list[Node], app: App) -> str:
    """Счётчик просмотра «2/3»; не просмотр или счётчика нет — пусто."""
    return next((re.sub(r"\s", "", n.text) for n in nodes if n.package == app.package
                 and re.fullmatch(r"\s*\d+\s*/\s*\d+\s*", n.text)), "") if is_viewer(nodes, app) else ""


def save_menu(nodes: list[Node], app: App) -> bool:
    """Открыто меню просмотра. Самого просмотра под меню телефон не показывает (проверено 23.12.2026), поэтому он не
    обязателен; но кнопок звонка, поля ввода и имени чата на экране быть не должно."""
    return (any(n.package == app.package and n.text in MENU_SIGNS for n in nodes)
            and not any(CALL_ID.search(n.id) for n in nodes if n.package == app.package)
            and not by_id(nodes, app, app.entry) and chat_title(nodes, app) is None)


def gaps(numbers: list[int]) -> list[int]:
    """Номера снимков, которые пропустили по дороге: 7, 5 → [6]."""
    return [x for x in range(max(numbers), min(numbers), -1) if x not in numbers] if numbers else []


def new_files(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> list[str]:
    """Имена, которые появились или переписаны: {имя: (размер, время)} до и после сохранения."""
    return [n for n, v in after.items() if before.get(n) != v]


# ---------- телефон ----------

def adb(*args: str, timeout: float = 20) -> str:
    try:
        r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise Refused("нет программы adb: brew install --cask android-platform-tools") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"телефон не ответил за {timeout:.0f} с: проверьте кабель") from None
    if r.returncode:
        why = (r.stderr or r.stdout).strip()
        if re.search(r"device .*(not found|offline)|no devices", why):
            raise Refused("телефон отключился от Mac: проверить кабель и начать команду заново")
        raise Refused(f"adb: {why}")
    return r.stdout


def pick_device(listing: str, wanted: str = "") -> str:
    """Номер телефона из вывода «adb devices»; не готов — отказ с объяснением, что сделать человеку."""
    rows = [ln.split()[:2] for ln in listing.splitlines()[1:] if len(ln.split()) >= 2]
    if wanted:
        rows = [r for r in rows if r[0] == wanted]
    if not rows:
        raise Refused("телефон не виден: подключить кабель, на телефоне включена «Отладка по USB»")
    if len(rows) > 1:
        raise Refused("подключено несколько телефонов: какой — номером в FTREE_PHONE_SERIAL")
    serial, state = rows[0]
    if state == "unauthorized":
        raise Refused("телефон ждёт разрешения: на его экране нажать «Разрешить отладку по USB»")
    if state != "device":
        raise Refused(f"телефон подключён, но не отвечает ({state}): переподключить кабель")
    return serial


def lock_state(window: str, power: str) -> str:
    """locked / asleep / ready — по выводу dumpsys window и dumpsys power."""
    if re.search(r"isKeyguardShowing=true|mDreamingLockscreen=true|mShowingLockscreen=true", window):
        return "locked"
    return "ready" if "mWakefulness=Awake" in power else "asleep"


def server_pids(ps: str) -> list[str]:
    """Номера процессов служебной программы и её сторожа timeout — из «ps -A -o PID,ARGS». Не pkill: он убивал и свою
    же команду."""
    return re.findall(r"^\s*(\d+) (?:timeout .*)?app_process / com\.github\.uiautomator2\.Console\b", ps, re.M)


def launch_server(dev, port: int, apk_path: str | None = None):
    """Вместо launch_uiautomator библиотеки: то же самое, но под timeout. Кабель выдернули посреди команды — остановить
    программу уже нельзя, а её порт открыт всей сети Wi-Fi; через SERVER_LIFE секунд она закроется сама.
    Проверено на Android 17: без «-s KILL» программа остаётся жить, без trap обрыв связи убивает timeout, а не её."""
    from uiautomator2.core import MockAdbProcess
    conn = dev.shell(f"trap '' HUP; CLASSPATH='{apk_path or U2_APK}' timeout -s KILL {SERVER_LIFE} "
                     f"app_process / com.github.uiautomator2.Console -p {port}", stream=True)
    conn.conn.settimeout(None)
    return MockAdbProcess(conn)


class Tapper:
    """Единственный путь к касанию — для телефона и для его подмены в тестах: сначала guard_tap, потом click."""

    def tap(self, n: Node, where=None, sending: bool = False) -> None:
        nth = guard_tap(self.nodes(), n, where, sending)
        try:
            self.click(n, nth)
        except NotPressed as e:
            if sending:
                raise WrongScreen(f"{e}, но могло уйти. Не повторять — сначала rodo phone read") from e
            raise


class Phone(Tapper):
    """Телефон: подключается при первом обращении к экрану. В тестах — подмена с теми же методами."""

    def __init__(self) -> None:
        self.serial = pick_device(adb("devices"), os.environ.get("FTREE_PHONE_SERIAL", ""))
        self._u2 = None

    def shell(self, *args: str, timeout: float = 20) -> str:
        return adb("-s", self.serial, "shell", *args, timeout=timeout)

    def require_unlocked(self) -> None:
        state = lock_state(self.shell("dumpsys", "window"), self.shell("dumpsys", "power"))
        if state != "ready":
            raise Refused("экран заблокирован или погас: попросить владельца разблокировать (код не вводим)")

    @property
    def u2(self):
        if self._u2 is None:
            self.require_unlocked()
            import uiautomator2.core
            # Файл кладём сами: на Android 17 запись внутри библиотеки (adbutils) падает с «FAIL», а adb push работает.
            # Библиотека увидит тот же размер и писать не станет.
            apk = Path(uiautomator2.__file__).parent / "assets" / "u2.apk"
            if self.shell(f"stat -c %s {U2_APK} 2>/dev/null || true").strip() != str(apk.stat().st_size):
                adb("-s", self.serial, "push", str(apk), U2_APK, timeout=60)
            uiautomator2.core.launch_uiautomator = launch_server
            self.since = time.monotonic()
            self._u2 = uiautomator2.connect(self.serial)
        return self._u2

    def stop(self) -> None:
        """Остановить программу на телефоне. Пока она работает, порт 9008 открыт всей сети Wi-Fi без пароля — поэтому
        между командами её не держим, хотя так было бы быстрее."""
        if self._u2 is None:
            return
        self._u2 = None
        self.kill_server()

    def kill_server(self) -> None:
        pids = server_pids(self.shell("ps", "-A", "-o", "PID,ARGS"))
        if pids:
            self.shell(f"kill -9 {' '.join(pids)} 2>/dev/null || true")

    def nodes(self) -> list[Node]:
        return parse(self.u2.dump_hierarchy())

    def click(self, n: Node, nth: int) -> None:
        """Нажимает сам телефон, найдя элемент в этот же миг, — не по координатам: их мог бы занять уже другой элемент.
        Одинаковых несколько или нет текста (рамка снимка, значок) — нажимаем, только если стоит ровно на месте нашего."""
        want = {"packageName": n.package, "className": n.cls, "resourceId": n.full_id,
                "text": n.text, "description": n.desc}
        want = {k: v for k, v in want.items() if v}
        same = self.u2(**want).count
        for k in ([0] if same == 1 else sorted(range(same), key=lambda k: abs(k - nth))[:10]):
            one = self.u2(**want, instance=k)
            b = one.info["bounds"] if same > 1 or not (n.text or n.desc) else None
            if b is None or (b["left"], b["top"], b["right"], b["bottom"]) == n.box:
                if not self.u2.jsonrpc.click(one.selector):
                    raise NotPressed(f"телефон не нажал «{one_line(n.text or n.desc or n.id)}»")
                return
        raise WrongScreen(f"«{one_line(n.text or n.desc or n.id)}» пропал с экрана — не нажато")

    def back(self) -> None:
        self.u2.press("back")

    def set_text(self, n: Node, text: str) -> None:
        self.u2(resourceId=n.full_id).set_text(text)

    def scroll_back(self) -> None:
        self.u2.swipe_ext("down", scale=0.6)

    def scroll_body(self, top: int, bottom: int) -> None:
        """Тянуть переписку вниз, к старому. Не swipe_ext: он тянет от середины экрана, то есть вдвое меньше, чем просят."""
        x, high = self.u2.window_size()[0] // 2, bottom - top
        start = top + int(high * 0.2)
        self.u2.swipe(x, start, x, start + int(high * SCROLL_PART), duration=0.3)

    def scroll_down(self) -> None:
        self.u2.swipe_ext("up", scale=0.8)

    def refresh(self) -> None:
        """Долгая работа: подключиться заново раньше, чем сторож закроет программу посреди нажатия."""
        if self._u2 is not None and time.monotonic() - self.since > SERVER_LIFE / 2:
            self.stop()

    def files(self, folder: str) -> dict[str, tuple[int, int]]:
        """{имя: (размер, время)} файлов папки на телефоне."""
        out = self.shell(f"cd '{folder}' 2>/dev/null && stat -c '%s %Y %n' * 2>/dev/null || true")
        rows = (ln.split(" ", 2) for ln in out.splitlines())
        return {x[2]: (int(x[0]), int(x[1])) for x in rows if len(x) == 3}

    def sha(self, path: str) -> str:
        return self.shell(f"sha256sum '{path}'").split()[0]

    def pull(self, path: str, to: Path) -> None:
        adb("-s", self.serial, "pull", "-a", path, str(to), timeout=300)

    def start(self, app: App) -> None:
        self.require_unlocked()
        out = self.shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                         "-c", "android.intent.category.LAUNCHER", app.package).split()
        if not out or "/" not in out[-1]:
            raise Refused(f"{app.title} на телефоне не установлен")
        self.shell("am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
                   "-n", out[-1])

    def push(self, file: Path) -> str:
        target = f"{PHONE_DIR}/{file.name}"
        adb("-s", self.serial, "push", str(file), target, timeout=300)
        self.shell("am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d",
                   "'file://" + target.replace("'", "'\\''") + "'")
        return target


def wait_for(phone, found, seconds: float = 6):
    """Читать экран, пока found(узлы) не вернёт что-то; не дождались — None."""
    end = time.monotonic() + seconds
    while True:
        got = found(phone.nodes())
        if got or time.monotonic() > end:
            return got or None


def wait_still(phone, found, seconds: float = 6):
    """То же, но ответ должен совпасть в двух чтениях подряд — с местом на экране. Нажатие во время анимации пропадает
    или попадает в чужую строку, поэтому всё, что нажимаем, ищем так."""
    last = None

    def same(nodes):
        nonlocal last
        before, last = last, found(nodes)
        return last if last and last == before else None
    return wait_for(phone, same, seconds)


# ---------- команды ----------

def current_app(nodes: list[Node]) -> App:
    app = app_on_screen(nodes)
    if app is None:
        raise Refused("на экране не Viber и не WhatsApp")
    return app


def cmd_status(phone, _a) -> None:
    window, power = phone.shell("dumpsys", "window"), phone.shell("dumpsys", "power")
    state = {"locked": "заблокирован — нужен владелец", "asleep": "экран погас — нужен владелец",
             "ready": "разблокирован"}[lock_state(window, power)]
    focus = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^}\s]+)", window)
    touched = re.search(r"lastUserActivityTime=\d+ \((\d+) ms ago\)", power)
    print(f"телефон {phone.serial}: {state}")
    print(f"открыто: {focus.group(1) if focus else 'не видно'}")
    if touched:
        print(f"экран трогали {int(touched.group(1)) // 1000} с назад")


def cmd_screen(phone, _a) -> None:
    print("\n".join(compact(phone.nodes())) or "текста на экране нет — здесь поможет только снимок экрана")


def cmd_open(phone, a) -> None:
    app = APPS[a.app]
    phone.start(app)
    if not wait_for(phone, lambda ns: any(n.package == app.package for n in ns)):
        raise Refused(f"{app.title} не открылся: посмотреть rodo phone screen")
    print(f"{app.title} открыт")


def in_picker(nodes: list[Node]) -> bool:
    return any(n.package in FILE_PICKERS for n in nodes)


def leave_picker(phone) -> int:
    """Закрыть системное окно выбора файла, если оно на экране; на любом другом экране ничего не нажимать.
    Вернуть, сколько раз нажато «назад»."""
    for pressed in range(4):
        nodes = phone.nodes()
        if not in_picker(nodes):
            return pressed
        phone.back()
        # экран должен смениться и встать: «назад» посреди закрытия окна достался бы уже чату
        wait_still(phone, lambda ns: ns if ns != nodes else None, 2)
    return 4


def to_chat_list(phone, app: App) -> list[Node]:
    """Дойти до списка чатов кнопкой «назад»; из приложения не выходить."""
    leave_picker(phone)                                       # осталось поверх чата — приложение из-под него не поднять
    if not any(n.package == app.package for n in phone.nodes()):
        phone.start(app)
        wait_for(phone, lambda ns: any(n.package == app.package for n in ns))
    for _ in range(5):
        nodes = wait_for(phone, lambda ns: ns if chat_rows(ns, app) and by_id(ns, app, app.search) else None, 1.5)
        if nodes:
            return nodes
        if not any(n.package == app.package for n in phone.nodes()):
            break
        phone.back()
    raise Refused(f"список чатов {app.title} не нашёлся: посмотреть rodo phone screen")


def cmd_chats(phone, a) -> None:
    app = APPS[a.app]
    for n in chat_rows(to_chat_list(phone, app), app):
        print(f"{n.center[0]},{n.center[1]} {one_line(n.text)}")


def cmd_chat(phone, a) -> None:
    app = APPS[a.app]
    nodes = phone.nodes()
    if chat_title(nodes, app) != norm_name(a.name):
        nodes = to_chat_list(phone, app)
        row = wait_still(phone, lambda ns: find_row(ns, app, a.name), 1.5)
        if row is None:
            phone.tap(by_id(nodes, app, app.search)[0])
            field = wait_still(phone, lambda ns: by_id(ns, app, app.search_field))
            if not field:
                raise Refused("поле поиска не открылось")
            phone.set_text(field[0], a.name)
            row = wait_still(phone, lambda ns: find_row(ns, app, a.name, found=True))
        if row is None:
            raise Refused(f"чата «{a.name}» нет: имя должно совпасть буква в букву")
        def opened(ns):
            return chat_title(ns, app) == norm_name(a.name)
        phone.tap(row)
        if not wait_for(phone, opened, 3) and row in phone.nodes():
            phone.tap(row)          # WhatsApp пропускает касание сразу после предыдущего; строка на месте — ещё раз, один
        if not wait_for(phone, opened):
            raise Refused(f"чат «{a.name}» не открылся")
    print(f"открыт чат «{a.name}» ({app.title})")


def cmd_read(phone, a) -> None:
    nodes = phone.nodes()
    app = current_app(nodes)
    if chat_title(nodes, app) is None:
        raise Refused("открыт не чат")
    name = chat_title(nodes, app)
    old = get_mark(app, name, "read")
    if old:
        print(f"прочитано до сообщения {old['time']} (читали {old['when']})")

    def met(ns) -> bool:
        return any(m == {k: old.get(k) for k in m} for m in message_marks(ns, app))
    newest, reached = message_marks(nodes, app)[-1:], met(nodes)
    lines = messages(nodes, app)
    for _ in range(a.back):
        if reached and not a.all:
            print(f"выше уже прочитано {old['when']} — остановились; листать дальше — с --all")
            break
        phone.scroll_back()
        nodes = phone.nodes()
        if chat_title(nodes, app) is None:
            raise WrongScreen("чат закрылся — остановились")
        older = messages(nodes, app)
        if older == lines[:len(older)]:
            reached = True
            break                                             # дальше не крутится — начало переписки
        reached = reached or met(nodes)
        lines = join_back(older, lines)
    print("\n".join(lines))
    if old and not reached and not a.all:                     # между экранами и отметкой осталось непрочитанное
        print("⚠ до прошлой отметки не дошли, она остаётся прежней: между ними есть непрочитанное — read с большим N")
    elif newest:
        put_mark(app, name, "read", newest[0])


def settle(phone) -> list[Node]:
    """Экран после прокрутки: читать, пока два раза подряд не совпадёт."""
    return wait_still(phone, lambda ns: ns, 4) or phone.nodes()


def in_chat(app: App, name: str):
    return lambda ns: chat_title(ns, app) == norm_name(name)


def back_to_chat(phone, app: App, name: str) -> list[Node]:
    """Из просмотра (или его меню) — обратно в чат. «Назад» нажимаем, только когда видим, откуда выходим."""
    for _ in range(4):                                        # меню → просмотр → чат
        nodes = wait_for(phone, lambda ns: ns if in_chat(app, name)(ns) or is_viewer(ns, app) or save_menu(ns, app)
                         else None, 2)
        if nodes is None:
            break
        if in_chat(app, name)(nodes):
            return nodes
        phone.back()
        wait_for(phone, in_chat(app, name), 1)
    raise WrongScreen(f"из просмотра снимка не вернулись в чат «{name}» — остановились: посмотреть rodo phone screen")


def press_save(phone, app: App) -> None:
    """Нажать «сохранить» в просмотре: боком — кнопка на экране, вертикально — пункт меню."""
    def viewer(ns):
        return is_viewer(ns, app)

    def button(ns):
        return viewer(ns) and (by_id(ns, app, (SAVE_DIRECT,)) or by_id(ns, app, (VIEWER_MENU,)))
    found = wait_still(phone, button)
    if not found:
        raise Refused("кнопки сохранения и меню не нашлось — не сохранён")
    phone.tap(found[0], viewer)
    if found[0].id == SAVE_DIRECT:
        return
    menu = wait_still(phone, lambda ns: ns if save_menu(ns, app) else None)
    if not menu:
        raise Refused("меню просмотра не открылось — не сохранён")
    item = [n for n in menu if n.package == app.package and n.text == SAVE_ITEM]
    if not item:
        raise AlreadySaved(f"в меню нет «{SAVE_ITEM}»: этот снимок уже сохраняли, он в галерее телефона")
    phone.tap(item[0], lambda ns: save_menu(ns, app))


def wait_file(phone, before: dict[str, tuple[int, int]], seconds: float) -> tuple[list[str], dict[str, tuple[int, int]]]:
    """Ждать, пока файл появится и перестанет расти: (новые имена, вся папка)."""
    last, end = None, time.monotonic() + seconds
    while True:
        after = phone.files(PHOTOS_DIR)
        names = new_files(before, after)
        if names and last == after or time.monotonic() >= end and last is not None:
            return names, after
        last = after
        time.sleep(0.2)


def save_photo(phone, app: App, out: Path) -> str:
    """Открытый в просмотре снимок: сохранить в галерею → забрать на Mac → сверить. Строка итога.
    Кнопка загрузки (#downloadButton) остаётся на экране и у загруженного снимка, ждать по ней нельзя. Поэтому судим по
    файлу: не появился — один раз нажимаем загрузку и сохраняем снова."""
    before = phone.files(PHOTOS_DIR)
    press_save(phone, app)
    names, after = wait_file(phone, before, SAVE_SECONDS)
    if not names:
        load = by_id(phone.nodes(), app, (VIEWER_LOAD,))
        if load:
            phone.tap(load[0], lambda ns: is_viewer(ns, app))
            names, after = wait_file(phone, before, SAVE_SECONDS)
            end = time.monotonic() + LOAD_SECONDS
            while not names:
                try:
                    press_save(phone, app)
                except AlreadySaved:                          # первое нажатие всё-таки сработало: снимок новый, не граница
                    names, after = wait_file(phone, before, SAVE_SECONDS)
                    break
                names, after = wait_file(phone, before, SAVE_SECONDS)
                if time.monotonic() >= end:
                    break
    if not names:
        raise Refused("новый файл не появился: снимок не догрузился или его уже сохраняли — искать в "
                      f"{PHOTOS_DIR} на телефоне")
    if len(names) > 1:
        raise Refused(f"появилось сразу несколько файлов ({', '.join(names)}) — какой наш, неясно")
    name, size = names[0], after[names[0]][0]
    source, target = f"{PHOTOS_DIR}/{name}", out / name
    want = phone.sha(source)
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != want:
        raise Refused(f"в {out} уже есть другой файл {name} — не затираем")
    twins = [n for n, v in before.items() if n != name and v[0] == size and phone.sha(f"{PHOTOS_DIR}/{n}") == want]
    phone.pull(source, target)
    got = target.read_bytes()
    if len(got) != size or hashlib.sha256(got).hexdigest() != want:
        raise Refused(f"{name}: на Mac пришёл не тот же файл ({len(got)} байт вместо {size})")
    return (f"{target}  {pixels(target)}, {size} байт, совпал с телефоном"
            + (f"; ⚠ повтор: такой же файл уже был — {', '.join(twins)}" if twins else "; новый"))


def pixels(file: Path) -> str:
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(file) as im:
            small = max(im.size) < SMALL
            return f"{im.width}×{im.height}" + (" ⚠ маленький: проверить, не превью ли" if small else "")
    except UnidentifiedImageError:
        return "не картинка (видео?)"


@dataclass
class Walk:
    """Проход по снимкам чата от новых к старым. Граница — снимок, который уже сохраняли: старше всё забрано.
    Кроме одного случая: прошлый проход оборвался, не дойдя до границы. Тогда в отметке стоит below — номер, старше
    которого не смотрели; сохранённые снимки не старше него границей не считаются."""
    old: dict                        # прошлая отметка
    last: int | None                 # --last; None — все новые
    all: bool = False
    tried: int = 0
    saved: int = 0
    fine: list[int] = field(default_factory=list)       # номера, с которыми всё в порядке: забраны сейчас или раньше
    failed: list[int] = field(default_factory=list)
    border: bool = False             # встретили границу
    start: bool = False              # дошли до начала чата
    newest: str = ""                 # время самого нового снимка

    @property
    def full(self) -> bool:
        return self.tried >= self.last if self.last else self.saved + len(self.failed) >= PHOTOS_AT_ONCE

    def seen_before(self, number: int) -> None:
        self.border = self.border or number < self.old.get("below", number + 1)

    @property
    def stop(self) -> bool:
        return self.full or self.start or self.border and not self.all

    def mark(self) -> dict:
        """Новая отметка; below — только если осталось незабранное. Первую глубину (--last без отметки) выбрал человек:
        то, что старше, долгом не считаем."""
        out = {"time": self.newest, "number": max(self.fine)}
        left = [x + 1 for x in self.failed]
        if not (self.border or self.start or self.last and self.full and not self.old):
            left += [min(self.fine), self.old.get("below", min(self.fine))]
        return out | ({"below": min(left)} if left else {})


def cmd_photos(phone, a) -> None:
    app = APPS[a.app]
    if a.app != "viber":
        raise Refused(f"снимки из {app.title} не умеем: не на чем было проверить, а наугад нажимать нельзя")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    walk = Walk(get_mark(app, a.name, "photos"), a.last, a.all)
    if walk.old:
        print(f"прочитано до снимка №{walk.old['number']}, {walk.old['time'] or 'время не видно'} (забирали {walk.old['when']})"
              + ("; прошлый раз забрали не всё, дойдём до пропущенного" if "below" in walk.old else ""))
    cmd_chat(phone, a)
    nodes = settle(phone)
    if max((n.box[2] for n in nodes), default=0) > max((n.box[3] for n in nodes), default=0):
        print("телефон лежит боком: переписки видно мало. Поставить вертикально — будет быстрее")
    for _ in range(15):                                       # к самому низу: чат открывается и на непрочитанном
        phone.scroll_down()
        before, nodes = nodes, settle(phone)
        if chat_items(nodes, app) == chat_items(before, app):
            break
    taken: list[Taken] = []                                   # от новых к старым
    try:
        take_photos(phone, app, a, out, nodes, taken, walk)
    finally:                                                  # сорвалось посередине — уже забранное всё равно показать
        if walk.fine:
            put_mark(app, a.name, "photos", walk.mark())
        fill_captions(taken)
        for t in taken:
            print(f"\n{t.head}")
            for where, x in (("выше", t.up), ("ниже", t.down)):
                print(f"  {where}: " + (f"({x.side}, {x.time or '—'}) {x.text}" if x else "текста рядом на экране нет"))
    if any(t.old for t in taken):
        newest = sorted(phone.files(PHOTOS_DIR).items(), key=lambda x: -x[1][1])[:sum(t.old for t in taken) + 3]
        print(f"\nуже сохранённые — среди последних файлов {PHOTOS_DIR} (забрать: adb pull -a <файл>):")
        for name, (size, when) in newest:
            print(f"  {time.strftime('%d.%m.%Y %H:%M', time.localtime(when))}  {size} байт  {name}")
    print(f"\nсохранено {walk.saved}" + (f" из {a.last}" if a.last else "")
          + ", от новых к старым; какая подпись к какому снимку — решает человек")
    stopped = walk.border and not a.all
    if stopped:
        print("дальше уже забрано раньше — остановились; идти дальше — с --all")
    elif walk.full and not walk.start:
        print("старше не смотрели")
    if walk.failed or a.last and walk.saved < a.last and not stopped:
        raise Refused("забраны не все снимки — причины выше" if walk.failed or walk.full else
                      f"присланных снимков в чате нашлось {walk.tried}, просили {a.last}")


def take_photos(phone, app: App, a, out: Path, nodes: list[Node], taken: list[Taken], walk: Walk) -> None:
    """Снизу вверх по чату до границы прочитанного: открыть снимок, сохранить, записать в taken и walk."""
    done: set[str] = set()                                    # счётчики просмотра: снимок остаётся на экране после прокрутки
    waited, below = False, None                               # отложенный снимок и подпись под ним с прошлого экрана
    while not walk.stop:
        items = chat_items(nodes, app)
        put_off = shifted = False
        top, bottom = chat_body(nodes, app)
        room = bottom - 60 - int((bottom - top) * SCROLL_PART * 1.3)      # выше этой черты снимок после прокрутки не уедет
        for photo in [x for x in reversed(items) if x.kind == "photo" and x.side == "слева"]:      # свои не нужны
            up, down = captions(items, photo)
            if up is None and not waited and photo.node.center[1] < room:
                put_off, below = True, down                   # подпись выше экрана: прокрутить и вернуться к снимку
                break
            phone.refresh()
            if photo.node not in phone.nodes():
                shifted = True                                # пришло новое сообщение — разметку экрана снять заново
                break
            phone.tap(photo.node, in_chat(app, a.name))
            if not wait_for(phone, lambda ns: is_viewer(ns, app)):
                back_to_chat(phone, app, a.name)
                print(f"— {photo.time or 'без времени'}: просмотр не открылся, пропущен (наклейка?)")
                continue
            state = wait_for(phone, lambda ns: viewer_number(ns, app), 1.5) or "1/1"      # единственный снимок — без счётчика
            number = state.split("/")[0]                      # «3/3» станет «3/4», если пришлют ещё снимок
            walk.start = walk.start or number == "1"          # старше нет, дальше не листаем
            if number in done:
                back_to_chat(phone, app, a.name)
                continue
            done.add(number)
            walk.tried += 1
            walk.newest = walk.newest or " ".join(x for x in (photo.day, photo.time) if x)
            started, old = time.monotonic(), False
            try:
                result = save_photo(phone, app, out)
                walk.saved += 1
                walk.fine.append(int(number))
            except WrongScreen:
                raise                                         # не то окно — конец всей цепочке
            except Refused as e:
                ns = phone.nodes()
                if not is_viewer(ns, app) and not save_menu(ns, app):
                    raise WrongScreen(f"просмотр снимка закрылся сам ({e}) — остановились") from e
                result, old = f"✋ {e}", isinstance(e, AlreadySaved)
                (walk.fine if old else walk.failed).append(int(number))
                if old:
                    walk.seen_before(int(number))
            took = time.monotonic() - started
            taken.append(Taken(f"[{state}] {result}\n  прислал: «{a.name}» ({photo.side}), "
                               f"{' '.join(x for x in (photo.day, photo.time) if x) or 'время не видно'}; {took:.1f} с",
                               up, down or (below if waited else None), old))
            back_to_chat(phone, app, a.name)
            if walk.stop:
                break
        if walk.stop:
            break
        if shifted:
            nodes = settle(phone)
            continue
        if not in_chat(app, a.name)(nodes := phone.nodes()):
            raise WrongScreen("открыт уже не тот чат — остановились")
        phone.scroll_body(top, bottom)
        before, nodes = nodes, settle(phone)
        moved = chat_items(nodes, app) != chat_items(before, app)
        if not moved and not put_off:
            left = min((int(x) for x in done), default=1) - 1
            if left:
                print(f"⚠ начало чата, а в просмотре есть ещё старше: {left} — в чате их не видно (свои, видео или удалённое сообщение)")
            walk.start = True
            break                                             # начало переписки
        waited = put_off
    missed = gaps([int(x) for x in done])
    if missed:
        print(f"⚠ по счётчику просмотра пропущены №{', №'.join(map(str, missed))}: свои, видео или проскочили при прокрутке")


def the_field(phone) -> tuple[list[Node], App, Node]:
    nodes = phone.nodes()
    app = current_app(nodes)
    fields = by_id(nodes, app, app.entry)
    if chat_title(nodes, app) is None or len(fields) != 1:
        raise Refused("открыт не чат или поле ввода не видно")
    return nodes, app, fields[0]


def cmd_draft(phone, a) -> None:
    text = Path(a.file).read_text(encoding="utf-8") if a.file else a.text
    if not text or not text.strip():
        raise Refused("нет текста черновика")
    nodes, app, field = the_field(phone)
    if chat_title(nodes, app) != norm_name(a.to):
        raise Refused(f"открыт чат «{chat_title(nodes, app)}», а черновик для «{a.to}»")
    if typed_text(nodes, app, field) not in ("", norm_text(text)) and not a.replace:
        raise Refused("в поле уже есть чей-то черновик; заменить — с --replace")
    phone.set_text(field, norm_text(text))
    if typed_text(*the_field(phone)) != norm_text(text):
        raise Refused("текст встал в поле с искажением — не отправлять, стереть: rodo phone clear")
    print(f"черновик в поле чата «{a.to}», не отправлен")


def cmd_clear(phone, _a) -> None:
    phone.set_text(the_field(phone)[2], "")
    if typed_text(*the_field(phone)):
        raise Refused("поле не очистилось")
    print("поле пустое")


def cmd_send(phone, a) -> None:
    text = Path(a.file).read_text(encoding="utf-8") if a.file else a.text or ""
    nodes = settle(phone)                                     # подсказка Viber сдвигает поле — дать ей встать
    app = check_send(nodes, a.to, text, a.yes_send)

    def ready(ns):                                            # имя и текст — ещё раз, по экрану в миг касания
        return check_send(ns, a.to, text, a.yes_send) is app
    buttons = by_id(nodes, app, app.send)
    if len(buttons) != 1:
        raise Refused("кнопка отправки не видна — ничего не нажато")
    phone.tap(buttons[0], ready, sending=True)
    if not wait_for(phone, lambda ns: [n for n in by_id(ns, app, app.entry) if not typed_text(ns, app, n)]):
        raise Refused("кнопка нажата, но текст остался в поле. Не повторять — посмотреть rodo phone read")
    print(f"отправлено: «{a.to}» ({app.title}). Проверить: rodo phone read")


def file_item(nodes: list[Node], app: App) -> list[Node]:
    """Пункт «Файл» меню вложений. Сообщение с таким же словом — не пункт."""
    return [n for n in nodes if n.package == app.package and n.id not in MESSAGE_TEXT
            and (n.text in app.attach_file or n.desc in app.attach_file)]


def cmd_attach(phone, a) -> None:
    file = Path(a.path)
    if not file.is_file():
        raise Refused(f"нет файла {file}")
    leave_picker(phone)
    nodes = settle(phone)
    app = check_send(nodes, a.to, None, a.yes_send)

    def ready(ns):
        return check_send(ns, a.to, None, a.yes_send) is app
    is_open = app.menu_stays and bool(file_item(nodes, app))      # меню осталось с прошлого раза: «+» его закрыл бы
    buttons = by_id(nodes, app, app.attach)
    if not is_open and len(buttons) != 1:
        raise Refused("кнопка «приложить» не видна")
    phone.push(file)
    if not is_open:
        phone.tap(buttons[0], ready)
    item = wait_still(phone, lambda ns: file_item(ns, app))
    if not item:
        raise Refused("пункт «Файл» не нашёлся: посмотреть rodo phone screen")
    try:
        phone.tap(item[0], ready if is_open else None)
    except NotPressed:                                        # меню исчезает в миг нажатия; верим только открывшемуся окну
        if not wait_for(phone, in_picker, 4):
            raise
    if app.browse:
        other = wait_still(phone, lambda ns: by_id(ns, app, app.browse))
        if not other:
            raise Refused("пункт «другие файлы» не нашёлся: посмотреть rodo phone screen")
        phone.tap(other[0])

    def file_rows(ns):
        return [n for n in ns if n.package in FILE_PICKERS and n.text == file.name]

    def picker_closed(ns):
        return not in_picker(ns)
    rows = wait_still(phone, file_rows)
    if not rows or len(rows) != 1:
        raise Refused(f"в окне выбора файла «{file.name}» не виден или не один — ничего не выбрано")
    phone.tap(rows[0], sending=True)                                        # Viber с этого места уже отправляет
    if not wait_for(phone, picker_closed, PICK_SECONDS):
        # При выборе окно закрывается. Открыто — значит, нажатие пропало (23.12.2026): ещё раз, но только один
        rows = wait_still(phone, file_rows, 1.5)
        if rows and len(rows) == 1:
            try:
                phone.tap(rows[0], sending=True)
            except WrongScreen as e:                          # окно закрылось в последний миг: первое нажатие сработало
                raise WrongScreen(f"{e}. Файл мог уйти с первого нажатия. Не повторять — сначала rodo phone read") from e
            wait_for(phone, picker_closed, PICK_SECONDS)
        if leave_picker(phone):                               # 0 — окно уже закрылось само, файл выбран
            raise Refused("нажатие на файл не сработало: файл не выбран, ничего не отправлено")
    if not app.file_sends_at_once:
        preview = wait_still(phone, lambda ns: by_id(ns, app, app.send))
        if not preview:
            raise Refused("файл выбран, но кнопка отправки не появилась: посмотреть rodo phone screen")
        phone.tap(preview[0], sending=True)
    here = in_chat(app, a.to)
    if not wait_for(phone, here, 20):
        raise Refused("файл выбран, но чат не вернулся на экран. Не повторять — посмотреть rodo phone screen")
    # меню не видно — «назад» не нажимаем: он вышел бы из чата
    if app.menu_stays and wait_still(phone, lambda ns: here(ns) and file_item(ns, app), 1.5):
        phone.back()
        if not wait_for(phone, lambda ns: here(ns) and not file_item(ns, app)):
            raise Refused("файл отправлен, но меню вложений не закрылось или чат уже не тот. Не повторять — посмотреть "
                          "rodo phone screen")
    print(f"файл {file.name} отправлен: «{a.to}» ({app.title}). Проверить: rodo phone read")


def cmd_bench(phone, a) -> None:
    def timed(f) -> float:
        t = time.perf_counter()
        f()
        return time.perf_counter() - t

    def old() -> None:
        adb("-s", phone.serial, "exec-out", "uiautomator", "dump", "/dev/tty", timeout=60)

    phone.require_unlocked()
    before = [timed(old) for _ in range(a.times)]
    first = timed(phone.nodes)
    after = [timed(phone.nodes) for _ in range(a.times)]
    for name, xs in (("uiautomator dump", before), ("новый, первый запуск", [first]), ("новый, повторы", after)):
        print(f"{name}: среднее {sum(xs) / len(xs):.2f} с ({', '.join(f'{x:.2f}' for x in xs)})")


def cmd_cleanup(phone, _a) -> None:
    phone.kill_server()
    phone.shell("rm", "-f", U2_APK)
    phone.shell("rmdir /data/local/tmp/u2 2>/dev/null || true")   # пустая папка, её создаёт программа из u2.apk
    print("служебный файл с телефона удалён; при следующей команде он поставится снова")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rodo phone", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, run):
        s = sub.add_parser(name)
        s.set_defaults(run=run)
        return s

    for name, run in (("status", cmd_status), ("screen", cmd_screen), ("clear", cmd_clear), ("cleanup", cmd_cleanup)):
        add(name, run)
    for name, run in (("open", cmd_open), ("chats", cmd_chats), ("chat", cmd_chat)):
        add(name, run).add_argument("app", choices=sorted(APPS))
    sub.choices["chat"].add_argument("name")
    ph = add("photos", cmd_photos)
    ph.add_argument("app", choices=sorted(APPS))
    ph.add_argument("name")
    ph.add_argument("--last", type=int, help=f"только N последних; без числа — все новые, до {PHOTOS_AT_ONCE} за раз")
    ph.add_argument("--out", required=True)
    rd = add("read", cmd_read)
    rd.add_argument("back", type=int, nargs="?", default=0)
    for x in (ph, rd):
        x.add_argument("--all", action="store_true", help="не останавливаться на прочитанном раньше")
    add("bench", cmd_bench).add_argument("times", type=int, nargs="?", default=5)
    d = add("draft", cmd_draft)
    d.add_argument("text", nargs="?")
    d.add_argument("--file")
    d.add_argument("--to", required=True)
    d.add_argument("--replace", action="store_true")
    s = add("send", cmd_send)
    what = s.add_mutually_exclusive_group(required=True)
    what.add_argument("--text")
    what.add_argument("--file")
    f = add("attach", cmd_attach)
    f.add_argument("path")
    for x in (s, f):
        x.add_argument("--to", required=True)
        x.add_argument("--yes-send", action="store_true")
    return p


def split_commands(argv: list[str]) -> list[list[str]]:
    """«chat … + read 2» → две команды; плюс — отдельным словом."""
    out: list[list[str]] = [[]]
    for w in argv:
        if w == "+":
            out.append([])
        else:
            out[-1].append(w)
    return out


def main(argv: list[str]) -> int:
    p = parser()
    steps = [p.parse_args(words) for words in split_commands(argv)]   # опечатка в любой — не начинаем ни одной
    try:
        phone = Phone()
        try:
            for a in steps:
                a.run(phone, a)
        finally:
            phone.stop()
    except Refused as e:
        print(f"✋ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
