"""Телефон (phone.py): разбор экрана и отказы отправки. Телефон не нужен: экраны и имена вымышлены."""
import contextlib
import io
import sys
import tempfile
import unittest
import unittest.mock
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import phone as ph  # noqa: E402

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
    return screen(el(app, a.chat_title[0], name, 100),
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


class FakePhone:
    """Экраны по очереди: каждое нажатие, «назад» или прокрутка переключает на следующий."""
    serial = "TEST"

    def __init__(self, *screens):
        self.screens, self.taps, self.typed, self.pushed = list(screens), [], [], []

    def nodes(self):
        return ph.parse(self.screens[0])

    def next(self):
        if len(self.screens) > 1:
            self.screens.pop(0)

    def tap(self, n):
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


class ChatAndDraft(unittest.TestCase):
    def test_empty_whatsapp_field(self):
        nodes, a = ph.parse(chat(typed="Сообщение")), ph.APPS["whatsapp"]
        self.assertEqual(ph.typed_text(nodes, a, ph.by_id(nodes, a, a.entry)[0]), "")

    def test_message_hits_in_search_are_not_chats(self):
        a = ph.APPS["whatsapp"]
        nodes = ph.parse(screen(el("whatsapp", a.row_name[0], ANNA, 300),
                                el("whatsapp", ph.MESSAGE_HITS[0], "", 500, bounds="[0,500][1000,800]"),
                                el("whatsapp", a.row_name[0], ANNA, 520)))
        self.assertEqual(ph.find_row(nodes, a, ANNA, found=True).box[1], 300)

    def test_server_does_not_outlive_unplugged_cable(self):
        class Dev:
            def shell(self, cmd, stream):
                self.cmd = cmd
                conn = unittest.mock.MagicMock()
                conn.conn.recv.return_value = b""
                return conn
        dev = Dev()
        ph.launch_server(dev, 9008)
        self.assertIn(f" timeout {ph.SERVER_LIFE} app_process ", dev.cmd)

    def test_opens_by_exact_name(self):
        p = FakePhone(chat_list("Анна", ANNA), chat())
        run(p, "chat", "whatsapp", ANNA)
        self.assertEqual(p.taps, ["conversations_row_contact_name"])

    def test_namesakes_refused(self):
        p = FakePhone(chat_list(ANNA, ANNA))
        with self.assertRaises(ph.Refused):
            run(p, "chat", "whatsapp", ANNA)
        self.assertEqual(p.taps, [])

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

    def test_plus_splits_commands(self):
        self.assertEqual(ph.split_commands(["open", "viber", "+", "screen"]), [["open", "viber"], ["screen"]])


if __name__ == "__main__":
    unittest.main()
