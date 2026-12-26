"""Телефон (phone.py): разбор экрана и отказы отправки. Телефон не нужен: экраны и имена вымышлены."""
import contextlib
import hashlib
import io
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from dataclasses import replace
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phone as ph  # noqa: E402
from PIL import Image as ph_image  # noqa: E402


def setUpModule():
    """Настоящие отметки тесты не трогают: на время модуля они во временной папке."""
    folder = Path(tempfile.mkdtemp(prefix="phone-marks-"))
    unittest.addModuleCleanup(shutil.rmtree, folder, ignore_errors=True)
    unittest.addModuleCleanup(setattr, ph, "MARKS", ph.MARKS)
    ph.MARKS = folder / "phone_read.json"


def forget():
    ph.MARKS.unlink(missing_ok=True)


ANNA, TEXT = "Анна Ясенева", "Добрый день!\nКак дела?"


def el(app, id_, text="", y=0, cls="TextView", **kw):
    pkg = ph.APPS[app].package
    a = {"text": text, "resource-id": f"{pkg}:id/{id_}" if id_ else "", "class": f"android.widget.{cls}",
         "package": pkg, "bounds": f"[0,{y}][1000,{y + 50}]", **{k.replace("_", "-"): v for k, v in kw.items()}}
    return "<node " + " ".join(f'{k}="{escape(v).replace(chr(10), "&#10;")}"' for k, v in a.items()) + "/>"


def screen(*nodes):
    return "<hierarchy>" + "".join(nodes) + "</hierarchy>"


def chat(app="whatsapp", name=ANNA, typed=TEXT, lines=("Привет", "10:15")):
    a = ph.APPS[app]
    return screen(*(el(app, b, "", 90, "ViewGroup", bounds="[0,90][1000,200]") for b in a.bar),
                  el(app, a.chat_title[0], name, 100),
                  *(el(app, "message_text", t, 300 + 60 * i) for i, t in enumerate(lines)),
                  el(app, a.entry[0], typed, 2000, cls="EditText", hint="" if app == "whatsapp" else "Сообщение"),
                  el(app, a.attach[0], "", 2060, clickable="true"),
                  # WhatsApp: у пустого поля вместо «отправить» — голосовое, а подсказка выглядит обычным текстом
                  el(app, "voice_note_btn" if app == "whatsapp" and typed in ("", "Сообщение") else a.send[0], "", 2120,
                     clickable="true"))


def chat_list(*names, app="whatsapp"):
    a = ph.APPS[app]
    return screen(el(app, a.search[0], "Поиск", 100, clickable="true"),
                  *(el(app, a.row_name[0], n, 300 + 60 * i) for i, n in enumerate(names)))


class FakePhone(ph.Tapper):
    """Экраны по очереди: каждое нажатие, «назад» или прокрутка переключает на следующий."""
    serial = "TEST"

    def __init__(self, *screens):
        self.screens, self.taps, self.typed, self.pushed = list(screens), [], [], []

    def nodes(self):
        return ph.parse(self.screens[0])

    def next(self):
        if len(self.screens) > 1:
            self.screens.pop(0)

    def click(self, n, nth):
        self.taps.append(n.id or n.text)
        self.next()

    def back(self):
        self.next()

    scroll_back = back

    def set_text(self, n, text):
        self.typed.append(text)
        self.next()

    def push(self, file):
        self.pushed.append(file.name)


def run(phone, *argv):
    a = ph.parser().parse_args(argv)
    with contextlib.redirect_stdout(io.StringIO()) as out:
        a.run(phone, a)
    return out.getvalue()


class Screen(unittest.TestCase):
    def test_compact_keeps_readable_drops_empty(self):
        lines = ph.compact(ph.parse(screen(
            el("viber", "", "", 10, cls="FrameLayout"), el("viber", "from", "Анна  Ясенева", 100),
            el("viber", "fab", "", 200, clickable="true"), el("viber", "x", "", 300, content_desc="Позвонить"),
            el("viber", "gone", "за краем", 0, bounds="[0,0][0,0]"))))
        self.assertEqual(lines, ["500,125 #from Анна Ясенева", "500,225 кнопка #fab", "500,325 #x Позвонить"])

    def test_still_sliding_in_is_not_on_screen(self):
        nodes = ph.parse(screen(el("viber", "", "", 0, "FrameLayout"), el("viber", "a", "едет", 9, bounds="[1283,9][1789,60]")))
        self.assertEqual([n.text for n in nodes], [""])

    def test_password_is_not_read(self):
        self.assertNotIn("тайна", "".join(ph.compact(ph.parse(screen(
            el("viber", "p", "тайна", 10, cls="EditText", password="true"))))))

    def test_hint_is_not_a_draft(self):
        self.assertEqual(ph.parse(screen(el("viber", "send_text", "Сообщение", 9, "EditText", hint="Сообщение")))[0].value, "")

    def test_invisible_marks_ignored_letters_not(self):
        self.assertEqual(ph.norm_name("\u200eАнна\u00a0 Ясенева\u200f"), ph.norm_name(ANNA))
        self.assertNotEqual(ph.norm_name("Aнна Ясенева"), ph.norm_name(ANNA))       # первая буква — латинская

    def test_messages_between_title_and_field(self):
        nodes = ph.parse(chat(lines=("Привет", "10:15", "Да")))
        self.assertEqual(ph.messages(nodes, ph.APPS["whatsapp"]), ["Привет", "10:15", "Да"])

    def test_join_back(self):
        self.assertEqual(ph.join_back(["а", "б", "в"], ["б", "в", "г"]), ["а", "б", "в", "г"])
        self.assertEqual(ph.join_back(["а", "б", "в"], ["(обрезано)", "в", "г"]), ["а", "б", "в", "г"])
        self.assertEqual(ph.join_back(["а"], ["я"]), ["а", "…", "я"])               # разрыв виден, а не скрыт

    def test_device_and_lock(self):
        head = "List of devices attached\n"
        self.assertEqual(ph.pick_device(head + "AAA\tdevice\n"), "AAA")
        for bad in ("", "AAA\tunauthorized\n", "AAA\toffline\n", "AAA\tdevice\nBBB\tdevice\n"):
            with self.assertRaises(ph.Refused):
                ph.pick_device(head + bad)
        self.assertEqual(ph.lock_state("isKeyguardShowing=true", "mWakefulness=Awake"), "locked")
        self.assertEqual(ph.lock_state("isKeyguardShowing=false", "mWakefulness=Asleep"), "asleep")
        self.assertEqual(ph.lock_state("isKeyguardShowing=false", "mWakefulness=Awake"), "ready")


class Send(unittest.TestCase):
    def refused(self, phone, *argv):
        with self.assertRaises(ph.Refused):
            run(phone, *argv)
        self.assertEqual((phone.taps, phone.pushed), ([], []), "после отказа ничего не нажато")

    def test_sends_when_all_matches(self):
        for app in ph.APPS:
            p = FakePhone(chat(app), chat(app, typed="Сообщение"))
            run(p, "send", "--to", ANNA, "--text", TEXT, "--yes-send")
            self.assertEqual(p.taps, [ph.APPS[app].send[0]])

    def test_refuses(self):
        for app in ph.APPS:
            a = ph.APPS[app]
            no_title = screen(el(app, a.entry[0], TEXT, 2000, cls="EditText"), el(app, a.send[0], "", 2100))
            cases = {"чужой чат": (chat(app, "Анна Ясенская"), ["--yes-send"]),
                     "другой текст": (chat(app, typed=TEXT + "!"), ["--yes-send"]),
                     "пустое поле": (chat(app, typed="Сообщение"), ["--yes-send"]),
                     "имя не видно": (no_title, ["--yes-send"]),
                     "нет разрешения": (chat(app), [])}
            for why, (xml, flag) in cases.items():
                with self.subTest(app=app, why=why):
                    self.refused(FakePhone(xml), "send", "--to", ANNA, "--text", TEXT, *flag)

    def test_title_only_from_bar(self):
        """Заголовок внутри переписки не сойдёт за имя чата — ни вместо него, ни вместе с ним."""
        inner = el("viber", "title", ANNA, 700)
        self.refused(FakePhone(chat("viber", "Другая").replace("</hierarchy>", inner + "</hierarchy>")),
                     "send", "--to", ANNA, "--text", TEXT, "--yes-send")
        nodes = ph.parse(chat("viber").replace("</hierarchy>", el("viber", "title", "Заметка", 700) + "</hierarchy>"))
        self.assertEqual(ph.chat_title(nodes, ph.APPS["viber"]), ANNA)

    def test_not_a_messenger(self):
        self.refused(FakePhone(chat().replace("com.whatsapp", "org.example")), "send", "--to", ANNA, "--text", TEXT,
                     "--yes-send")

    def test_attach_is_sending(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            for xml, flag in ((chat("viber", typed=""), []), (chat("viber", "Другая", ""), ["--yes-send"]),
                              (chat("viber"), ["--yes-send"])):                      # в поле остался черновик
                self.refused(FakePhone(xml), "attach", f.name, "--to", ANNA, *flag)

    def test_attach_picks_exact_file(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            name, empty = Path(f.name).name, chat("viber", typed="")
            menu = screen(el("viber", "", "File", 500))
            files = lambda n: screen(el("viber", "", n, 500).replace("com.viber.voip", ph.FILE_PICKERS[0]))  # noqa: E731
            p = FakePhone(empty, menu, files(name), empty)
            run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual((p.taps, p.pushed), (["options_menu_open_more", "File", name], [name]))
            # WhatsApp: ещё «другие файлы» по дороге и отдельное «отправить» после просмотра
            empty = chat(typed="")
            p = FakePhone(empty, screen(el("whatsapp", "", "Document", 500)),
                          screen(el("whatsapp", "browseOtherDocs", "", 500, clickable="true")),
                          files(name), screen(el("whatsapp", "send", "", 900, clickable="true")), empty)
            run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual(p.taps, ["input_attach_button", "Document", "browseOtherDocs", name, "send"])


class FakeAttach(ph.Tapper):
    """Чат Viber с меню вложений: «+» открывает и закрывает его, после отправки оно остаётся открытым."""

    def __init__(self, name, menu=False, stays=True, lies="", picker=True, lines=("Привет",), deaf=0, at="chat"):
        """lies — на каком нажатии телефон ответит «не нажал»; picker — откроется ли окно выбора файла;
        deaf — сколько нажатий на файл пропадёт; at — что на экране сначала."""
        self.name, self.menu, self.stays, self.lies, self.picker, self.lines = name, menu, stays, lies, picker, lines
        self.deaf, self.at, self.taps, self.backs = deaf, at, [], 0

    def nodes(self):
        if self.at == "list":
            return ph.parse(chat_list(ANNA, app="viber"))
        if self.at == "picker":
            return ph.parse(screen(el("viber", "", self.name, 500).replace("com.viber.voip", ph.FILE_PICKERS[0])))
        if self.at == "other":
            return ph.parse(screen(el("viber", "", self.name, 500).replace("com.viber.voip", "org.example")))
        said = [el("viber", "textMessageView", t, 300 + 60 * i) for i, t in enumerate(self.lines)]
        menu = [el("viber", "", t, 2200 + 60 * i) for i, t in enumerate(("Gallery", "File"))] if self.menu else []
        return ph.parse(chat("viber", typed="", lines=()).replace("</hierarchy>", "".join(said + menu) + "</hierarchy>"))

    def click(self, n, nth):
        word = n.text or n.id
        self.taps.append(word)
        if word == "options_menu_open_more":
            self.menu = not self.menu
        elif word == "File" and self.picker:
            self.at = "picker"
        elif word == self.name and self.deaf:
            self.deaf -= 1
        elif word == self.name:
            self.at, self.menu = "chat", self.stays
        elif word == ANNA:
            self.at = "chat"
        if word == self.lies:
            raise ph.NotPressed(f"телефон не нажал «{word}»")

    def back(self):
        self.backs += 1
        if self.at == "picker":
            self.at = "chat"                                  # меню под окном остаётся как было
        else:
            self.at, self.menu = ("chat" if self.menu else "list"), False

    def push(self, file):
        pass

    def start(self, app):
        """Приложение не поднимается поверх чужого окна — как было на телефоне."""


class AttachMenu(unittest.TestCase):
    """Меню вложений Viber на телефоне 23.12.2026: остаётся открытым, а «не нажал» бывает ложным."""

    def go(self, **kw):
        with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            p = FakeAttach(Path(f.name).name, **kw)
            try:
                run(p, "attach", f.name, "--to", ANNA, "--yes-send")
                p.said = ""
            except ph.Refused as e:
                p.said = str(e)
            return p

    def test_menu_is_closed_after_sending(self):
        p = self.go()
        self.assertEqual((p.said, p.taps, p.backs), ("", ["options_menu_open_more", "File", p.name], 1))
        self.assertEqual((p.at, p.menu), ("chat", False))

    def test_no_back_when_menu_closed_itself(self):
        """«Назад» без меню вышел бы из чата; слово «File» в сообщении — не меню."""
        p = self.go(stays=False, lines=("File",))
        self.assertEqual((p.said, p.taps, p.backs, p.at), ("", ["options_menu_open_more", "File", p.name], 0, "chat"))

    def test_whatsapp_document_in_chat_is_not_a_menu(self):
        """В WhatsApp меню закрывается само, а «Document» в переписке — присланный файл."""
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            old = chat(typed="").replace("</hierarchy>", el("whatsapp", "icon", "", 700, content_desc="Document") + "</hierarchy>")
            p = FakePhone(old, screen(el("whatsapp", "", "Document", 500)),
                          screen(el("whatsapp", "browseOtherDocs", "", 500)),
                          screen(el("whatsapp", "", Path(f.name).name, 500).replace("com.whatsapp", ph.FILE_PICKERS[0])),
                          screen(el("whatsapp", "send", "", 900)), old)
            p.back = lambda: self.fail("«назад» вышел бы из чата")
            run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual(p.taps[0], "input_attach_button")

    def test_open_menu_is_not_toggled(self):
        p = self.go(menu=True)
        self.assertEqual((p.said, p.taps), ("", ["File", p.name]))

    def test_open_menu_chat_is_checked_again_after_push(self):
        """Пока файл копируется, владелец мог открыть другой чат: «Файл» в нём не нажимаем."""
        with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            p = FakeAttach(Path(f.name).name, menu=True)
            real = p.nodes
            def push(_):
                p.nodes = lambda: [replace(n, text="Другая") if n.text == ANNA else n for n in real()]
            p.push = push
            with self.assertRaises(ph.Refused):
                run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual(p.taps, [])

    def test_false_not_pressed_forgiven_only_with_picker(self):
        p = self.go(lies="File")
        self.assertEqual((p.said, p.taps[-1]), ("", p.name))
        p = self.go(lies="File", picker=False)
        self.assertIn("не нажал «File»", p.said)
        self.assertEqual(p.taps, ["options_menu_open_more", "File"])
        p = self.go(lies="options_menu_open_more")            # на другом нажатии не прощаем
        self.assertEqual(p.taps, ["options_menu_open_more"])
        self.assertIn("не нажал", p.said)

    def test_sending_tap_is_never_forgiven(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            name = Path(f.name).name
            p = FakeAttach(name, lies=name)
            with self.assertRaisesRegex(ph.Refused, "могло уйти.*Не повторять.*rodo phone read"):
                run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual((p.taps.count(name), p.backs), (1, 0))
        p = FakePhone(chat("viber"))
        p.click = unittest.mock.Mock(side_effect=ph.NotPressed("телефон не нажал"))
        with self.assertRaisesRegex(ph.Refused, "могло уйти.*Не повторять.*rodo phone read"):
            run(p, "send", "--to", ANNA, "--text", TEXT, "--yes-send")
        self.assertEqual(p.click.call_count, 1)

    def test_file_is_tapped_again_only_if_picker_stays(self):
        """23.12.2026: нажатие на второй файл пропало, окно выбора осталось поверх чата."""
        with unittest.mock.patch.object(ph, "PICK_SECONDS", 0.05):
            for deaf in (0, 1):
                p = self.go(deaf=deaf)
                self.assertEqual((p.said, p.taps.count(p.name), p.at, p.menu), ("", 1 + deaf, "chat", False))
            p = self.go(deaf=9)
        self.assertIn("файл не выбран, ничего не отправлено", p.said)
        self.assertEqual((p.taps.count(p.name), p.backs, p.at), (2, 1, "chat"))

    def test_picker_closing_late_is_not_tapped_again(self):
        """Окно закрылось между ожиданием и повтором: файл уже выбран, второе нажатие отправило бы его дважды."""
        with unittest.mock.patch.object(ph, "PICK_SECONDS", 0.05), tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            p = FakeAttach(Path(f.name).name, deaf=1)
            real = ph.guard_tap

            def guard(nodes, n, *rest):
                if n.text == p.name and p.name in p.taps:
                    p.at = "chat"
                    nodes = p.nodes()
                return real(nodes, n, *rest)
            with unittest.mock.patch.object(ph, "guard_tap", guard), \
                    self.assertRaisesRegex(ph.Refused, "мог уйти.*Не повторять"):
                run(p, "attach", f.name, "--to", ANNA, "--yes-send")
            self.assertEqual((p.taps.count(p.name), p.backs), (1, 0))

    def test_leftover_picker_is_closed_first(self):
        p = self.go(at="picker")
        self.assertEqual((p.said, p.taps.count(p.name)), ("", 1))
        p = FakeAttach("Фото-1.jpg", at="picker")
        ph.to_chat_list(p, ph.APPS["viber"])
        self.assertEqual((p.at, p.backs, p.taps), ("list", 2, []))        # окно выбора, потом чат

    def test_no_back_on_other_screens(self):
        p = FakeAttach("Фото-1.jpg", at="other")
        with unittest.mock.patch.object(ph, "wait_for", lambda phone, found, *_: found(phone.nodes()) or None), \
                self.assertRaises(ph.Refused):
            ph.to_chat_list(p, ph.APPS["viber"])
        for at in ("other", "chat", "list"):
            p.at = at
            self.assertEqual(ph.leave_picker(p), 0)
        self.assertEqual((p.backs, p.taps), (0, []))
        p = FakeAttach("Фото-1.jpg", at="picker")             # окно не закрывается — не больше четырёх раз
        p.back = unittest.mock.Mock()
        with unittest.mock.patch.object(ph, "wait_still"):
            ph.leave_picker(p)
        self.assertEqual(p.back.call_count, 4)

    def test_send_waits_for_field_to_settle(self):
        """Подсказка Viber сдвинула поле и кнопку сразу после первого чтения."""
        p = FakePhone(chat("viber"), chat("viber", typed="Сообщение"))
        moved, reads = ph.parse(chat("viber").replace("2120", "2090")), []
        real = p.nodes
        p.nodes = lambda: reads.append(1) or (moved if len(reads) == 1 else real())
        run(p, "send", "--to", ANNA, "--text", TEXT, "--yes-send")
        self.assertEqual(p.taps, ["btn_send"])


class ChatAndDraft(unittest.TestCase):
    setUp = staticmethod(forget)

    def test_empty_whatsapp_field(self):
        nodes, a = ph.parse(chat(typed="Сообщение")), ph.APPS["whatsapp"]
        self.assertEqual(ph.typed_text(nodes, a, ph.by_id(nodes, a, a.entry)[0]), "")

    def test_message_hits_in_search_are_not_chats(self):
        a = ph.APPS["whatsapp"]
        nodes = ph.parse(screen(el("whatsapp", a.row_name[0], ANNA, 300),
                                el("whatsapp", ph.MESSAGE_HITS[0], "", 500, bounds="[0,500][1000,800]"),
                                el("whatsapp", a.row_name[0], ANNA, 520)))
        self.assertEqual(ph.find_row(nodes, a, ANNA, found=True).box[1], 300)

    def test_only_our_server_is_killed(self):
        c = "app_process / com.github.uiautomator2.Console -p 9008"
        self.assertEqual(ph.server_pids(f"  PID ARGS\n 7343 timeout -s KILL 120 {c}\n 7344 {c}\n"
                                        f" 7345 sh -c trap '' HUP; {c}\n  900 app_process / org.example.Other\n"),
                         ["7343", "7344"])

    def test_server_does_not_outlive_unplugged_cable(self):
        class Dev:
            def shell(self, cmd, stream):
                self.cmd = cmd
                conn = unittest.mock.MagicMock()
                conn.conn.recv.return_value = b""
                return conn
        dev = Dev()
        ph.launch_server(dev, 9008)
        self.assertIn(f" timeout -s KILL {ph.SERVER_LIFE} app_process ", dev.cmd)
        self.assertTrue(dev.cmd.startswith("trap '' HUP; "))

    def test_opens_by_exact_name(self):
        p = FakePhone(chat_list("Анна", ANNA), chat())
        run(p, "chat", "whatsapp", ANNA)
        self.assertEqual(p.taps, ["conversations_row_contact_name"])

    def test_namesakes_refused(self):
        p = FakePhone(chat_list(ANNA, ANNA))
        with self.assertRaises(ph.Refused):
            run(p, "chat", "whatsapp", ANNA)
        self.assertEqual(p.taps, [])

    def test_moving_row_is_not_tapped(self):
        """Строка едет (анимация) — ждём, пока встанет: берём последнее место, а не первое."""
        p = FakePhone(chat_list("Другая", ANNA), chat_list(ANNA), chat_list(ANNA))
        reads = iter(p.screens)
        p.nodes = lambda: ph.parse(next(reads))
        self.assertEqual(ph.wait_still(p, lambda ns: ph.find_row(ns, ph.APPS["whatsapp"], ANNA)).box[1], 300)

    def test_draft_goes_to_field_and_is_not_sent(self):
        p = FakePhone(chat(typed="Сообщение"), chat())
        run(p, "draft", TEXT, "--to", ANNA)
        self.assertEqual((p.typed, p.taps), ([TEXT], []))

    def test_draft_refused_in_wrong_chat_or_over_other_draft(self):
        for xml in (chat(name="Другая", typed=""), chat(typed="чужой черновик")):
            p = FakePhone(xml)
            with self.assertRaises(ph.Refused):
                run(p, "draft", TEXT, "--to", ANNA)
            self.assertEqual(p.typed, [])

    def test_read_joins_screens(self):
        p = FakePhone(chat(lines=("в", "г")), chat(lines=("а", "б", "в")))
        self.assertEqual(run(p, "read", "1").split(), ["а", "б", "в", "г"])

    DAY1 = ("Как дела", "10:15")
    MIDDLE, DAY2 = ("Да", "11:00"), ("Приеду", "12:30")

    def test_read_stops_at_mark(self):
        run(FakePhone(chat(lines=self.DAY1)), "read")
        saved = ph.MARKS.read_text(encoding="utf-8")
        self.assertIn("10:15", saved)
        self.assertNotIn("Как дела", saved)                   # самой переписки в отметке нет
        screens = [chat(lines=x) for x in (self.DAY2, self.DAY1 + self.MIDDLE, ("старое", "09:00") + self.DAY1)]
        p = FakePhone(*screens)
        out = run(p, "read", "5")
        self.assertIn("прочитано до сообщения 10:15", out)
        self.assertIn("выше уже прочитано", out)
        self.assertNotIn("старое", out)
        self.assertEqual(len(p.screens), 2)                   # прокрутили один раз, а не пять
        out = run(FakePhone(*screens), "read", "2", "--all")
        self.assertIn("старое", out)
        self.assertNotIn("выше уже прочитано", out)

    def test_read_mark_waits_until_everything_between_is_read(self):
        """Прочли только низ, до отметки не дошли: отметка на месте, иначе середина потерялась бы молча."""
        run(FakePhone(chat(lines=self.DAY1)), "read")
        screens = [chat(lines=x) for x in (self.DAY2, self.MIDDLE, self.DAY1)]
        self.assertIn("не дошли", run(FakePhone(*screens), "read"))
        out = run(FakePhone(*screens), "read", "5")
        self.assertIn("Да", out)
        self.assertIn("выше уже прочитано", out)
        self.assertIn("прочитано до сообщения 12:30", run(FakePhone(*screens), "read"))

    def test_read_mark_needs_same_time_and_chat(self):
        run(FakePhone(chat(lines=("Да", "10:15"))), "read")
        self.assertIn("не дошли", run(FakePhone(chat(lines=("Да", "11:00"))), "read"))
        self.assertNotIn("прочитано до", run(FakePhone(chat(name="Пётр Дубняк", lines=("Да", "10:15"))), "read"))

    def test_broken_marks_file_is_no_marks(self):
        ph.MARKS.write_text("{", encoding="utf-8")
        self.assertNotIn("прочитано до", run(FakePhone(chat(lines=self.DAY1)), "read"))

    def test_plus_splits_commands(self):
        self.assertEqual(ph.split_commands(["open", "viber", "+", "screen"]), [["open", "viber"], ["screen"]])


class FakeViber(ph.Tapper):
    """Вымышленный чат Viber: длинная лента, которая прокручивается, просмотр снимка, меню и папка на телефоне.
    Лента — (вид, сторона, текст, время); вид photo / text / call."""
    serial, TOP, BOTTOM = "TEST", 200, 2000

    def __init__(self, feed, lazy=False, broken=(), stale=(), close_after=None, sideways=False,
                 menu_hides=True, counter=True, in_gallery=()):
        """lazy — снимок сохранится только после кнопки загрузки; sideways — телефон лежит боком; menu_hides — под
        открытым меню просмотра не видно."""
        self.sideways, self.menu_hides, self.counter, self.in_gallery = sideways, menu_hides, counter, in_gallery
        self.BOTTOM = 850 if sideways else 2000
        self.feed, self.lazy, self.broken, self.stale = feed, lazy, set(broken), set(stale)
        self.close_after, self.backs, self.opened = close_after, 0, []
        self.y, y = [], 0
        for kind, *_ in feed:
            self.y.append(y)
            y += 800 if kind == "photo" else 100
        self.bottom = max(0, y - (self.BOTTOM - self.TOP))
        self.at, self.open, self.menu, self.taps = self.bottom, None, False, []
        self.disk, self.born = {"IMG-old-V.jpg": b"old"}, {}
        self.photos = [i for i, x in enumerate(feed) if x[0] == "photo"]

    def bytes(self, i):
        b = io.BytesIO()
        ph_image.new("RGB", (30 + i, 20), (i, 0, 0)).save(b, "PNG")
        return b.getvalue()

    def nodes(self):
        root = el("viber", "", "", 0, "FrameLayout", bounds="[0,0][2300,1000]" if self.sideways else "[0,0][1000,2300]")
        if self.open is not None:
            if self.menu:
                return ph.parse(screen(root, *([] if self.menu_hides else [el("viber", "image", "", 900),
                                                                          el("viber", "menu_share", "", 150)]),
                                       el("viber", "title", "Delete", 300), el("viber", "title", "Show in chat", 200),
                                       *([] if self.open in self.in_gallery else
                                         [el("viber", "title", "Save to gallery", 100)])))
            return ph.parse(screen(root, el("viber", "image", "", 300), el("viber", "menu_share", "", 220),
                                   *([el("viber", "", f"{self.photos.index(self.open) + 1}/{len(self.photos)}", 100)]
                                     if self.counter else []),
                                   *([el("viber", "menu_save_to_gallery", "", 700)] if self.sideways else []),
                                   el("viber", "downloadButton", "", 900),       # есть и у загруженного снимка
                                   el("viber", "toolbar_overflow_button", "", 150)))
        out = [root, el("viber", "toolbar", "", 100, "ViewGroup", bounds="[0,100][1000,200]"),
               el("viber", "title", ANNA, 120, bounds="[0,120][500,170]"),
               el("viber", "menu_viber_call", "", bounds="[500,100][900,200]", content_desc="Free call"),
               el("viber", "send_text", "", self.BOTTOM, "EditText")]
        for (kind, side, text, when), y in zip(self.feed, self.y):
            a, b = y - self.at + self.TOP, y - self.at + self.TOP + (780 if kind == "photo" else 80)
            a, b = max(a, self.TOP), min(b, self.BOTTOM)
            if b <= a:
                continue
            x1, x2 = (30, 700) if side == "слева" else (1600, 2270) if self.sideways else (300, 970)
            out.append(el("viber", "balloonView", "", bounds=f"[{x1},{a}][{x2},{b}]"))
            if kind == "text":
                out.append(el("viber", "textMessageView", text, bounds=f"[{x1 + 9},{a}][{x2 - 9},{b}]"))
            if kind == "call":
                out.append(el("viber", "callText", text, bounds=f"[{x1 + 9},{a}][{x2 - 9},{b}]"))
            out.append(el("viber", "timestampView", when, bounds=f"[{x2 - 99},{max(a, b - 20)}][{x2 - 9},{b}]"))
        return ph.parse(screen(*out))

    def click(self, n, nth):
        self.taps.append(n.text or n.id)
        if self.close_after == self.taps[-1]:                 # просмотр неожиданно закрылся: на экране снова чат
            self.open, self.menu = None, False
            return
        if n.id == "toolbar_overflow_button":
            self.menu = True
        elif n.id == "downloadButton":
            self.lazy = False
        elif n.text == "Save to gallery" or n.id == "menu_save_to_gallery":
            self.menu = False
            if self.open not in self.stale and not self.lazy:
                name = f"IMG-{self.open}-V.jpg"
                self.disk[name], self.born[name] = self.bytes(self.open), len(self.disk)
        elif n.id == "balloonView":
            y = n.center[1] - self.TOP + self.at
            self.open = max(i for i, top in enumerate(self.y) if top <= y)
            self.opened.append(self.open)

    def back(self):
        self.backs += 1
        if self.menu:
            self.menu = False
        else:
            self.open = None

    def scroll_body(self, top, bottom):
        self.at = max(0, self.at - int((bottom - top) * ph.SCROLL_PART))

    def scroll_down(self):
        self.at = min(self.bottom, self.at + 1400)

    def refresh(self):
        pass

    def files(self, folder):
        return {n: (len(b), self.born.get(n, 0)) for n, b in self.disk.items()}

    def sha(self, path):
        return hashlib.sha256(self.disk[Path(path).name]).hexdigest()

    def pull(self, path, to):
        i = Path(path).name
        to.write_bytes(self.disk[i][:-1] if i in self.broken else self.disk[i])


class Guard(unittest.TestCase):
    """Общая защита касаний: ни звонка, ни удаления, ни отправки, ни касания не в том окне."""

    def refused(self, nodes, n, *a, **k):
        with self.assertRaises(ph.WrongScreen):
            ph.guard_tap(nodes, n, *a, **k)

    def test_never_calls_or_deletes(self):
        for app, id_, words in (("viber", "menu_viber_call", {}), ("viber", "menu_video_call", {}),
                                ("viber", "recent_searches_calls_icon", {}), ("whatsapp", "voip_button", {}),
                                ("viber", "x", {"content_desc": "Free call"}), ("whatsapp", "x", {"content_desc": "Video call"}),
                                ("whatsapp", "x", {"content_desc": "Voice call"}), ("viber", "x", {"text": "Delete"}),
                                ("viber", "x", {"text": "Delete for everyone"}), ("viber", "x", {"text": "Удалить"}),
                                ("viber", "x", {"text": "Позвонить"})):
            with self.subTest(id=id_, words=words):
                n = ph.parse(screen(el(app, id_, y=100, **words)))[0]
                self.refused([n], n)
                self.refused([n], n, sending=True)            # и из send / attach — тоже

    def test_send_only_when_sending(self):
        for app, id_ in (("viber", "btn_send"), ("whatsapp", "send")):
            n = ph.parse(screen(el(app, id_, y=100)))[0]
            self.refused([n], n)
            self.assertEqual(ph.guard_tap([n], n, sending=True), 0)
        n = ph.parse(screen(el("viber", "title", "a.pdf", 100).replace("com.viber.voip", ph.FILE_PICKERS[0])))[0]
        self.refused([n], n)

    def test_point_over_call_button(self):
        nodes = ph.parse(screen(el("viber", "title", "Save to gallery", bounds="[600,150][990,210]"),
                                el("viber", "menu_viber_call", bounds="[700,110][830,250]")))
        self.refused(nodes, nodes[0])

    def test_gone_moved_or_wrong_window(self):
        a, b = ph.parse(screen(el("viber", "x", "Файл", 100), el("viber", "x", "Файл", 200)))
        self.assertEqual((ph.guard_tap([a, b], a), ph.guard_tap([a, b], b)), (0, 1))
        self.refused([b], a)
        self.refused([a, b], a, where=lambda ns: False)

    def test_viewer_is_known_by_all_signs(self):
        app = ph.APPS["viber"]
        image, share = el("viber", "image", y=300), el("viber", "menu_share", y=100)
        call, entry = el("viber", "menu_viber_call", y=100), el("viber", "send_text", y=900)
        self.assertTrue(ph.is_viewer(ph.parse(screen(image, share)), app))
        for nodes in ((image,), (share,), (image, share, call), (image, share, entry)):
            self.assertFalse(ph.is_viewer(ph.parse(screen(*nodes)), app))

    def test_phone_clicks_only_what_stands_in_place(self):
        """Последний шаг, уже на телефоне: рамка без текста на другом месте — чужая (например, строка звонка)."""
        here, there = ph.parse(screen(el("viber", "balloonView", y=100), el("viber", "balloonView", y=500)))
        for on_phone, clicked in (([here], [0]), ([there, here], [1]), ([there], []), ([], [])):
            clicks = []

            class U2:
                jsonrpc = type("R", (), {"click": staticmethod(lambda k: clicks.append(k) or True)})

                def __call__(self, instance=None, **_):
                    b = on_phone[instance].box if instance is not None else (0, 0, 0, 0)
                    return type("O", (), {"count": len(on_phone), "selector": instance,
                                          "info": {"bounds": dict(zip(("left", "top", "right", "bottom"), b))}})
            p = ph.Phone.__new__(ph.Phone)
            p._u2 = U2()
            with self.subTest(on_phone=on_phone), contextlib.suppress(ph.WrongScreen):
                p.click(here, 0)
            self.assertEqual(clicks, clicked)

    def test_phone_searches_by_real_id(self):
        """Окно выбора файла: пакет documentsui, а номер строки — «android:id/title»."""
        asked = []

        class U2:
            jsonrpc = type("R", (), {"click": staticmethod(lambda k: True)})

            def __call__(self, **want):
                asked.append(want["resourceId"])
                return unittest.mock.Mock(count=int(want["resourceId"] == "android:id/title"))
        p = ph.Phone.__new__(ph.Phone)
        p._u2 = U2()
        n = ph.parse(screen(el("viber", "", "Фото-1.jpg", 100, resource_id="android:id/title")
                            .replace("com.viber.voip", ph.FILE_PICKERS[0])))[0]
        self.assertEqual(n.id, "title")
        p.click(n, 0)
        p.set_text(n, "")
        self.assertEqual(set(asked), {"android:id/title"})

    def test_phone_says_not_pressed(self):
        p = ph.Phone.__new__(ph.Phone)
        p._u2 = unittest.mock.MagicMock()
        p._u2.return_value.count = 1
        p._u2.jsonrpc.click.return_value = False
        with self.assertRaises(ph.NotPressed):
            p.click(ph.parse(screen(el("viber", "", "File", 100)))[0], 0)

    def test_ordinary_words_are_not_calls(self):
        for words in ("Callum", "Call me tomorrow", "Анна Ясенева"):
            n = ph.parse(screen(el("viber", "from", words, 100)))[0]
            self.assertEqual(ph.guard_tap([n], n), 0)


class Photos(unittest.TestCase):
    FEED = [("text", "слева", "самая ранняя", "09:00"), ("photo", "слева", "", "10:00"),
            ("text", "слева", "это 1950 год", "10:01"), ("photo", "слева", "", "10:02"), ("photo", "справа", "", "10:03"),
            ("call", "слева", "Missed call", "10:04"), ("text", "слева", "дом у реки", "10:05"),
            ("photo", "слева", "", "10:06"), ("text", "справа", "спасибо", "10:07")]

    def setUp(self):
        forget()
        self.out = Path(tempfile.mkdtemp(prefix="phone-photos-"))
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)

    def go(self, p, last=None, ok=True, more=()):
        text = io.StringIO()
        a = ph.parser().parse_args(["photos", "viber", ANNA, *(["--last", str(last)] if last else []),
                                    "--out", str(self.out), *more])
        with contextlib.redirect_stdout(text), unittest.mock.patch.object(ph.time, "sleep"):
            if ok:
                a.run(p, a)
            else:
                with self.assertRaises(ph.Refused):
                    a.run(p, a)
        self.assertNotIn("Delete", p.taps)
        return text.getvalue()

    def test_takes_all_photos_once_with_neighbours(self):
        p = FakeViber(self.FEED)
        text = self.go(p, 3)
        self.assertNotIn(4, p.opened)                         # свой, отправленный снимок даже не открываем
        self.assertEqual(sorted(x.name for x in self.out.iterdir()), [f"IMG-{i}-V.jpg" for i in (1, 3, 7)])
        parts = text.split("\n[")[1:]
        self.assertEqual([x[:3] for x in parts], ["4/4", "2/4", "1/4"])
        for want in ("37×20", "совпал с телефоном; новый", "прислал: «Анна Ясенева» (слева), 10:06",
                     "выше: (слева, 10:05) дом у реки", "ниже: (справа, 10:07) спасибо"):
            self.assertIn(want, parts[0])
        self.assertIn("выше: (слева, 10:01) это 1950 год", parts[1])
        self.assertIn("ниже: (слева, 10:01) это 1950 год", parts[2])
        self.assertIn("выше: (слева, 09:00) самая ранняя", parts[2])

    def test_only_last(self):
        p = FakeViber(self.FEED)
        self.go(p, 1)
        self.assertEqual([x.name for x in self.out.iterdir()], ["IMG-7-V.jpg"])

    def test_call_is_never_tapped(self):
        p = FakeViber(self.FEED)
        boxes = [x.time for x in ph.chat_items(p.nodes(), ph.APPS["viber"]) if x.kind == "photo"]
        self.assertNotIn("10:04", boxes)
        p = FakeViber([("call", "слева", "Missed call", "10:04")])
        self.go(p, 1, ok=False)
        self.assertEqual(p.taps, [])

    def test_sideways_and_hidden_viewer(self):
        """Боком — прямая кнопка и мало места; вертикально просмотр под меню может быть не виден."""
        for p in (FakeViber(self.FEED, sideways=True), FakeViber(self.FEED, menu_hides=False)):
            shutil.rmtree(self.out)
            forget()
            text = self.go(p, 3)
            self.assertEqual(sorted(x.name for x in self.out.iterdir()), [f"IMG-{i}-V.jpg" for i in (1, 3, 7)])
            self.assertEqual("toolbar_overflow_button" in p.taps, not p.sideways)
            self.assertEqual("лежит боком" in text, p.sideways)
            self.assertNotIn("downloadButton", p.taps)        # кнопка видна всегда, но без нужды не нажимаем

    def test_download_only_when_no_file(self):
        with unittest.mock.patch.object(ph, "SAVE_SECONDS", 0):
            p = FakeViber(self.FEED, lazy=True)
            self.go(p, 1)
        self.assertEqual((p.taps.count("downloadButton"), len(list(self.out.iterdir()))), (1, 1))

    def test_stops_at_first_photo(self):
        """Счётчик «1/…» — старше снимков нет: длинную переписку выше не листаем."""
        feed = [("text", "слева", f"строка {i}", "08:00") for i in range(200)] + self.FEED
        p = FakeViber(feed)
        self.assertIn("нашлось", self.go_text(p, 9))
        self.assertGreater(p.at, 10_000)
        p = FakeViber([("photo", "слева", "", "10:00")], counter=False)
        self.assertIn("[1/1]", self.go(p, 1))

    def go_text(self, p, last):
        a = ph.parser().parse_args(["photos", "viber", ANNA, "--last", str(last), "--out", str(self.out)])
        with contextlib.redirect_stdout(io.StringIO()), unittest.mock.patch.object(ph.time, "sleep"), \
                self.assertRaises(ph.Refused) as e:
            a.run(p, a)
        return str(e.exception)

    def test_already_saved_photo_is_named(self):
        """Viber убирает «Save to gallery» у снимка из галереи: сказать это, показать последние файлы и с --all идти дальше."""
        p = FakeViber(self.FEED, in_gallery=[7])
        text = self.go(p, 2, ok=False, more=["--all"])
        self.assertIn("уже сохраняли", text)
        self.assertIn("IMG-old-V.jpg", text)
        self.assertEqual([x.name for x in self.out.iterdir()], ["IMG-3-V.jpg"])

    LONG = [("photo", "слева", "", f"10:{i:02}") for i in range(10)]

    def names(self):
        return sorted(int(x.name.split("-")[1]) for x in self.out.iterdir())

    @staticmethod
    def seen(p):
        """Какие снимки открывали, по порядку; снимок, оставшийся на экране после прокрутки, открывается ещё раз."""
        return list(dict.fromkeys(p.opened))

    def again(self, p, new=0):
        """Следующий запуск: забранное раньше уже в галерее, пришло new новых снимков."""
        return FakeViber(p.feed + [("photo", "слева", "", f"11:{i:02}") for i in range(new)],
                         in_gallery=[*p.in_gallery, *self.names()])

    def test_stops_at_border(self):
        """Дошли до уже сохранённого — конец: старше не открываем, и это не ошибка, сколько бы ни просили."""
        for last in (None, 30):
            forget()
            p = FakeViber(self.LONG, in_gallery=range(7))
            text = self.go(p, last)
            self.assertEqual((self.seen(p), self.names()), ([9, 8, 7, 6], [7, 8, 9]))
            self.assertIn("дальше уже забрано раньше — остановились", text)
        p = self.again(p, new=2)
        self.assertIn("прочитано до снимка №10, 10:09", self.go(p))
        self.assertEqual(self.seen(p), [11, 10, 9])
        p = self.again(p)
        self.assertIn("сохранено 0", self.go(p))              # нового нет — один снимок открыли и ушли
        self.assertEqual(self.seen(p), [11])

    def test_all_goes_past_border(self):
        p = FakeViber(self.LONG, in_gallery=[8])
        self.go(p, more=["--all"])
        self.assertEqual(self.names(), [0, 1, 2, 3, 4, 5, 6, 7, 9])

    def test_unfinished_run_is_no_border(self):
        """Прошлый раз забрали не всё новое (--last, сбой снимка, обрыв) — пропущенное добирается, старое не трогаем."""
        def cable(p):
            def pull(path, to, real=p.pull):
                if "IMG-7" in path:
                    raise OSError("кабель")
                real(path, to)
            p.pull = pull
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(OSError):
                run(p, "photos", "viber", ANNA, "--out", str(self.out))
        for name, first in (("last", lambda p: self.go(p, 2)), ("обрыв", cable)):
            with self.subTest(name):
                shutil.rmtree(self.out)
                forget()
                self.go(FakeViber(self.LONG[:5], in_gallery=range(4)))       # была отметка: №5
                p = FakeViber(self.LONG, in_gallery=range(5))
                first(p)
                p = FakeViber(self.LONG, in_gallery=[*range(5), 9, 8])
                self.assertIn("забрали не всё", self.go(p))
                self.assertEqual(self.seen(p), [9, 8, 7, 6, 5, 4])
                p = FakeViber(self.LONG, in_gallery=range(10))
                self.go(p)
                self.assertEqual(self.seen(p), [9])

    def test_failed_photo_is_tried_again(self):
        with unittest.mock.patch.multiple(ph, SAVE_SECONDS=0, LOAD_SECONDS=0):
            self.go(FakeViber(self.LONG, in_gallery=range(7), stale=[8]), ok=False)
        p = FakeViber(self.LONG, in_gallery=[*range(7), 7, 9])
        self.go(p)
        self.assertEqual((self.seen(p), 8 in self.names()), ([9, 8, 7], True))

    def test_default_limit(self):
        with unittest.mock.patch.object(ph, "PHOTOS_AT_ONCE", 4):
            self.assertIn("старше не смотрели", self.go(FakeViber(self.LONG)))
            p = FakeViber(self.LONG, in_gallery=range(6, 10))
            self.go(p)
        self.assertEqual(self.names(), list(range(2, 10)))    # второй запуск взял следующие четыре, а не те же

    def test_gaps(self):
        self.assertEqual((ph.gaps([7, 5, 4]), ph.gaps([3, 2]), ph.gaps([])), ([6], [], []))

    def test_save_menu_never_over_chat(self):
        app, item = ph.APPS["viber"], el("viber", "title", "Save to gallery", 100)
        self.assertTrue(ph.save_menu(ph.parse(screen(item)), app))
        for other in (el("viber", "menu_viber_call", y=300), el("viber", "send_text", y=900)):
            self.assertFalse(ph.save_menu(ph.parse(screen(item, other)), app))

    def test_no_new_file_is_said(self):
        with unittest.mock.patch.multiple(ph, SAVE_SECONDS=0, LOAD_SECONDS=0):
            self.assertIn("новый файл не появился", self.go(FakeViber(self.FEED, stale=[7]), 1, ok=False))

    def test_repeat_and_damaged(self):
        p = FakeViber(self.FEED)
        p.disk["IMG-copy-V.jpg"] = p.bytes(7)
        self.assertIn("повтор: такой же файл уже был — IMG-copy-V.jpg", self.go(p, 1))
        p = FakeViber(self.FEED, broken=["IMG-3-V.jpg"])
        self.assertIn("не тот же файл", self.go(p, 2, ok=False))

    def test_viewer_closed_in_the_middle_stops_everything(self):
        """Просмотр закрылся сам — ни одного касания и ни одного «назад» после этого: под пальцем уже кнопка звонка."""
        for last_tap in ("toolbar_overflow_button", "balloonView", "downloadButton", "Save to gallery"):
            with self.subTest(closed_after=last_tap):
                p = FakeViber(self.FEED, lazy=last_tap == "downloadButton", close_after=last_tap)
                with contextlib.redirect_stdout(io.StringIO()), unittest.mock.patch.object(ph.time, "sleep"), \
                        unittest.mock.patch.object(ph, "wait_for", self.quick), \
                        unittest.mock.patch.object(ph, "SAVE_SECONDS", 0):
                    a = ph.parser().parse_args(["photos", "viber", ANNA, "--last", "3", "--out", str(self.out)])
                    with self.assertRaises(ph.Refused):
                        a.run(p, a)
                self.assertEqual(p.taps.count("Save to gallery"), int(last_tap in ("downloadButton", "Save to gallery")))
                self.assertNotIn("menu_viber_call", p.taps)
                if last_tap != "balloonView":                 # снимок не открылся — мы и так в чате, можно следующий
                    self.assertEqual((p.taps[-1], p.taps.count(last_tap), p.backs), (last_tap, 1, 0))

    @staticmethod
    def quick(phone, found, seconds=6):
        for _ in range(4):
            got = found(phone.nodes())
            if got:
                return got
        return None

    def test_screen_changes_between_reading_and_tapping(self):
        """Между чтением меню и касанием просмотр закрылся: касание отменяется последней проверкой."""
        p = FakeViber(self.FEED)
        p.open, p.menu = 7, True
        item = next(n for n in p.nodes() if n.text == "Save to gallery")
        p.open, p.menu = None, False
        with self.assertRaises(ph.WrongScreen):
            p.tap(item, lambda ns: ph.is_viewer(ns, ph.APPS["viber"]))
        self.assertEqual(p.taps, [])

    def test_broken_off_still_reports_saved(self):
        p = FakeViber(self.FEED)
        def pull(path, to, real=p.pull):
            if "IMG-3" in path:
                raise OSError("кабель")
            real(path, to)
        p.pull = pull
        text = io.StringIO()
        with contextlib.redirect_stdout(text), self.assertRaises(OSError):
            a = ph.parser().parse_args(["photos", "viber", ANNA, "--last", "3", "--out", str(self.out)])
            a.run(p, a)
        self.assertIn("IMG-7-V.jpg", text.getvalue())

    def test_whatsapp_refused(self):
        with self.assertRaises(ph.Refused):
            run(FakePhone(chat()), "photos", "whatsapp", ANNA, "--out", str(self.out))


if __name__ == "__main__":
    unittest.main()
