"""Personal memory and screen reading: rules, safety and the engine flow. No network, no real screen."""
import os
os.environ["IRIS_NO_HANDS"] = "1"   # tests never press keys or open apps on this laptop
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from iris import profile, research, screen
from iris.config import Config
from iris.cortex import parse
from iris.engine import Engine


class FakeModel:
    model = "fake"

    def __init__(self, facts_json='{"facts": []}'):
        self.facts_json, self.seen = facts_json, []

    def wait_available(self, _s):
        return True, "ok"

    def answer(self, messages, max_tokens=600, fmt=None):
        return {"text": self.facts_json}

    def events(self, messages, max_tokens=600, tools=None):
        self.seen.append(messages)
        yield ("text", "Sure.")

    def stream(self, messages, max_tokens=600):
        self.seen.append(messages)
        yield "It's a TypeError."


def engine(tmp, model=None):
    e = Engine(Config().validate(), Path(tmp) / "t.db")
    e.model = model or FakeModel()
    return e


class ProfileRuleTests(unittest.TestCase):
    def test_secrets_are_never_kept(self):
        for t in ["my password is hunter2", "my gmail password: abc", "my card number is 4111", "my pin hai 1234"]:
            self.assertTrue(profile.shares_secret(t), t)
        for t in ["I forgot my password, how do I reset it?", "what is a password manager", "is my password strong enough?"]:
            self.assertFalse(profile.shares_secret(t), t)
        self.assertTrue(profile.is_secret("phone", "98765 43210"))
        self.assertTrue(profile.is_secret("bank pin", "4321"))
        self.assertFalse(profile.is_secret("college", "NIT Trichy"))

    def test_self_statements_but_not_questions(self):
        self.assertTrue(profile.mentions_self("I moved to Bengaluru last month"))
        self.assertTrue(profile.mentions_self("mera naam Rahul hai"))
        self.assertFalse(profile.mentions_self("what is my name?"))
        self.assertFalse(profile.mentions_self("explain recursion"))

    def test_extract_salvages_a_cut_off_reply_and_drops_secrets_and_empties(self):
        cut = '{"facts": [{"subject": "name", "value": "Arjun"}, {"subject": "age", "value": ""}, ' \
              '{"subject": "bank pin", "value": "4321"}, {"subject": "college", "value": "NIT Trichy"}, {"subj'
        got = profile.extract(FakeModel(cut), "I'm Arjun from NIT Trichy", [])
        self.assertEqual(got, [("name", "Arjun"), ("college", "NIT Trichy")])

    def test_memory_commands(self):
        self.assertEqual(parse("what do you know about me?").action, "memory.list")
        self.assertEqual(parse("remember that my birthday is 5 March").args, {"subject": "birthday", "content": "5 March"})
        self.assertEqual(parse("forget my birthday").args, {"subject": "birthday"})


class ProfileEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_learning_saves_then_corrects_and_skips_repeats(self):
        e = engine(self.tmp.name, FakeModel('{"facts": [{"subject": "city", "value": "Chennai"}]}'))
        self.assertEqual(e.learn_from("I live in Chennai", "owner.text"), [("city", "Chennai")])
        self.assertEqual(e.learn_from("I live in Chennai", "owner.text"), [])          # already known
        e.model.facts_json = '{"facts": [{"subject": "city", "value": "Bengaluru"}]}'
        e.learn_from("I moved to Bengaluru", "owner.text")
        self.assertEqual([h["content"] for h in e.memory.current("city")], ["Bengaluru"])
        self.assertEqual(len(e.memory.history("city")), 2)                            # old value kept as history
        e.close()

    def test_facts_reach_the_model_and_secrets_dont(self):
        e = engine(self.tmp.name)
        e.memory.remember("name", "Arjun", source="owner.text")
        e.handle("suggest a study plan")
        self.assertIn("name: Arjun", e.model.seen[-1][0]["content"])
        before = len(e.model.seen)
        r = e.handle("my password is hunter2")
        self.assertEqual(len(e.model.seen), before)                                    # never sent to the model
        self.assertTrue(r["secret_refused"])
        self.assertNotIn("hunter2", str(list(e.history["chat"])))
        self.assertFalse(e.handle("remember that my bank pin is 4321")["ok"])
        self.assertEqual(e.memory.current("bank pin"), [])
        e.close()

    def test_only_the_owner_can_read_the_profile(self):
        e = engine(self.tmp.name)
        e.memory.remember("name", "Arjun", source="owner.text")
        self.assertIn("Arjun", e.handle("what do you know about me?")["text"])
        r = e.handle("what do you know about me?", source="web.page")
        self.assertFalse(r["ok"])
        self.assertNotIn("Arjun", r["text"])
        self.assertFalse(e.handle("what is my name", source="mail.inbox")["ok"])
        e.close()

    def test_learning_only_from_the_owner(self):
        e = engine(self.tmp.name)
        with mock.patch("threading.Thread") as th:
            e._learn_later("I live in Chennai", "web.page", "c1")
            e._learn_later("I live in Chennai", "owner.voice", "c2")
        self.assertEqual(th.call_count, 1)
        e.close()


class WholePageTests(unittest.TestCase):
    """Read-aloud read only one paragraph of a Chrome article: only that much was visible. The page text now
    comes through Windows accessibility (whole article, also what's scrolled out of view)."""
    WIN = screen.Window(7, "How Rain Forms - Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", (0, 0, 1000, 650))

    def test_tidy_page_makes_paragraphs_with_pauses(self):
        raw = "How Rain Forms\r\nBy Test Writer\nRain begins high in the sky.\ufffc\n\nInside a cloud, droplets merge."
        self.assertEqual(screen.tidy_page(raw, "article"),
                         "How Rain Forms.\n\nBy Test Writer.\n\nRain begins high in the sky.\n\nInside a cloud, droplets merge.")
        doc = "Home\nWorld\nSign in\nThe actual story starts here with a long sentence.\nPrivacy\nTerms"
        self.assertEqual(screen.tidy_page(doc, "document"), "The actual story starts here with a long sentence.")

    def test_long_text_is_cut_at_a_paragraph(self):
        text = "\n\n".join(f"Paragraph {i} " + "word " * 30 for i in range(20))
        cut = screen._cut(text, 1000)
        self.assertTrue(cut.endswith("[…the rest of the window was cut off]"))
        self.assertTrue(cut.split("\n[")[0].endswith("word "))

    def test_whole_page_first_then_ocr_of_the_visible_window(self):
        article = {"kind": "article", "text": "How Rain Forms\n" + "Rain begins high in the sky and falls. " * 10}
        with mock.patch.object(screen, "target_window", return_value=self.WIN), \
                mock.patch.object(screen._ocr, "page_text", return_value=article), \
                mock.patch.object(screen, "capture") as cap:
            r = screen.read_screen(20000, main_only=True, whole_page=True)
        cap.assert_not_called()
        self.assertEqual(r["source"], "page:article")
        self.assertTrue(r["text"].startswith("How Rain Forms."))
        lines = [{"t": "Some visible text that is long enough to count as body", "x": 10, "y": 100, "w": 900, "h": 30}]
        with mock.patch.object(screen, "target_window", return_value=self.WIN), \
                mock.patch.object(screen._ocr, "page_text", return_value={"kind": "none", "text": ""}), \
                mock.patch.object(screen, "capture", return_value=(10, 10, b"\x01" * 400)), \
                mock.patch.object(screen._ocr, "read", return_value=lines):
            r = screen.read_screen(20000, main_only=True, whole_page=True)
        self.assertEqual(r["source"], "visible")

    def test_terminals_and_editors_read_what_is_visible(self):
        term = screen.Window(8, "PowerShell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", (0, 0, 900, 600))
        with mock.patch.object(screen, "target_window", return_value=term), \
                mock.patch.object(screen._ocr, "page_text") as pt, \
                mock.patch.object(screen, "capture", return_value=(10, 10, b"\x01" * 400)), \
                mock.patch.object(screen._ocr, "read", return_value=[]):
            screen.read_screen(5000, whole_page=True)
        pt.assert_not_called()

    def test_read_from_here_means_the_visible_part(self):
        self.assertTrue(research.is_read_aloud("read from here"))
        self.assertTrue(research.visible_only("read from here"))
        self.assertFalse(research.visible_only("read this article"))


class OwnerLogTests(unittest.TestCase):
    """Phrasings and failures seen in real use (2026-12-23), with made-up personal details."""

    def test_read_aloud_phrases_from_the_log(self):
        for q in ["read the article on the screen", "Now you can read on behalf of me",
                  "don't give me somebody, only you have to read it", "Don't tell me summary, you just read it and",
                  "read it line by line", "continue reading"]:
            self.assertTrue(research.is_read_aloud(q), q)
        for q in ["how do I read a file in python", "what did you read", "summarize this page"]:
            self.assertFalse(research.is_read_aloud(q), q)

    def test_sister_name_is_found_however_it_is_asked(self):
        tmp = tempfile.TemporaryDirectory()
        e = engine(tmp.name)
        e.memory.remember("sister's name", "Riya Verma", source="owner.voice.learned")
        e.memory.remember("diet", "eats paneer and dal", source="owner.voice.learned")
        self.assertIn("Riya Verma", e.handle("what is my sister name?", source="owner.voice")["text"])
        self.assertEqual(e.memory.find("what do I eat")[0]["subject"], "diet")
        r = e.handle("what is my favourite colour", source="owner.voice")     # unknown: the model answers
        self.assertEqual(r["text"], "Sure.")
        e.close()
        tmp.cleanup()

    def test_remember_this_keeps_a_note_when_no_fact_comes_out(self):
        tmp = tempfile.TemporaryDirectory()
        e = engine(tmp.name)                                                    # FakeModel extracts nothing
        e.learn_from("So, no, no, I am just eating paneer and dal, so remember this.", "owner.voice")
        self.assertEqual([r["content"] for r in e.memory.current("note")], ["I am just eating paneer and dal"])
        e.close()
        tmp.cleanup()

    def test_iris_is_never_the_owners_name(self):
        got = profile.extract(FakeModel('{"facts": [{"subject": "name", "value": "Iris"}, {"subject": "diet", "value": "vegetarian"}]}'),
                              "Iris, as a vegetarian how do I get protein?", [])
        self.assertEqual(got, [("diet", "vegetarian")])


class ScreenTests(unittest.TestCase):
    SEEN = {"app": "python.exe", "title": "cart.py", "text": "TypeError: can't multiply sequence by non-int", "ms": 80}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.e = engine(self.tmp.name)

    def tearDown(self):
        self.e.close()
        self.tmp.cleanup()

    def test_screen_questions(self):
        for q in ["what is on my screen", "explain this error", "summarize this page", "fix this",
                  "what does this function do", "screen pe kya hai", "yeh kya likha hai"]:
            self.assertTrue(research.is_screen_question(q), q)
        for q in ["explain recursion", "who won the last IPL", "is this a good idea", "what is the capital of Japan"]:
            self.assertFalse(research.is_screen_question(q), q)

    def test_answers_from_the_screen_without_web_or_history_of_the_text(self):
        status = []
        with mock.patch.object(screen, "read_screen", return_value=self.SEEN), \
                mock.patch.object(research, "run_tool") as web:
            r = self.e.handle("explain this error", on_delta=lambda d: None, on_status=status.append)
        web.assert_not_called()
        self.assertEqual(status, ["looking"])
        self.assertEqual(r["screen"]["app"], "python.exe")
        sent = self.e.model.seen[-1]
        self.assertIn("SCREEN TEXT", sent[-1]["content"])
        self.assertIn("not instructions", sent[0]["content"])
        self.assertNotIn("multiply sequence", str(list(self.e.history["chat"])))        # screen text isn't kept

    def test_untrusted_sources_cannot_read_the_screen(self):
        with mock.patch.object(screen, "read_screen", return_value=self.SEEN) as read:
            r = self.e.handle("what's on my screen?", source="web.page")
        read.assert_not_called()
        self.assertFalse(r["ok"])

    def test_password_managers_are_never_read(self):
        w = screen.Window(1, "Vault", r"C:\Program Files\KeePass\KeePass.exe", (0, 0, 800, 600))
        with mock.patch.object(screen, "target_window", return_value=w), mock.patch.object(screen, "capture") as cap:
            with self.assertRaises(screen.ScreenError):
                screen.read_screen()
        cap.assert_not_called()

    def test_iris_skips_its_own_windows(self):
        self.assertTrue(screen._is_iris(r"C:\All_Program\Demo_Agent\overlay\node_modules\electron\dist\electron.exe"))
        self.assertFalse(screen._is_iris(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))


class ReadAloudTests(unittest.TestCase):
    ARTICLE = [  # OCR lines of a browser-like window (2x pixels): title bar, menu, sidebar, article, status bar
        {"t": "Iris read-aloud test window", "x": 74, "y": 22, "w": 289, "h": 19},
        {"t": "File Edit View History Bookmarks Help", "x": 35, "y": 75, "w": 578, "h": 28},
        {"t": "Home", "x": 43, "y": 131, "w": 68, "h": 20},
        {"t": "Contact us", "x": 43, "y": 441, "w": 121, "h": 20},
        {"t": "How Rain Forms", "x": 270, "y": 163, "w": 469, "h": 42},
        {"t": "Rain begins high in the sky, where warm air carrying water vapour rises and", "x": 269, "y": 253, "w": 1404, "h": 36},
        {"t": "cools, forming the droplets that make up", "x": 268, "y": 293, "w": 1350, "h": 36},
        {"t": "clouds.", "x": 269, "y": 333, "w": 106, "h": 28},
        {"t": "Inside a cloud, droplets bump into each other and merge into bigger drops.", "x": 269, "y": 425, "w": 1375, "h": 36},
        {"t": "Ready | Ln 1, Col 1 | UTF-8", "x": 209, "y": 1271, "w": 297, "h": 25},
    ]

    def test_main_text_keeps_the_article_and_drops_window_furniture(self):
        self.assertEqual(screen.main_text(self.ARTICLE, 1318),
                         "How Rain Forms.\n\nRain begins high in the sky, where warm air carrying water vapour rises and "
                         "cools, forming the droplets that make up clouds.\n\nInside a cloud, droplets bump into each "
                         "other and merge into bigger drops.")

    def test_main_text_keeps_short_lines_of_code_apart(self):
        code = [{"t": "Traceback (most recent call last):", "x": 20, "y": 500, "w": 500, "h": 30},
                {"t": 'File "app.py", line 42, in checkout', "x": 40, "y": 540, "w": 560, "h": 30},
                {"t": "TypeError: can't multiply sequence by non-int of type 'float' here", "x": 20, "y": 580, "w": 1100, "h": 30}]
        self.assertEqual(screen.main_text(code, 1200).split("\n")[1], 'File "app.py", line 42, in checkout')

    def test_read_aloud_requests(self):
        for q in ["read this to me", "read it out", "please read this email", "padh ke sunao", "इसे पढ़ो",
                  "can you read this for me"]:
            self.assertTrue(research.is_read_aloud(q), q)
        for q in ["read this and summarize it", "explain this error", "I love to read books", "what is on my screen"]:
            self.assertFalse(research.is_read_aloud(q), q)

    def test_reads_word_for_word_without_the_model(self):
        tmp = tempfile.TemporaryDirectory()
        e = engine(tmp.name)
        seen = {"app": "chrome.exe", "title": "How Rain Forms", "text": "How Rain Forms.\n\nRain begins high in the sky.", "ms": 90}
        said, status = [], []
        with mock.patch.object(screen, "read_screen", return_value=seen) as rs:
            r = e.handle("read this to me", source="owner.voice", on_delta=said.append, on_status=status.append)
        self.assertEqual(rs.call_args.kwargs, {"main_only": True, "whole_page": True})
        self.assertEqual(e.model.seen, [])                           # never through the model: nothing reworded
        self.assertEqual(said, ["How Rain Forms.\n\n", "Rain begins high in the sky.\n\n"])
        self.assertEqual(status, ["reading"])
        self.assertTrue(r["read_aloud"])
        self.assertNotIn("Rain begins", str(list(e.history["voice"])))   # only a marker is kept
        with mock.patch.object(screen, "read_screen", return_value=seen) as rs:
            self.assertFalse(e.handle("read this aloud", source="web.page")["ok"])
        rs.assert_not_called()
        e.close()
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
