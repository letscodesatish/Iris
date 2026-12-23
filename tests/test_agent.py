"""Desktop agent: planning rules, sensitivity, and the executor against a fake desktop (nothing real is touched)."""
import os
os.environ["IRIS_NO_HANDS"] = "1"   # tests never press keys or open apps on this laptop

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from iris import plans
from iris.config import Config
from iris.cortex import parse
from iris.engine import Engine
from iris.hands import HandsError
from iris.screen import Window


class PlanRuleTests(unittest.TestCase):
    def test_common_requests(self):
        cases = {
            "open chrome and search for python tutorials": [{"do": "search", "query": "python tutorials", "site": "google"}],
            "Open Chrome and type hello world and search": [{"do": "search", "query": "hello world", "site": "google"}],
            "search best laptops under 50000 on amazon": [{"do": "search", "query": "best laptops under 50000", "site": "amazon"}],
            "play kesariya on youtube": [{"do": "play_youtube", "query": "kesariya"}],
            "youtube pe lofi music chalao": [{"do": "play_youtube", "query": "lofi music"}],
            "chrome kholo aur python tutorial search karo": [{"do": "search", "query": "python tutorial", "site": "google"}],
            "open youtube and search for virat kohli highlights": [{"do": "search", "query": "virat kohli highlights", "site": "youtube"}],
            "go to github": [{"do": "open_url", "url": "https://github.com"}],
            "open notepad and type I love coding and press enter": [
                {"do": "open_app", "app": "notepad"}, {"do": "type", "text": "I love coding"}, {"do": "press", "keys": "enter"}],
            "open notepad and write a short poem about rain": [
                {"do": "open_app", "app": "notepad"}, {"do": "write", "prompt": "a short poem about rain"}],
            "write an email to my teacher in notepad": [
                {"do": "open_app", "app": "notepad"}, {"do": "write", "prompt": "an email to my teacher"}],
            'type "hello, and goodbye"': [{"do": "type", "text": "hello, and goodbye"}],
            "save it and close notepad": [{"do": "press", "keys": "ctrl+s"}, {"do": "window", "op": "close", "window": "notepad"}],
            "volume up": [{"do": "volume", "op": "up"}],
            "awaaz badhao": [{"do": "volume", "op": "up"}],
            "next song": [{"do": "media", "op": "next"}],
            "close this tab": [{"do": "press", "keys": "ctrl+w"}],
            "click on \"Sign in\"": [{"do": "click", "target": "Sign in"}],
            "minimize chrome": [{"do": "window", "op": "minimize", "window": "chrome"}],
        }
        for text, steps in cases.items():
            self.assertEqual(plans.plan_rules(text), steps, text)

    def test_questions_stay_questions(self):
        for q in ["what is the capital of india?", "search what is RAM and tell me", "write an email to my teacher",
                  "find the latest news about isro", "and what about Mumbai", "who won the last IPL",
                  "explain this error", "read this to me", "remember that my exam is on Monday"]:
            self.assertFalse(plans.looks_like_desktop_task(q), q)

    def test_routing(self):
        self.assertEqual(parse("open chrome and search python").action, "agent.run")
        self.assertEqual(parse("open notepad").action, "app.launch")          # older verified path
        self.assertEqual(parse("approve").action, "control.approve")
        self.assertEqual(parse("stop").action, "control.hush")
        self.assertEqual(parse("what is RAM").action, "reason.local")

    def test_model_plan_validation(self):
        self.assertEqual(plans.parse_model_plan('{"steps": [{"do": "search", "query": "goa flights", "site": "google"}]}'),
                         [{"do": "search", "query": "goa flights", "site": "google"}])
        with self.assertRaises(ValueError):
            plans.parse_model_plan('{"steps": [{"do": "run_shell", "cmd": "del *"}]}')
        with self.assertRaises(ValueError):
            plans.parse_model_plan('{"steps": [{"do": "type"}]}')


class SensitivityTests(unittest.TestCase):
    def test_levels(self):
        s = plans.sensitivity
        self.assertEqual(s({"do": "type", "text": "hi"}, "notepad.exe", "Untitled - Notepad")[0], "ok")
        self.assertEqual(s({"do": "press", "keys": "enter"}, "WhatsApp.exe", "WhatsApp")[0], "approve")
        self.assertEqual(s({"do": "press", "keys": "enter"}, "chrome.exe", "Inbox (3) - Gmail - Google Chrome")[0], "approve")
        self.assertEqual(s({"do": "type", "text": "dir"}, "cmd.exe", "Command Prompt")[0], "approve")
        self.assertEqual(s({"do": "click", "target": "Place order"}, "chrome.exe", "Amazon.in")[0], "approve")
        self.assertEqual(s({"do": "click", "target": "Send"}, "chrome.exe", "Compose - Gmail")[0], "approve")
        self.assertEqual(s({"do": "click", "target": "Images"}, "chrome.exe", "Google")[0], "ok")
        self.assertEqual(s({"do": "open_app", "app": "powershell"})[0], "approve")
        self.assertEqual(s({"do": "open_app", "app": "spotify"})[0], "ok")
        self.assertEqual(s({"do": "open_url", "url": "http://192.168.1.1"})[0], "refuse")
        self.assertEqual(s({"do": "press", "keys": "shift+delete"}, "explorer.exe", "Downloads")[0], "approve")


class FakeHands:
    """Records what the agent asked for; nothing touches the real desktop."""
    HandsError = HandsError

    def __init__(self, front=("notepad.exe", "Untitled - Notepad"), password=False):
        self.log, self.password = [], password
        self.front = Window(101, front[1], "C:/Windows/" + front[0], (0, 0, 800, 600))
        self.type_delay = 0.0

    def windows(self): return [self.front]
    def target(self): return self.front
    def find_window(self, name): return self.front if name.lower() in self.front.title.lower() else None
    def focus(self, hwnd): return True
    def is_elevated(self, hwnd): return False
    def _self_elevated(self): return False
    def focused_element(self): return {"password": self.password}

    def open_app(self, app, cancelled=lambda: False):
        self.log.append(("open_app", app))
        self.front = Window(202, f"Untitled - {app.title()}", f"C:/apps/{app}.exe", (0, 0, 800, 600))
        return self.front

    def open_url(self, url, cancelled=lambda: False): self.log.append(("open_url", url)); return self.front

    def search(self, query, site="google", cancelled=lambda: False):
        self.log.append(("search", query, site))
        return {"window": self.front.title, "verified": True}

    def play_youtube(self, query, cancelled=lambda: False):
        self.log.append(("play", query))
        return {"played": True}

    def type_text(self, text, cancelled=lambda: False, cps=60):
        for i, ch in enumerate(text):
            if cancelled():
                self.log.append(("type", text[:i]))
                return i
            time.sleep(self.type_delay)
        self.log.append(("type", text))
        return len(text)

    def press(self, keys): self.log.append(("press", keys))
    def scroll(self, d): self.log.append(("scroll", d))
    def click(self, target, w=None): self.log.append(("click", target)); return {"found": True}
    def window_op(self, op, w): self.log.append(("window", op))
    def volume(self, op): self.log.append(("volume", op))
    def media(self, op): self.log.append(("media", op))


def engine(tmp, hands=None):
    e = Engine(Config().validate(), Path(tmp) / "t.db")
    e.model_wait_s = 0
    e.agent.h = hands or FakeHands()
    return e


class ExecutorTests(unittest.TestCase):
    def test_runs_steps_and_reports(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            r = e.handle("open notepad and type I love coding and press enter")
            self.assertTrue(r["ok"], r["text"])
            self.assertEqual(e.agent.h.log, [("open_app", "notepad"), ("type", "I love coding"), ("press", "enter")])
            self.assertIn("opened Notepad", r["text"])
            self.assertIn("pressed Enter", r["text"])
            audit = e.store.query("SELECT operation, result FROM audit WHERE operation LIKE 'desk.%' AND decision='EXECUTED'")
            self.assertEqual([a["result"] for a in audit], ["SUCCEEDED"] * 3)
            e.close()

    def test_search_and_play(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            self.assertTrue(e.handle("search python decorators on youtube")["ok"])
            self.assertTrue(e.handle("play kesariya on youtube")["ok"])
            self.assertEqual(e.agent.h.log, [("search", "python decorators", "youtube"), ("play", "kesariya")])
            e.close()

    def test_never_types_into_password_box(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d, FakeHands(password=True))
            r = e.handle("type hunter2")
            self.assertFalse(r["ok"])
            self.assertIn("password", r["text"])
            self.assertEqual(e.agent.h.log, [])
            e.close()

    def test_sensitive_step_waits_for_approval(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d, FakeHands(front=("WhatsApp.exe", "WhatsApp")))
            r = e.handle("type see you at 5 and press enter")
            self.assertTrue(r["needs_approval"])
            self.assertIn("approve", r["text"])
            self.assertEqual(e.agent.h.log, [("type", "see you at 5")])        # stopped before Enter
            r = e.handle("approve")
            self.assertTrue(r["ok"], r["text"])
            self.assertEqual(e.agent.h.log[-1], ("press", "enter"))
            self.assertIsNone(e.agent.pending)
            e.close()

    def test_stop_cancels_a_running_task(self):
        with tempfile.TemporaryDirectory() as d:
            h = FakeHands()
            h.type_delay = 0.01
            e = engine(d, h)
            out = {}
            t = threading.Thread(target=lambda: out.update(e.handle("type " + "a" * 300 + " and press enter")))
            t.start()
            time.sleep(0.4)
            self.assertIn("stopped the task", e.handle("stop")["text"])
            t.join(5)
            self.assertFalse(out["ok"])
            self.assertNotIn(("press", "enter"), h.log)
            self.assertLess(len(h.log[-1][1]), 300)
            e.close()

    def test_only_the_owner_can_start_tasks(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            r = e.handle("open chrome and search python", source="untrusted.client")
            self.assertFalse(r["ok"])
            self.assertEqual(e.agent.h.log, [])
            e.close()

    def test_emergency_stop_blocks_tasks(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            e.handle("emergency stop")
            self.assertFalse(e.handle("volume up")["ok"])
            self.assertEqual(e.agent.h.log, [])
            e.close()

    def test_failure_is_reported_honestly(self):
        with tempfile.TemporaryDirectory() as d:
            h = FakeHands()
            h.click = mock.Mock(side_effect=HandsError("I couldn't find 'Sign in' in 'Google'"))
            e = engine(d, h)
            r = e.handle("open youtube.com and click sign in")
            self.assertFalse(r["ok"])
            self.assertIn("opened youtube.com", r["text"])
            self.assertIn("couldn't", r["text"])
            e.close()

    def test_model_plans_unusual_requests(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            with mock.patch.object(e.model, "wait_available", return_value=(True, "")), \
                 mock.patch.object(e.model, "answer", return_value={"text": '{"steps": [{"do": "search", "query": "cheap flights to goa", "site": "google"}]}'}):
                r = e.handle("start looking for cheap flights to goa")
            self.assertTrue(r["ok"], r["text"])
            self.assertEqual(r["agent"]["planned_by"], "model")
            self.assertEqual(e.agent.h.log, [("search", "cheap flights to goa", "google")])
            e.close()

    def test_write_uses_the_model_then_types(self):
        with tempfile.TemporaryDirectory() as d:
            e = engine(d)
            with mock.patch.object(e.model, "wait_available", return_value=(True, "")), \
                 mock.patch.object(e.model, "answer", return_value={"text": "Rain taps the window,\nsoft and slow."}):
                r = e.handle("open notepad and write a short poem about rain")
            self.assertTrue(r["ok"], r["text"])
            self.assertEqual(e.agent.h.log[-1], ("type", "Rain taps the window,\nsoft and slow."))
            e.close()


if __name__ == "__main__":
    unittest.main()
