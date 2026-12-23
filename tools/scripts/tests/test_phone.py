"""Телефон (phone.py): разбор экрана и отказы отправки. Телефон не нужен: экраны и имена вымышлены."""
import contextlib
import hashlib
import io
import shutil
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
from PIL import Image as ph_image  # noqa: E402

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
        self.out = Path(tempfile.mkdtemp(prefix="phone-photos-"))
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)

    def go(self, p, last, ok=True):
        text = io.StringIO()
        a = ph.parser().parse_args(["photos", "viber", ANNA, "--last", str(last), "--out", str(self.out)])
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
        """Viber убирает «Save to gallery» у снимка из галереи: сказать это, показать последние файлы и идти дальше."""
        p = FakeViber(self.FEED, in_gallery=[7])
        text = self.go(p, 2, ok=False)
        self.assertIn("уже сохраняли", text)
        self.assertIn("IMG-old-V.jpg", text)
        self.assertEqual([x.name for x in self.out.iterdir()], ["IMG-3-V.jpg"])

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
