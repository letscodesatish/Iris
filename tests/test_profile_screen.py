"""Personal memory and screen reading: rules, safety and the engine flow. No network, no real screen."""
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
        e.store.db.close()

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
        e.store.db.close()

    def test_only_the_owner_can_read_the_profile(self):
        e = engine(self.tmp.name)
        e.memory.remember("name", "Arjun", source="owner.text")
        self.assertIn("Arjun", e.handle("what do you know about me?")["text"])
        r = e.handle("what do you know about me?", source="web.page")
        self.assertFalse(r["ok"])
        self.assertNotIn("Arjun", r["text"])
        self.assertFalse(e.handle("what is my name", source="mail.inbox")["ok"])
        e.store.db.close()

    def test_learning_only_from_the_owner(self):
        e = engine(self.tmp.name)
        with mock.patch("threading.Thread") as th:
            e._learn_later("I live in Chennai", "web.page", "c1")
            e._learn_later("I live in Chennai", "owner.voice", "c2")
        self.assertEqual(th.call_count, 1)
        e.store.db.close()


class ScreenTests(unittest.TestCase):
    SEEN = {"app": "python.exe", "title": "cart.py", "text": "TypeError: can't multiply sequence by non-int", "ms": 80}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.e = engine(self.tmp.name)

    def tearDown(self):
        self.e.store.db.close()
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


if __name__ == "__main__":
    unittest.main()
