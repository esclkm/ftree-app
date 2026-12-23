#!/usr/bin/env python3
"""Viber и WhatsApp на телефоне Android, подключённом по USB: экран читается текстом, без картинок.

  rodo phone status                       подключён ли, разблокирован ли, что открыто, давно ли трогали экран
  rodo phone screen                       текущий экран: текст, описание, координаты
  rodo phone open viber|whatsapp          открыть приложение
  rodo phone chats viber|whatsapp         список чатов на экране (чаты не открывает)
  rodo phone chat viber|whatsapp "Имя"    найти чат по точному имени и открыть (сообщения станут прочитанными!)
  rodo phone read [N]                     переписка на экране; N — прокрутить назад ещё на N экранов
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
import os
import re
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

U2_APK = "/data/local/tmp/u2.apk"
SERVER_LIFE = 120                    # с: дольше программа на телефоне не живёт, даже если выдернули кабель
PHONE_DIR = "/sdcard/Download"
# Не приложение: часы, батарея, кнопки «назад/домой» и клавиатуры — при показе экрана это шум
NOISE = ("com.android.systemui", "com.samsung.android.honeyboard", "com.google.android.inputmethod.latin",
         "com.touchtype.swiftkey")
FILE_PICKERS = ("com.google.android.documentsui", "com.android.documentsui")


class Refused(Exception):
    """Дальше нельзя: что-то не совпало или телефон не готов. Текст — для человека."""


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


# Номера элементов (resource-id) без имени пакета
APPS = {
    "viber": App("Viber", "com.viber.voip",
                 chat_title=("title",), bar=("toolbar",), row_name=("from",), found_name=("title",),
                 entry=("send_text",), send=("btn_send",),
                 search=("menu_search",), search_field=("search_src_text",),
                 attach=("options_menu_open_more",), attach_file=("File", "Файл", "Plik"),
                 browse=(), empty_sign=(), file_sends_at_once=True),
    "whatsapp": App("WhatsApp", "com.whatsapp",
                    chat_title=("conversation_contact_name",), bar=(), row_name=("conversations_row_contact_name",),
                    found_name=("conversations_row_contact_name",),
                    entry=("entry",), send=("send",),
                    search=("search_bar_inner_layout", "menuitem_search"), search_field=("search_input", "search_src_text"),
                    attach=("input_attach_button",), attach_file=("Document", "Документ", "Dokument"),
                    browse=("browseOtherDocs",), empty_sign=("voice_note_btn",), file_sends_at_once=False),
}


MESSAGE_HITS = ("search_message_list_result",)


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
                        hint=e.get("hint", "")))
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


# ---------- телефон ----------

def adb(*args: str, timeout: float = 20) -> str:
    try:
        r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise Refused("нет программы adb: brew install --cask android-platform-tools") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"телефон не ответил за {timeout:.0f} с: проверьте кабель") from None
    if r.returncode:
        raise Refused(f"adb: {(r.stderr or r.stdout).strip()}")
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


class Phone:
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

    def tap(self, n: Node) -> None:
        """Нажать на элемент. Ищет и нажимает сам телефон, одним действием: пока ответ шёл бы до Mac и обратно, экран
        мог сдвинуться. Одинаковых несколько — различить их можно только местом, тогда по координатам."""
        want = {"packageName": n.package, "className": n.cls, "resourceId": f"{n.package}:id/{n.id}" if n.id else "",
                "text": n.text, "description": n.desc}
        it = self.u2(**{k: v for k, v in want.items() if v})
        same = it.count
        if same == 0:
            raise Refused(f"«{one_line(n.text or n.desc or n.id)}» пропал с экрана — не нажато")
        if same > 1:
            self.u2.click(*n.center)
        elif not self.u2.jsonrpc.click(it.selector):
            raise Refused(f"телефон не нажал «{one_line(n.text or n.desc or n.id)}»")

    def back(self) -> None:
        self.u2.press("back")

    def set_text(self, n: Node, text: str) -> None:
        self.u2(resourceId=f"{n.package}:id/{n.id}").set_text(text)

    def scroll_back(self) -> None:
        self.u2.swipe_ext("down", scale=0.6)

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


def to_chat_list(phone, app: App) -> list[Node]:
    """Дойти до списка чатов кнопкой «назад»; из приложения не выходить."""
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
    lines = messages(nodes, app)
    for _ in range(a.back):
        phone.scroll_back()
        older = messages(phone.nodes(), app)
        if older == lines[:len(older)]:
            break                                             # дальше не крутится — начало переписки
        lines = join_back(older, lines)
    print("\n".join(lines))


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
    nodes = phone.nodes()
    app = check_send(nodes, a.to, text, a.yes_send)
    buttons = by_id(nodes, app, app.send)
    if len(buttons) != 1:
        raise Refused("кнопка отправки не видна — ничего не нажато")
    phone.tap(buttons[0])
    if not wait_for(phone, lambda ns: [n for n in by_id(ns, app, app.entry) if not typed_text(ns, app, n)]):
        raise Refused("кнопка нажата, но текст остался в поле. Не повторять — посмотреть rodo phone read")
    print(f"отправлено: «{a.to}» ({app.title}). Проверить: rodo phone read")


def cmd_attach(phone, a) -> None:
    file = Path(a.path)
    if not file.is_file():
        raise Refused(f"нет файла {file}")
    nodes = phone.nodes()
    app = check_send(nodes, a.to, None, a.yes_send)
    buttons = by_id(nodes, app, app.attach)
    if len(buttons) != 1:
        raise Refused("кнопка «приложить» не видна")
    phone.push(file)
    phone.tap(buttons[0])
    item = wait_still(phone, lambda ns: [n for n in ns if n.package == app.package
                                       and (n.text in app.attach_file or n.desc in app.attach_file)])
    if not item:
        raise Refused("пункт «Файл» не нашёлся: посмотреть rodo phone screen")
    phone.tap(item[0])
    if app.browse:
        other = wait_still(phone, lambda ns: by_id(ns, app, app.browse))
        if not other:
            raise Refused("пункт «другие файлы» не нашёлся: посмотреть rodo phone screen")
        phone.tap(other[0])
    rows = wait_still(phone, lambda ns: [n for n in ns if n.package in FILE_PICKERS and n.text == file.name])
    if not rows or len(rows) != 1:
        raise Refused(f"в окне выбора файла «{file.name}» не виден или не один — ничего не выбрано")
    phone.tap(rows[0])                                        # Viber с этого места уже отправляет
    if not app.file_sends_at_once:
        preview = wait_still(phone, lambda ns: by_id(ns, app, app.send))
        if not preview:
            raise Refused("файл выбран, но кнопка отправки не появилась: посмотреть rodo phone screen")
        phone.tap(preview[0])
    if not wait_for(phone, lambda ns: chat_title(ns, app) == norm_name(a.to), 20):
        raise Refused("файл выбран, но чат не вернулся на экран. Не повторять — посмотреть rodo phone screen")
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
    add("read", cmd_read).add_argument("back", type=int, nargs="?", default=0)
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
