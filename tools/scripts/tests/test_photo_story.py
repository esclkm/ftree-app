"""Рассказ о фото, забранный с телефона (photo_story.py): фразы раскладываются по снимкам, сомнительное помечено, один звук
распознаётся один раз, до проверки на личное ничего не видно ни описи, ни git.

Всё вымышлено. Звук — кадры ADTS без содержания (длина верная, слушать нечего); «распознавание» подменено: слова и время
задаёт тест. Настоящие модели проверяются руками — навык photo-story.
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import asr_pipeline  # noqa: E402
import audio_watch  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402
import photo_story  # noqa: E402

FRAME = 1024 / 44100
REVIEW = paths.AUDIO_REVIEW


def sound(seconds, fill=0):
    """Кадры ADTS (44100, моно) на столько секунд; fill — чтобы байты разных записей отличались."""
    size = 20
    head = bytes([0xFF, 0xF1, 1 << 6 | 4 << 2, 1 << 6 | size >> 11, size >> 3 & 255, (size & 7) << 5 | 0x1F, 0xFC])
    return (head + bytes([fill]) * (size - 7)) * round(seconds / FRAME)


def phrase(start, end, text):
    words = text.split()
    step = (end - start) / len(words)
    return {"start": start, "end": end, "text": text, "words": [
        {"word": " " + w, "start": start + i * step, "end": start + (i + 1) * step} for i, w in enumerate(words)]}


def mark(at, *photos, cause="show", checked=False):
    return {"id": f"m{at}", "time_ms": int(at * 1000), "cause": cause, "checked": checked, "photos": list(photos)}


class Story(unittest.TestCase):
    def setUp(self):
        self.archive = Path(tempfile.mkdtemp(prefix="photo_story_test_"))
        self.speech, self.heard, self.broken = [], [], False
        for patch in (mock.patch.object(audio_watch, "notify", lambda text: None),
                      mock.patch.object(audio_watch, "recognise", self.recognise),
                      mock.patch.object(photo_story, "to_review", self.to_review)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.clean)

    def clean(self):
        for p in (self.archive, paths.AUDIO, paths.TRANSCRIPTS_AUDIO):
            shutil.rmtree(p, ignore_errors=True)
        for p in (audio_watch.WATCH.state, audio_watch.LOG, photo_story.STATE):
            p.unlink(missing_ok=True)

    def to_review(self, data, title):
        """Как настоящая, но без ffmpeg: кадры здесь пустые, перекладывать нечего."""
        p = self.archive / f"{title}.m4a"
        p.write_bytes(data)
        return audio_watch.take(p, audio_watch.load_state())

    def recognise(self, name, slug, lang):
        self.heard.append(name)
        self.assertEqual(lang, "ru")
        if self.broken:
            audio_watch.mark(name, status="failed")
            return
        (paths.audio_draft(slug) / "whisper.json").write_text(json.dumps({"segments": self.speech}), encoding="utf-8")
        audio_watch.mark(name, status="check")

    def phone(self, seconds, marks, recordings=None, data=None, photos=("p1", "p2", "p3")):
        """Папка, как её складывает программа связи."""
        (self.archive / "рассказы").mkdir(exist_ok=True)
        (self.archive / "рассказы" / "talk.aac").write_bytes(sound(seconds) if data is None else data)
        (self.archive / "рассказы" / "talk.json").write_text(json.dumps({
            "version": 1, "marks": marks,
            "recordings": recordings or [{"start": 0, "date": "2020-01-01T10:00:00.000Z", "mode": "story"}]}))
        pages = []
        for p in photos:
            (self.archive / f"{p}.jpg").write_bytes(b"jpg")
            pages.append({"id": p, "title": f"Название {p}", "year": "1930", "note": "от руки", "rotation": 0,
                          "image": {"id": f"image:{p}", "path": f"{p}.jpg"}})
        (self.archive / "catalog.json").write_text(json.dumps({
            "folders": [{"id": "7", "name": "Старый альбом"}],
            "documents": [{"id": "b", "name": "Пачка", "folders": ["7"], "pages": pages}],
            "stories": [{"id": n, "folder": "7", "name": n, "path": f"рассказы/{n}"} for n in ("talk.aac", "talk.json")]}))

    def run_it(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            code = photo_story.main([str(self.archive), *args])
        return code, out.getvalue()

    def result(self, n=-1):
        files = sorted(REVIEW.glob(f"_raw_*/{photo_story.OUT}"))
        data = json.loads(files[n].read_text(encoding="utf-8"))
        return data, {p["photo"]: p["story"] for p in data["photos"]}

    def said(self, story):
        return [(q["text"], bool(q.get("doubt"))) for q in story]

    # --- по отметкам

    def test_clean_marks_split_without_doubt_and_keep_what_the_person_wrote(self):
        self.speech = [phrase(1, 4, "Это старый дом."), phrase(6, 9, "Это школьный класс.")]
        self.phone(12, [mark(0.2, "p1"), mark(5, "p2")])
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        data, story = self.result()
        self.assertEqual(self.said(story["p1"]), [("Это старый дом.", False)])
        self.assertEqual(self.said(story["p2"]), [("Это школьный класс.", False)])
        self.assertEqual(story["p2"][0]["time"], "00:06-00:09")
        self.assertEqual(story["p3"], [], "о снимке не говорили — он в списке, но пустой")
        one = data["photos"][0]
        self.assertEqual((one["title"], one["year"], one["note"]), ("Название p1", "1930", "от руки"))
        self.assertTrue(Path(one["path"]).is_file())

    def test_late_mark_is_doubtful_for_both_photos(self):
        self.speech = [phrase(1, 4, "Это старый дом."), phrase(6, 8, "А это класс."), phrase(8.1, 11, "Анна стоит слева.")]
        self.phone(13, [mark(0.2, "p1"), mark(8.05, "p2")])   # о классе заговорили на 2 с раньше отметки
        self.run_it()
        story = self.result()[1]
        self.assertEqual(self.said(story["p1"]), [("Это старый дом.", False), ("А это класс.", True), ("Анна стоит слева.", True)])
        self.assertEqual(self.said(story["p2"]), [("А это класс.", True), ("Анна стоит слева.", True)])

    def test_phrase_across_the_mark_goes_to_both(self):
        self.speech = [phrase(1, 6, "Дом построил сам дед Прокоп."), phrase(8, 10, "Это класс.")]
        self.phone(12, [mark(0.2, "p1"), mark(5, "p2")])
        self.run_it()
        story = self.result()[1]
        self.assertEqual(self.said(story["p1"]), [("Дом построил сам дед Прокоп.", True)])
        self.assertEqual(self.said(story["p2"]), [("Дом построил сам дед Прокоп.", True), ("Это класс.", False)])

    def test_mark_checked_by_a_person_leaves_no_doubt(self):
        self.speech = [phrase(1, 6, "Дом построил сам дед Прокоп."), phrase(6.1, 10, "Это школьный класс.")]
        self.phone(12, [mark(0.2, "p1"), mark(5.8, "p2", checked=True)])
        self.run_it()
        story = self.result()[1]
        self.assertEqual(self.said(story["p1"]), [("Дом построил сам дед Прокоп.", False)])
        self.assertEqual(self.said(story["p2"]), [("Это школьный класс.", False)])

    def test_return_to_a_photo_gives_it_both_pieces(self):
        self.speech = [phrase(1, 3, "Это дом."), phrase(6, 8, "Это класс."), phrase(11, 13, "У дома стоит брат.")]
        self.phone(15, [mark(0.2, "p1"), mark(5, "p2"), mark(10, "p1")])
        self.run_it()
        story = self.result()[1]
        self.assertEqual([q["time"] for q in story["p1"]], ["00:01-00:03", "00:11-00:13"])
        self.assertEqual(self.said(story["p2"]), [("Это класс.", False)])

    def test_talk_before_the_first_photo_is_kept_apart(self):
        self.speech = [phrase(1, 4, "Альбом лежал в шкафу."), phrase(8, 10, "Это дом.")]
        self.phone(12, [mark(6, "p1")])
        self.run_it()
        data, story = self.result()
        self.assertEqual(self.said(data["without_photo"]), [("Альбом лежал в шкафу.", False)])
        self.assertEqual(self.said(story["p1"]), [("Это дом.", False)])

    def test_talk_without_any_marks(self):
        self.speech = [phrase(1, 4, "Альбом лежал в шкафу.")]
        self.phone(6, [])
        self.run_it()
        data, story = self.result()
        self.assertEqual(self.said(data["without_photo"]), [("Альбом лежал в шкафу.", False)])
        self.assertEqual(set(map(len, story.values())), {0})

    def test_words_right_before_a_shot_may_be_about_it(self):
        self.speech = [phrase(1, 3, "Это дом."), phrase(6, 8, "Вот тут класс."), phrase(11, 13, "Анна слева.")]
        self.phone(15, [mark(0.2, "p1", cause="shot"), mark(9, "p2", cause="shot")])
        self.run_it()
        story = self.result()[1]
        self.assertEqual(self.said(story["p1"]), [("Это дом.", False), ("Вот тут класс.", True)])
        self.assertEqual(self.said(story["p2"]), [("Вот тут класс.", True), ("Анна слева.", False)])

    def test_shots_of_one_album_page_share_the_talk(self):
        self.speech = [phrase(5, 8, "Это всё одна свадьба.")]
        self.phone(10, [mark(1, "p1", cause="shot"), mark(3, "p2", cause="shot")])
        self.run_it()
        story = self.result()[1]
        self.assertEqual(story["p1"][0]["together_with"], ["p2"])
        self.assertEqual(self.said(story["p1"]), self.said(story["p2"]))

    def test_photo_not_in_the_catalog_and_path_leading_outside(self):
        self.speech = [phrase(1, 3, "Это дом."), phrase(6, 8, "Это класс.")]
        self.phone(10, [mark(0.2, "p1"), mark(5, "gone")])
        secret = self.archive.with_name(self.archive.name + "_чужое.jpg")
        secret.write_bytes(b"jpg")
        self.addCleanup(secret.unlink)
        catalog = json.loads((self.archive / "catalog.json").read_text())
        catalog["documents"][0]["pages"][0]["image"]["path"] = f"../{secret.name}"
        (self.archive / "catalog.json").write_text(json.dumps(catalog))
        self.run_it()
        photos = {p["photo"]: p for p in self.result()[0]["photos"]}
        self.assertIn("missing", photos["gone"])
        self.assertEqual(self.said(photos["gone"]["story"]), [("Это класс.", False)])
        self.assertIsNone(photos["p1"]["path"])

    # --- один звук — один раз

    def test_second_run_does_not_recognise_again_but_takes_corrected_marks(self):
        self.speech = [phrase(1, 3, "Это дом."), phrase(6, 8, "Это класс.")]
        self.phone(10, [mark(0.2, "p1"), mark(5, "p2")])
        self.run_it()
        self.phone(10, [mark(0.2, "p1"), mark(5, "p3")])   # на телефоне поправили снимок
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(len(self.heard), 1)
        story = self.result()[1]
        self.assertEqual((story["p2"], self.said(story["p3"])), ([], [("Это класс.", False)]))

    def test_continued_talk_recognises_only_the_new_end(self):
        self.speech = [phrase(1, 3, "Это дом.")]
        first = sound(10)
        self.phone(0, [mark(0.2, "p1")], data=first)
        self.run_it()
        self.speech = [phrase(2, 4, "Это свадьба.")]
        self.phone(0, [mark(0.2, "p1"), mark(10.5, "p2")], data=first + sound(6, fill=1),
                   recordings=[{"start": 0, "mode": "story"}, {"start": 10000, "mode": "story"}])
        self.run_it()
        self.assertEqual(len(self.heard), 2)
        self.assertEqual((REVIEW / self.heard[1]).stat().st_size, len(sound(6)))
        self.assertEqual(self.said(self.result(0)[1]["p1"]), [("Это дом.", False)])
        story = self.result(1)[1]
        self.assertEqual((story["p1"], story["p2"][0]["time"]), ([], "00:12-00:14"), "время — сквозное, как на телефоне")

    def test_talk_moved_to_another_folder_is_known_by_its_sound(self):
        self.speech = [phrase(1, 3, "Это дом.")]
        self.phone(10, [mark(0.2, "p1")])
        self.run_it()
        text = (self.archive / "catalog.json").read_text().replace('"7"', '"8"')
        (self.archive / "catalog.json").write_text(text)
        self.run_it()
        self.assertEqual(len(self.heard), 1)
        self.assertEqual(self.result()[0]["folder_id"], "8")

    def test_failed_recognition_is_said_and_tried_again_on_the_same_recording(self):
        self.speech, self.broken = [phrase(1, 3, "Это дом.")], True
        self.phone(10, [mark(0.2, "p1")])
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("не распозналось", out)
        self.broken = False
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(len(set(self.heard)), 1)
        self.assertEqual(self.said(self.result()[1]["p1"]), [("Это дом.", False)])

    def test_reviewed_recording_is_not_opened_again(self):
        self.speech = [phrase(1, 3, "Это дом.")]
        self.phone(10, [mark(0.2, "p1")])
        self.run_it()
        audio_watch.mark(self.heard[0], status="ready")   # audio_cut.py вырезал личное и убрал папку проверки
        shutil.rmtree(REVIEW)
        code, out = self.run_it()
        self.assertEqual((code, len(self.heard), REVIEW.exists()), (0, 1, False))
        self.assertIn("уже прошла проверку на личное", out)

    def test_other_recognition_going_on_is_not_disturbed(self):
        self.phone(10, [])
        with audio_watch.WATCH.alone():
            code, out = self.run_it()
        self.assertEqual((code, self.heard), (1, []))
        self.assertIn("распознаётся другая запись", out)

    # --- пусто

    def test_empty_story(self):
        self.phone(0, [], data=b"")
        code, out = self.run_it()
        self.assertEqual((code, self.heard, REVIEW.exists()), (0, [], False))
        self.assertIn("рассказ пуст", out)

    def test_silence_gives_photos_without_words(self):
        self.phone(10, [mark(1, "p1")])
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        data, story = self.result()
        self.assertEqual((data["without_photo"], story["p1"]), ([], []))

    def test_list_changes_nothing(self):
        self.phone(10, [mark(1, "p1")])
        code, out = self.run_it("--list")
        self.assertEqual((code, self.heard, photo_story.STATE.exists()), (0, [], False))
        self.assertIn("нового 00:10", out)

    # --- личное

    def test_nothing_reaches_git_or_the_media_list(self):
        self.addCleanup(shutil.rmtree, paths.ROOT / ".git", ignore_errors=True)
        subprocess.run(["git", "init", "-q", str(paths.ROOT)], check=True)
        self.speech = [phrase(1, 3, "Тайноеслово.")]
        self.phone(10, [mark(0.2, "p1")])
        self.run_it()
        seen = subprocess.run(["git", "-C", str(paths.ROOT), "-c", "core.quotepath=false", "status", "--porcelain", "-uall"],
                              capture_output=True, text=True).stdout
        self.assertNotIn(".на_проверке", seen)
        self.assertNotIn("Рассказ", seen)
        with contextlib.redirect_stdout(io.StringIO()):
            media.main(["--root", str(paths.ROOT), "add"])
        self.assertFalse([p for p in media.load(media.make_ctx(str(paths.ROOT))) if "Рассказ" in p])
        self.assertNotIn("Тайноеслово", photo_story.STATE.read_text(encoding="utf-8"))


class Language(unittest.TestCase):
    def command(self, *lang):
        """С чем слежение зовёт распознавание, когда имя записи подходит под набор со вторым языком."""
        presets = {"asr.preset": {"two": {"file_words": "альбом", "lang2": "es"}}}
        with (mock.patch.object(paths, "tree_conf", lambda key, default=None: presets.get(key, default)),
              mock.patch.object(audio_watch, "notify"), mock.patch.object(audio_watch, "mark"),
              mock.patch.object(audio_watch, "log"), mock.patch.object(audio_watch, "LOG", Path("/dev/null")),
              mock.patch.object(audio_watch.subprocess, "run", return_value=mock.Mock(returncode=0)) as run):
            audio_watch.recognise("Старый альбом.m4a", "audio01", *lang)
        return run.call_args.args[0]

    def test_story_is_heard_in_russian_only_whatever_the_folder_is_called(self):
        self.assertEqual(self.command("ru")[-3:], ["--ctc", "--lang", "ru"])
        self.assertNotIn("--preset", self.command("ru"))
        self.assertIn("--preset", self.command(), "обычная запись — по-прежнему с набором")


class Draft(unittest.TestCase):
    """Черновик → фразы: паузы по звуку, пропуски основного прохода."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="photo_story_draft_"))
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, data):
        (self.dir / name).write_text(json.dumps(data), encoding="utf-8")

    def wav(self, *spans, total):
        """Шум там, где говорят; остальное — тихий фон."""
        rng = np.random.default_rng(1)
        x = rng.normal(0, 0.0005, total * 16000)
        for a, b in spans:
            x[int(a * 16000):int(b * 16000)] = rng.normal(0, 0.1, int(b * 16000) - int(a * 16000))
        with wave.open(str(self.dir / "audio.wav"), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes((x * 32767).astype("<i2").tobytes())

    def test_pause_is_heard_even_if_a_word_is_stretched_over_it(self):
        self.wav((0, 3), (5, 8), total=9)
        self.write("whisper.json", {"segments": [phrase(0, 4.9, "вот дом"), phrase(4.9, 8, "вот класс")]})
        self.assertEqual([(p["text"], p["after_pause"]) for p in photo_story.phrases(self.dir)],
                         [("вот дом", True), ("вот класс", True)])

    def test_gap_is_filled_and_marked_but_silence_is_not(self):
        self.wav((0, 3), (3.5, 9), (9.5, 12), total=20)
        self.write("whisper.json", {"segments": [phrase(0, 3, "Это дом."), phrase(9.5, 12, "Это класс.")]})
        self.write("rescue.json", [{"start": 4, "end": 8, "text": "Его строил Прокоп."}])
        self.write("gigaam3.json", [{"start": 0, "end": 20, "text": "всё подряд"}])
        got = photo_story.phrases(self.dir)
        self.assertEqual([p["text"] for p in got], ["Это дом.", "Его строил Прокоп.", "Это класс."])
        self.assertIn("повторный", got[1]["heard"])

    def test_words_invented_over_silence_are_marked(self):
        self.wav(total=8)
        self.write("whisper.json", {"segments": [phrase(0, 3.7, "Продолжение следует...")]})
        self.write("rescue.json", [{"start": 3.7, "end": 29.9, "text": "Субтитры"}])
        got = photo_story.phrases(self.dir)
        self.assertEqual([p["text"] for p in got], ["Продолжение следует..."])
        self.assertIn("выдумала", got[0]["heard"])

    def test_recording_without_a_word_makes_an_empty_draft(self):
        self.write("whisper.json", {"segments": []})
        for name in ("gigaam.json", "gigaam_ctc.json", "gigaam3.json"):
            self.write(name, [{"start": 0, "end": 8, "text": ""}])
        with contextlib.redirect_stdout(io.StringIO()):
            asr_pipeline.merge(self.dir)
        self.assertEqual((self.dir / "draft.txt").read_text(encoding="utf-8"), "")
        self.assertEqual(photo_story.phrases(self.dir), [])


if __name__ == "__main__":
    unittest.main()
