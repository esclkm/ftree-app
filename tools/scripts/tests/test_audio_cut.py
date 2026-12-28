"""Запись до проверки на личное и после неё (audio_watch.py, audio_cut.py, media.py): непроверенное не уходит ни в опись,
ни в облако, ни в git; вырезанного нет ни в одном оставшемся файле; сбой до конца сборки ничего не стирает.

Звук сгенерирован: три куска по 10 секунд разной высоты — 440, 880 и 660 Гц; средний вырезаем. Облако — подменённый rclone.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_tree  # noqa: E402,F401  — дерево для тестов: вымышленный образец, не живое (tests/sample_tree.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio_cut  # noqa: E402
import audio_watch  # noqa: E402
import media  # noqa: E402
import paths  # noqa: E402
import sync  # noqa: E402

try:
    FFMPEG = media.ffmpeg()
except SystemExit:
    FFMPEG = None
NAME = "Садовая 7.m4a"
SECRET = "вырезанноеслово"
REVIEW = paths.AUDIO_REVIEW
RAW = paths.TRANSCRIPTS_AUDIO / "_raw_audio05"

# «распознавание»: пишет черновик туда, куда велит настоящее правило paths.audio_draft; FAIL — падает
FAKE_ASR = """
import os, sys
sys.path.insert(0, os.environ["REAL_SCRIPTS"])
import paths
if os.environ.get("ASR_FAIL"): sys.exit(3)
slug = sys.argv[sys.argv.index("--slug") + 1]
(paths.audio_draft(slug) / "draft.txt").write_text("[00:01] черновик", encoding="utf-8")
"""


def piece(a, b, text):
    return {"start": a, "end": b, "text": text}


def spoken(a, b, *words):
    step = (b - a) / len(words)
    return piece(a, b, " " + " ".join(words)) | {
        "tokens": [101, 202], "seek": 0,
        "words": [{"word": " " + w, "start": a + i * step, "end": a + (i + 1) * step, "probability": 0.9}
                  for i, w in enumerate(words)]}


def pitch(sound: Path) -> set[int]:
    """Какие из трёх высот слышны в файле."""
    raw = subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-i", str(sound), "-f", "f32le", "-ac", "1", "-ar",
                          "8000", "-"], capture_output=True, check=True).stdout
    power = np.abs(np.fft.rfft(np.frombuffer(raw, dtype="<f4")))
    hz = np.arange(len(power)) * 8000 / (2 * (len(power) - 1))
    peak = {f: power[(hz > f - 20) & (hz < f + 20)].max() for f in (440, 660, 880)}
    return {f for f, p in peak.items() if p > max(peak.values()) / 50}


class Cloud:
    """rclone вместо настоящего: имена файлов закрытого хранилища."""

    def __init__(self, *names):
        self.names, self.calls, self.down, self.stuck = set(names), [], False, False

    def __call__(self, *args, **kw):
        self.calls.append(args)
        if args[0] == "lsjson":
            if self.down:
                return SimpleNamespace(returncode=1, stdout="", stderr="no network")
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
                [{"Path": n.removeprefix("media/"), "Size": 1} for n in sorted(self.names)]))
        if args[0] == "deletefile" and not self.stuck:
            self.names.discard(args[-1].removeprefix("t:"))
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(audio_watch.WATCH.state.is_relative_to(paths.ROOT), "состояние — во временном дереве")
        self.tmp = Path(tempfile.mkdtemp(prefix="audio_cut_test_"))
        self.trash = self.tmp / "trash"
        self.trash.mkdir()
        for p in (paths.AUDIO, paths.TRANSCRIPTS_AUDIO):
            p.mkdir(parents=True, exist_ok=True)
        self.cloud = Cloud()
        env = {"MEDIA_CACHE": str(self.tmp / "cache"), "MEDIA_TRASH": str(self.trash), "MEDIA_REMOTE": "t:",
               "MEDIA_NO_KEYCHAIN": "1", "REAL_SCRIPTS": str(paths.SCRIPTS)}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(media, "rclone", self.cloud),
                      mock.patch.object(audio_watch, "notify", lambda text: None),
                      mock.patch.object(audio_watch._watch, "settled", lambda files: files)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.clean)

    def clean(self):
        for p in (self.tmp, paths.AUDIO, paths.TRANSCRIPTS_AUDIO, paths.ROOT / "media", paths.ROOT / ".git"):
            shutil.rmtree(p, ignore_errors=True)
        for p in (audio_watch.WATCH.state, audio_watch.LOG):
            p.unlink(missing_ok=True)

    def state(self):
        return audio_watch.load_state()["files"]

    def media(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = media.main(["--root", str(paths.ROOT), *argv])
        return code, out.getvalue()


class Watch(Base):
    def run_watch(self, fail=False):
        fake = self.tmp / "scripts"
        fake.mkdir(exist_ok=True)
        (fake / "asr_pipeline.py").write_text(FAKE_ASR, encoding="utf-8")
        with mock.patch.object(paths, "SCRIPTS", fake), mock.patch.dict(os.environ, {"ASR_FAIL": "1"} if fail else {}):
            audio_watch.cmd_run()

    def test_new_recording_stops_at_review_and_reaches_neither_list_nor_cloud_nor_git(self):
        subprocess.run(["git", "init", "-q", str(paths.ROOT)], check=True)
        (paths.AUDIO / NAME).write_bytes(b"sound")
        self.media("add")   # коммит раньше, чем слежение забрало запись
        self.media("push")
        self.assertEqual(media.load(media.make_ctx(str(paths.ROOT))), {})
        self.run_watch()
        self.assertEqual((REVIEW / NAME).read_bytes(), b"sound")
        self.assertFalse((paths.AUDIO / NAME).exists())
        self.assertEqual(self.state()[NAME]["status"], "check")
        self.assertTrue((REVIEW / f"_raw_{self.state()[NAME]['slug']}" / "draft.txt").exists())
        self.assertEqual(list(paths.AUDIO.glob("*.opus")), [])
        self.assertEqual(list(self.trash.iterdir()), [])
        self.media("add")
        self.media("push")
        self.assertEqual(media.load(media.make_ctx(str(paths.ROOT))), {})
        self.assertFalse([c for c in self.cloud.calls if c[0] != "lsjson"])
        git = ["git", "-C", str(paths.ROOT), "-c", "core.quotepath=false"]
        subprocess.run([*git, "add", "-A"], check=True)
        staged = subprocess.run([*git, "diff", "--cached", "--name-only"], capture_output=True, text=True).stdout
        self.assertNotIn(".на_проверке", staged)
        self.assertIn("ждёт проверки на личное", sync.audio_lag())
        # и даже добавленное силой хук не пропустит
        subprocess.run([*git, "add", "-f", *map(str, REVIEW.glob("_raw_*"))], check=True)
        code, out = self.media("check-staged")
        self.assertEqual(code, 1)
        self.assertIn("draft.txt", out)

    def test_put_there_by_hand_is_not_touched(self):
        REVIEW.mkdir()
        (REVIEW / NAME).write_bytes(b"by hand")
        self.run_watch()
        self.assertEqual(self.state(), {})
        self.assertEqual([p.name for p in REVIEW.iterdir()], [NAME])

    def test_second_recording_with_the_same_name(self):
        for body in (b"first", b"second"):
            (paths.AUDIO / NAME).write_bytes(body)
            self.run_watch()
        self.assertEqual((REVIEW / NAME).read_bytes(), b"first")
        self.assertEqual((REVIEW / "Садовая 7_2.m4a").read_bytes(), b"second")
        self.assertEqual(len({f["slug"] for f in self.state().values()}), 2)

    def test_failed_recognition_keeps_the_recording(self):
        (paths.AUDIO / NAME).write_bytes(b"sound")
        self.run_watch(fail=True)
        self.assertEqual(self.state()[NAME]["status"], "failed")
        self.assertEqual((REVIEW / NAME).read_bytes(), b"sound")

    def test_interrupted_recognition_is_reported(self):
        audio_watch.mark(NAME, status="asr", slug="audio05", review=True)
        self.run_watch()
        self.assertEqual(self.state()[NAME]["status"], "failed")

    def test_compress_old_leaves_unchecked_alone(self):
        (paths.AUDIO / NAME).write_bytes(b"sound")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            audio_watch.cmd_compress_old()
        self.assertIn("сначала проверка", out.getvalue())
        self.assertTrue((paths.AUDIO / NAME).exists())


class Keep(unittest.TestCase):
    def test_reading(self):
        self.assertEqual(audio_cut.read_keep("# заметка\n00:00-12:30\n12:30-15:00\n1:00:05–конец\n", 4000.4),
                         [(0, 900), (3605, 4000.4)])
        self.assertEqual(audio_cut.read_keep("00:10.5-01:06", 66.7), [(10.5, 66.7)])   # конец без долей секунды

    def test_refusals(self):
        for text in ("", "00:10", "10-20", "00:20-00:10", "00:00-09:00", "00:00-00:30\n00:20-00:40", "00:75-01:20"):
            with self.subTest(text), self.assertRaises(audio_cut.Stop):
                audio_cut.read_keep(text, 100)


@unittest.skipUnless(FFMPEG, "нет ffmpeg")
class Cut(Base):
    def setUp(self):
        super().setUp()
        REVIEW.mkdir()
        self.record = REVIEW / NAME
        meta = self.tmp / "chapters.txt"
        meta.write_text(f";FFMETADATA1\ntitle={SECRET}\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=30\ntitle={SECRET}\n",
                        encoding="utf-8")
        tones = [x for f in (440, 880, 660) for x in ("-f", "lavfi", "-i", f"sine=frequency={f}:duration=10")]
        subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", *tones, "-i", str(meta), "-filter_complex",
                        "[0][1][2]concat=n=3:v=0:a=1[a]", "-map", "[a]", "-map_metadata", "3", str(self.record)], check=True)
        self.sha = hashlib.sha256(self.record.read_bytes()).hexdigest()
        self.keep = REVIEW / "решение.txt"
        self.keep.write_text("00:00-00:10\n00:20-конец\n", encoding="utf-8")
        self.make_draft(RAW)

    def make_draft(self, d: Path):
        (d / "spot").mkdir(parents=True)
        for wav in ("audio.wav", "audio_boost.wav"):
            subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-i", str(self.record), "-ar", "16000", str(d / wav)],
                           check=True)
        whisper = {"language": "ru", "text": f"всё {SECRET}", "segments": [
            spoken(0, 4, "дед", "жил"), spoken(8, 14, "сад", SECRET, SECRET), spoken(12, 18, SECRET), spoken(21, 25, "дом")]}
        chunks = [piece(0, 9, "дед жил"), piece(7, 22, f"сад {SECRET} дом"), piece(20, 30.01, "дом")]
        files = {"whisper.json": whisper, "whisper_es.json": whisper, "turns.json": [
                     x | {"speaker": 1} for x in whisper["segments"]],
                 "spot/spot_1.json": {"00:01-00:09|ru": "дед", "00:05-00:15|ru": SECRET, "00:21-00:29|es": "casa"},
                 "spot/windows.json": [[SECRET]]}
        files |= dict.fromkeys(("gigaam.json", "gigaam_ctc.json", "gigaam3.json", "rescue.json", "w2v_es.json"), chunks)
        for name, data in files.items():
            (d / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        for name in ("draft.txt", "заметки.txt"):
            (d / name).write_text(f"[00:12] {SECRET}", encoding="utf-8")

    def cut(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = audio_cut.main([NAME, "--slug", "audio05", *argv])
        return code, out.getvalue()

    def everything(self):
        return {p.relative_to(paths.ROOT).as_posix(): p.read_bytes() for d in (paths.AUDIO, paths.TRANSCRIPTS_AUDIO)
                for p in d.rglob("*") if p.is_file() and p.name != ".gitignore"}

    def assert_no_secret(self):
        for d in (paths.ROOT, self.tmp):
            for p in d.rglob("*"):
                if p.is_file() and p.name != "chapters.txt":
                    self.assertNotIn(SECRET.encode(), p.read_bytes(), p)

    def test_show_changes_nothing(self):
        before = self.everything()
        code, out = self.cut("--keep", str(self.keep))
        self.assertEqual(code, 0, out)
        self.assertIn("ничего не изменено", out)
        self.assertEqual(self.everything(), before)
        self.assertFalse(self.cloud.calls)

    def test_cut_piece_is_in_no_file_left(self):
        code, out = self.cut("--keep", str(self.keep), "--yes")
        self.assertEqual(code, 0, out)
        opus = paths.AUDIO / "Садовая 7.opus"
        self.assertAlmostEqual(audio_watch.duration(opus), 20, delta=0.3)
        self.assertEqual(pitch(opus), {440, 660})
        info = subprocess.run([FFMPEG, "-nostdin", "-i", str(opus)], capture_output=True, text=True).stderr
        self.assertNotIn("Chapter", info)
        self.assert_no_secret()
        self.assertNotIn(SECRET, out)
        self.assertEqual([p.name for p in REVIEW.iterdir()], [".gitignore"])
        self.assertEqual({p.relative_to(RAW).as_posix() for p in RAW.rglob("*") if p.is_file()},
                         {"draft.txt", "whisper.json", "whisper_es.json", "turns.json", "gigaam.json", "gigaam_ctc.json",
                          "gigaam3.json", "rescue.json", "w2v_es.json", "spot/spot_1.json"})
        self.assertIn("заметки.txt", out)
        whisper = json.loads((RAW / "whisper.json").read_text(encoding="utf-8"))
        self.assertEqual([(s["start"], s["text"]) for s in whisper["segments"]], [(0, " дед жил"), (8, " сад"), (11, " дом")])
        self.assertNotIn("tokens", whisper["segments"][0])
        self.assertEqual([(c["start"], c["text"]) for c in json.loads((RAW / "gigaam.json").read_text(encoding="utf-8"))],
                         [(0, "дед жил"), (10, "дом")])
        self.assertEqual(json.loads((RAW / "spot/spot_1.json").read_text(encoding="utf-8")),
                         {"00:01-00:09|ru": "дед", "00:11-00:19|es": "casa"})
        self.assertIn("[00:11]", (RAW / "draft.txt").read_text(encoding="utf-8"))
        self.assertIn("ждёт разбора", sync.audio_lag())
        self.media("add")
        self.assertEqual(list(media.load(media.make_ctx(str(paths.ROOT)))), [paths.rel(opus)])
        left = self.everything()
        code, out = self.cut("--keep", str(RAW / "draft.txt"), "--yes")   # повтор
        self.assertEqual((code, self.everything()), (1, left))
        self.assertIn("всё сделано", out)

    def test_copies_in_cloud_trash_cache_and_list_are_erased_and_others_stay(self):
        copy = self.tmp / "cache/opus" / f"{self.sha}.opus"
        copy.parent.mkdir(parents=True)
        copy.write_bytes(b"packed")
        ours = media.remote_name(hashlib.sha256(b"packed").hexdigest(), ".opus")
        self.cloud.names = {ours, "media/aa/other.opus"}
        old = f"{paths.rel(paths.AUDIO)}/{NAME}"
        row = {"path": old, "sha256": self.sha, "size": 1, "kind": "audio", "store": "crypt", "remote": ours, "pushed": "2026-01-01"}
        other = row | {"path": "1_sources/family/other.opus", "sha256": "0" * 64, "remote": "media/aa/other.opus"}
        media.save(media.make_ctx(str(paths.ROOT)), {old: row, other["path"]: other})
        shutil.copy(self.record, self.trash / "Садовая 7 2.m4a")
        (self.trash / NAME).write_bytes(b"another recording, same name")
        code, out = self.cut("--keep", str(self.keep), "--yes")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cloud.names, {"media/aa/other.opus"})
        self.assertIn(("deletefile", "--jottacloud-hard-delete", "t:" + ours), self.cloud.calls)
        self.assertEqual([p.name for p in self.trash.iterdir()], [NAME])
        self.assertFalse(copy.exists())
        self.assertEqual(list(media.load(media.make_ctx(str(paths.ROOT)))), [other["path"]])

    def test_failed_build_and_silent_cloud_keep_everything(self):
        ours = "media/bb/ours.opus"
        row = {"path": "x.m4a", "sha256": self.sha, "size": 1, "kind": "audio", "store": "crypt", "remote": ours, "pushed": "1"}
        media.save(media.make_ctx(str(paths.ROOT)), {"x.m4a": row})
        self.cloud.names = {ours}
        shutil.copy(self.record, self.trash / NAME)
        before = self.everything()
        with mock.patch.object(audio_cut, "total", return_value=5.0):   # длина нового звука не сошлась
            self.assertEqual(self.cut("--keep", str(self.keep), "--yes")[0], 1)
        with mock.patch.object(media, "OPUS", ["-c:a", "no-such-codec"]):
            self.assertEqual(self.cut("--keep", str(self.keep), "--yes")[0], 1)
        self.assertEqual(self.cloud.names, {ours})
        for flag in ("down", "stuck"):
            setattr(self.cloud, flag, True)
            code, out = self.cut("--keep", str(self.keep), "--yes")
            self.assertEqual(code, 1, out)
            setattr(self.cloud, flag, False)
        self.assertEqual(self.everything(), before)
        self.assertTrue((self.trash / NAME).exists())
        self.assertEqual(self.cut("--keep", str(self.keep), "--yes")[0], 0)   # облако вернулось — повтор доводит до конца
        self.assertEqual(self.cloud.names, set())

    def test_draft_kept_beside_the_recording(self):
        RAW.rename(REVIEW / RAW.name)
        audio_watch.mark(NAME, status="check", slug="audio05", review=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(audio_cut.main([NAME, "--keep", str(self.keep), "--yes"]), 0)   # номер — из слежения
        self.assertTrue((RAW / "draft.txt").exists())
        self.assertFalse((REVIEW / RAW.name).exists())
        self.assert_no_secret()

    def test_delete_all(self):
        code, out = self.cut("--delete-all", "--yes")
        self.assertEqual(code, 0, out)
        self.assertFalse(self.record.exists() or RAW.exists())
        self.assertEqual(list(paths.AUDIO.glob("*.opus")), [])
        self.assertNotIn(NAME, self.state())

    def test_leftover_original_is_erased_by_a_repeat_without_a_second_cut(self):
        real = audio_cut.erase

        def busy(p, done, left):
            left.append(f"{p.name}: занят") if p == self.record else real(p, done, left)
        with mock.patch.object(audio_cut, "erase", busy):
            code, out = self.cut("--keep", str(self.keep), "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Не стёрто", out)
        draft = (RAW / "whisper.json").read_bytes()
        self.keep.write_text("00:00-00:10\n", encoding="utf-8")
        self.assertEqual(self.cut("--keep", str(self.keep), "--yes")[0], 0)
        self.assertFalse(self.record.exists())
        self.assertEqual((RAW / "whisper.json").read_bytes(), draft)
        self.assertEqual(len(list(paths.AUDIO.glob("*.opus"))), 1)

    def test_wrong_draft_number_is_refused(self):
        subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=5",
                        str(RAW / "audio.wav")], check=True)
        before = self.everything()
        code, out = self.cut("--keep", str(self.keep), "--yes")
        self.assertEqual((code, self.everything()), (1, before))
        self.assertIn("от другой записи", out)

    def test_draft_already_in_git_is_reported(self):
        git = ["git", "-C", str(paths.ROOT), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "init", "-q", str(paths.ROOT)], check=True)
        subprocess.run([*git, "add", str(RAW / "draft.txt")], check=True)
        subprocess.run([*git, "commit", "-qm", "черновик"], check=True)
        self.assertIn("истории git", self.cut("--delete-all", "--yes")[1])


if __name__ == "__main__":
    unittest.main()
