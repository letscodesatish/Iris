"""PLANS: turn an owner's desktop request into steps, and judge how sensitive each step is.

Pure logic (no Windows calls), so it is fully unit-tested. Rules cover the common phrasings in English
and Hinglish instantly; anything else goes to the local model (agent.py), whose plan is validated here
against the same fixed set of step types.

A step is a dict: {"do": "<type>", ...fields}. Types and their fields are in STEP_FIELDS.
"""
from __future__ import annotations

import json
import re

STEP_FIELDS: dict[str, tuple[str, ...]] = {
    "open_app": ("app",), "open_url": ("url",), "search": ("query", "site"), "play_youtube": ("query",),
    "type": ("text",), "write": ("prompt",), "press": ("keys",), "click": ("target",),
    "switch": ("window",), "window": ("op", "window"), "scroll": ("direction",),
    "volume": ("op",), "media": ("op",), "wait": ("seconds",),
}
OPTIONAL = {"site", "window"}
SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "github": "https://github.com", "linkedin": "https://www.linkedin.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "twitter": "https://x.com", "x": "https://x.com",
    "wikipedia": "https://www.wikipedia.org", "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
    "netflix": "https://www.netflix.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "stackoverflow": "https://stackoverflow.com", "stack overflow": "https://stackoverflow.com",
    "leetcode": "https://leetcode.com", "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "drive": "https://drive.google.com", "google drive": "https://drive.google.com", "whatsapp web": "https://web.whatsapp.com",
    "geeksforgeeks": "https://www.geeksforgeeks.org", "w3schools": "https://www.w3schools.com",
    "hackerrank": "https://www.hackerrank.com", "codechef": "https://www.codechef.com", "kaggle": "https://www.kaggle.com",
    "spotify": "https://open.spotify.com", "hotstar": "https://www.hotstar.com", "jiocinema": "https://www.jiocinema.com",
}
SEARCH_SITES = {"google", "youtube", "wikipedia", "amazon", "flipkart", "github", "maps", "images", "linkedin",
                "stackoverflow"}
NAMED_KEYS = {
    "new tab": "ctrl+t", "close tab": "ctrl+w", "close this tab": "ctrl+w", "reopen tab": "ctrl+shift+t",
    "refresh": "f5", "reload": "f5", "refresh the page": "f5", "reload the page": "f5", "go back": "alt+left",
    "back": "alt+left", "go forward": "alt+right", "select all": "ctrl+a", "copy": "ctrl+c", "copy it": "ctrl+c",
    "copy this": "ctrl+c", "paste": "ctrl+v", "paste it": "ctrl+v", "paste here": "ctrl+v", "cut": "ctrl+x",
    "undo": "ctrl+z", "redo": "ctrl+y", "save": "ctrl+s", "save it": "ctrl+s", "save this": "ctrl+s",
    "save the file": "ctrl+s", "find": "ctrl+f", "zoom in": "ctrl+plus", "zoom out": "ctrl+minus",
    "switch window": "alt+tab", "show desktop": "win+d", "lock screen": "win+l", "full screen": "f11",
    "fullscreen": "f11", "new window": "ctrl+n", "print": "ctrl+p",
}

_VERB = (r"(?:open|launch|start|search|google|play|type|write|likh\w*|press|hit|click|tap|go to|"
         r"goto|visit|switch to|minimi[sz]e|maximi[sz]e|close|scroll|volume|turn (?:up|down)|increase|decrease|"
         r"raise|lower|mute|unmute|pause|resume|next|previous|new tab|refresh|reload|select all|copy|paste|"
         r"undo|save|zoom|wait|then|and)")
_SPLIT = re.compile(r"\s*(?:,\s*)?\b(?:and then|after that|and|then|phir|aur|uske baad|fir)\b\s*(?=" + _VERB +
                    r"\b|(?:\S+\s+){1,4}(?:kholo|kholna|chalao|lagao|bajao|search karo|likho|band karo|dabao)\b)", re.I)
_URLISH = re.compile(r"^(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|org|net|io|dev|ai|co|edu|gov|app|"
                     r"me|tv|info|xyz|co\.in)(?:/\S*)?$", re.I)
_FILLER = re.compile(r"^(?:(?:please|pls|kindly|can you|could you|will you|would you|iris|hey iris|just|now|"
                     r"also|ok(?:ay)?|for me|jaldi)[,.]?\s+)+", re.I)
_TAIL = re.compile(r"[\s,.!?।]*(?:\s+(?:please|for me|now|right now|na|yaar|bhai))*[\s,.!?।]*$", re.I)
_GENERATE = re.compile(r"^(?:a|an|some|me a|me an|me some|my)\s+.*\b(?:poem|essay|email|mail|letter|paragraph|story|"
                       r"note|notes|summary|application|leave application|caption|speech|article|blog|list|joke|"
                       r"message|reply|answer|code|program|function|script|bio|resume|report|description)\b", re.I)


def _clean(text: str) -> str:
    t = _FILLER.sub("", text.strip())
    return _TAIL.sub("", t).strip()


def _unq(text: str) -> str:
    return _clean(text).strip("\"'“”‘’")


def _url_for(name: str) -> str | None:
    n = name.lower().strip().removesuffix(" website").removesuffix(" site").strip()
    if n in SITES:
        return SITES[n]
    if _URLISH.match(n):
        return n if n.startswith("http") else "https://" + n
    return None


def _quoted(text: str) -> str | None:
    m = re.match(r"^[\"'“‘](.+)[\"'”’]$", text.strip())
    return m.group(1) if m else None


def _search(q: str, site: str | None) -> dict | None:
    q = _unq(q)
    if not q:
        return None
    site = (site or "google").lower().strip()
    site = {"you tube": "youtube", "yt": "youtube", "google maps": "maps", "stack overflow": "stackoverflow",
            "chrome": "google", "browser": "google", "internet": "google", "web": "google",
            "the web": "google", "the internet": "google"}.get(site, site)
    if site not in SEARCH_SITES:
        q, site = f"{q} {site}", "google"
    return {"do": "search", "query": q, "site": site}


def _one(clause: str, prev: dict | None) -> dict | None:
    """One clause -> one step, or None if it isn't a desktop action we know."""
    c = _clean(clause)
    low = c.lower()
    if not c:
        return None
    if low in NAMED_KEYS:
        return {"do": "press", "keys": NAMED_KEYS[low]}
    if m := re.match(r"^(?:open|start)\s+(?:a\s+)?(new tab|new window)$", low):
        return {"do": "press", "keys": NAMED_KEYS[m.group(1)]}
    # play on youtube / music keys
    if m := re.match(r"^(?:play|chalao|lagao|bajao)\s+(.+?)(?:\s+(?:on|in)\s+(?:youtube|yt|you tube))?$", c, re.I):
        what = _clean(m.group(1))
        if what.lower() in ("music", "the music", "song", "the song", "video", "the video", "it"):
            return {"do": "media", "op": "play_pause"}
        return {"do": "play_youtube", "query": what}
    if m := re.match(r"^(?:youtube|yt|you tube)\s+(?:pe|par|par se|me|mein|on)\s+(.+?)\s+(?:chalao|lagao|bajao|play karo|play)$", c, re.I):
        return {"do": "play_youtube", "query": _clean(m.group(1))}
    if m := re.match(r"^(.+?)\s+(?:chalao|lagao|bajao|play karo)$", c, re.I):
        return {"do": "play_youtube", "query": _clean(m.group(1))}
    if re.match(r"^(?:pause|stop)(?: the)? (?:music|song|video|playback)$|^pause$|^resume(?: the)? (?:music|song|video)$", low):
        return {"do": "media", "op": "play_pause"}
    if re.match(r"^(?:next|skip)(?: the)? (?:song|track|video)$|^skip$", low):
        return {"do": "media", "op": "next"}
    if re.match(r"^previous(?: the)? (?:song|track|video)$|^(?:go )?back a song$", low):
        return {"do": "media", "op": "previous"}
    # volume
    if re.match(r"^(?:un)?mute(?: the)?(?: volume| sound| audio)?$", low):
        return {"do": "volume", "op": "mute"}
    if re.match(r"^(?:volume|sound|awaaz|awaz)\s+(?:up|badhao|increase|zyada|tez)|^(?:increase|raise|turn up)\s+(?:the\s+)?(?:volume|sound)", low):
        return {"do": "volume", "op": "up"}
    if re.match(r"^(?:volume|sound|awaaz|awaz)\s+(?:down|kam karo|kam|decrease|dheere|dhire)|^(?:decrease|lower|reduce|turn down)\s+(?:the\s+)?(?:volume|sound)", low):
        return {"do": "volume", "op": "down"}
    # search
    if re.match(r"^(?:search|search it|search that|enter|send|submit|go)$", low) and prev and prev["do"] == "type":
        return {"do": "press", "keys": "enter"}
    if m := re.match(r"^(?:search|google)\s+(?:for\s+|about\s+)?(.+?)(?:\s+(?:on|in|using)\s+([a-z ]+?))?$", c, re.I):
        site = m.group(2)
        if site and site.lower().strip() not in SEARCH_SITES | {"you tube", "yt", "chrome", "browser", "internet",
                                                                 "web", "the web", "the internet", "google maps",
                                                                 "stack overflow"}:
            return _search(f"{m.group(1)} {m.group(2)}" if not site else f"{m.group(1)} on {site}", None)
        return _search(m.group(1), site or ("google" if low.startswith("google") else None))
    if m := re.match(r"^([a-z ]+?)\s+(?:pe|par|me|mein)\s+(.+?)\s+(?:search karo|search|dhoondo|dhundo|khojo)$", c, re.I):
        return _search(m.group(2), m.group(1))
    if m := re.match(r"^(.+?)\s+(?:search karo|search kar do|dhoondo|dhundo|khojo)$", c, re.I):
        return _search(m.group(1), None)
    # open: website, app
    if m := re.match(r"^(?:open|launch|start|go to|goto|visit)\s+(?:the\s+)?(.+?)(?:\s+(?:app|application))?$", c, re.I):
        target = _unq(m.group(1))
        url = _url_for(target)
        if url:
            return {"do": "open_url", "url": url}
        if low.startswith(("go to", "goto")):
            return {"do": "switch", "window": target}
        if len(target.split()) > 4 or re.search(r"\b(for|about|looking|with|to)\b", target, re.I):
            return None          # "start looking for flights": not an app name; let the model plan it
        return {"do": "open_app", "app": target}
    if m := re.match(r"^(.+?)\s+(?:kholo|kholna|khol do|open karo|chalu karo|start karo)$", c, re.I):
        target = _clean(m.group(1))
        url = _url_for(target)
        return {"do": "open_url", "url": url} if url else {"do": "open_app", "app": target}
    if m := re.match(r"^switch to\s+(.+)$", c, re.I):
        return {"do": "switch", "window": _clean(m.group(1))}
    # typing and writing
    if m := re.match(r"^(?:type|likho|type karo)\s+(?:in\s+|out\s+)?(.+)$", c, re.I | re.S):
        return {"do": "type", "text": _quoted(m.group(1)) or m.group(1).strip()}
    if m := re.match(r"^(.+?)\s+(?:likho|type karo|likh do)$", c, re.I | re.S):
        body = m.group(1).strip()
        if not _quoted(body) and re.search(r"\b(poem|essay|email|mail|letter|paragraph|story|application|kavita|"
                                           r"nibandh|patra|kahani)\b", body, re.I):
            return {"do": "write", "prompt": re.sub(r"^(?:ek|1)\s+", "a ", body, flags=re.I)}
        return {"do": "type", "text": _quoted(body) or body}
    if m := re.match(r"^write\s+(?:down\s+)?(.+?)(?:\s+(?:in|into|on)\s+(?:it|there|notepad|word|the document|the file))?$", c, re.I | re.S):
        body = m.group(1).strip()
        if q := _quoted(body):
            return {"do": "type", "text": q}
        if _GENERATE.match(body):
            body = re.sub(r"\s+(?:here|there|in it|in this|into it|below)$", "", body, flags=re.I)
            return {"do": "write", "prompt": body}
        return {"do": "type", "text": body}
    # keys, clicks, windows, scrolling
    if m := re.match(r"^(?:press|hit|dabao)\s+(?:the\s+)?(.+?)(?:\s+(?:key|button))?$", c, re.I):
        keys = re.sub(r"\s*(?:and|then|plus|\+)\s*", "+", m.group(1).lower().strip())
        keys = {"control": "ctrl", "return": "enter"}.get(keys, keys)
        return {"do": "press", "keys": keys}
    if m := re.match(r"^(?:enter|send it|submit it)$", low):
        return {"do": "press", "keys": "enter"}
    if m := re.match(r"^(?:click|tap|press on|select)\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+(?:button|link|tab|option|menu))?$", c, re.I):
        return {"do": "click", "target": _unq(m.group(1))}
    if m := re.match(r"^(minimi[sz]e|maximi[sz]e|close)\s*(?:the\s+)?(.*?)(?:\s+window)?$", c, re.I):
        op = "minimize" if m.group(1).lower().startswith("mini") else ("maximize" if m.group(1).lower().startswith("maxi") else "close")
        target = _clean(m.group(2))
        if target.lower() in ("", "it", "this", "that", "window", "this window", "the window", "current window"):
            target = ""
        if op == "close" and target.lower() in ("tab", "this tab", "the tab"):
            return {"do": "press", "keys": "ctrl+w"}
        return {"do": "window", "op": op, "window": target}
    if m := re.match(r"^(.+?)\s+band karo$", c, re.I):
        return {"do": "window", "op": "close", "window": _clean(m.group(1))}
    if m := re.match(r"^scroll\s+(up|down)(?:\s+(?:a bit|a little|more|again))?$|^scroll$", low):
        return {"do": "scroll", "direction": m.group(1) or "down"}
    if m := re.match(r"^wait(?:\s+(?:for\s+)?(\d+)\s*(?:s|sec|secs|seconds?))?$", low):
        return {"do": "wait", "seconds": int(m.group(1) or 2)}
    return None


def plan_rules(text: str) -> list[dict] | None:
    """Every clause parsed -> the steps; any clause not understood -> None (the model plans instead)."""
    t = text.strip()
    if not t or len(t) > 600:
        return None
    # "write a poem in notepad" / "type my notes in word": open that app first
    m = re.match(r"^(.*\b(?:write|type|likho)\b.+?)\s+(?:in|into|on)\s+(notepad|word|wordpad|sticky notes)[\s.!]*$", t, re.I)
    if m and not re.search(r"\b(open|launch|start|kholo)\b", m.group(1), re.I):
        t = f"open {m.group(2)} and {m.group(1)}"
    # don't split inside quotes or inside the text of a type/write clause beyond the next real action
    clauses = [c for c in _SPLIT.split(t) if c and c.strip()]
    steps: list[dict] = []
    for c in clauses:
        s = _one(c, steps[-1] if steps else None)
        if s is None:
            if steps and steps[-1]["do"] == "type":            # "type hello and goodbye": all one text
                steps[-1]["text"] += " and " + c.strip()
                continue
            return None
        steps.append(s)
    return _tidy(steps) or None


def _tidy(steps: list[dict]) -> list[dict]:
    """Small fixes: "open youtube and search X" -> search on YouTube; "open chrome and search" -> search
    (which opens the browser itself)."""
    out: list[dict] = []
    for s in steps:
        if out and s["do"] == "search" and out[-1]["do"] == "open_url":
            host = out[-1]["url"]
            for site in ("youtube", "amazon", "flipkart", "github", "wikipedia", "linkedin", "stackoverflow"):
                if site in host and s.get("site", "google") == "google":
                    s = {**s, "site": site}
            out.pop()
        browser_open = out and out[-1]["do"] == "open_app" and \
            out[-1]["app"].lower() in ("chrome", "google chrome", "browser", "edge", "microsoft edge")
        if browser_open and s["do"] in ("search", "play_youtube", "open_url"):
            out.pop()                                           # the browser step opens Chrome anyway
        if out and s["do"] == "play_youtube" and "spotify" in json.dumps(out[-1]).lower():
            out.pop()                                           # "open spotify and play X": Spotify's search
            s = {"do": "open_url", "url": "https://open.spotify.com/search/" + s["query"].replace(" ", "%20")}
        # "open chrome and type X and search" -> search X (typed into the address bar)
        if s["do"] == "press" and s["keys"] == "enter" and len(out) >= 2 and out[-1]["do"] == "type" and \
                out[-2]["do"] == "open_app" and out[-2]["app"].lower() in ("chrome", "google chrome", "browser"):
            text = out.pop()["text"]
            out.pop()
            s = {"do": "search", "query": text, "site": "google"}
        out.append(s)
    return out


DESKTOP_START = re.compile(r"^(?:(?:please|pls|can you|could you|iris|hey iris|ok(?:ay)?|now)[,.]?\s+)*"
                           r"(?:open|launch|start|search|google|play|type|press|click|tap|go to|visit|switch to|"
                           r"minimi[sz]e|maximi[sz]e|close|scroll|turn (?:up|down) the|increase the|decrease the|"
                           r"mute|unmute|pause|new tab|refresh|reload)\b|"
                           r"\b(?:kholo|chalao|lagao|bajao|search karo|band karo|dabao)\b", re.I)
_NOT_DESKTOP = re.compile(r"^(?:(?:please|can you|could you|iris)[,.]?\s+)*(?:write|find|search|look up)\b.*\b(?:tell me|explain|"
                          r"what|who|why|how|answer|batao|summar)", re.I)


def looks_like_desktop_task(text: str) -> bool:
    """Is this probably a 'do it on my laptop' request rather than a question? (Rules matched, or it starts
    with an action verb.) Questions such as 'search what is RAM and tell me' stay questions."""
    t = text.strip()
    if _NOT_DESKTOP.search(t):
        return False
    steps = plan_rules(t)
    if steps:
        # "write an email to my teacher" alone is a request for a draft (answered in chat), unless it says where
        if len(steps) == 1 and steps[0]["do"] == "write" and \
                not re.search(r"\b(here|in (?:this|it|notepad|word|the (?:document|file|box))|into|type it)\b", t, re.I):
            return False
        return True
    return bool(DESKTOP_START.search(t)) and not t.rstrip().endswith("?")


# ---------------------------------------------------------------- the model's plan
PLANNER_PROMPT = """You turn the owner's request into steps for a Windows desktop helper. Reply with JSON only:
{"steps": [ ... ]}

Allowed steps (use exactly these fields):
{"do": "open_app", "app": "<app name>"}
{"do": "open_url", "url": "<https://...>"}
{"do": "search", "query": "<words>", "site": "google|youtube|wikipedia|amazon|flipkart|github|maps|images"}
{"do": "play_youtube", "query": "<song or video>"}
{"do": "type", "text": "<exact text to type>"}
{"do": "write", "prompt": "<what Iris should write, then type>"}
{"do": "press", "keys": "<e.g. enter, ctrl+s, alt+tab, ctrl+t>"}
{"do": "click", "target": "<name of a button or link on screen>"}
{"do": "switch", "window": "<app or window name>"}
{"do": "window", "op": "minimize|maximize|close", "window": "<name, or empty for the current one>"}
{"do": "scroll", "direction": "up|down"}
{"do": "volume", "op": "up|down|mute"}
{"do": "media", "op": "play_pause|next|previous"}
{"do": "wait", "seconds": 2}

Rules:
- As few steps as possible. "search" opens the browser by itself; "type" types into the window in front.
- Never invent passwords, card numbers, phone numbers or other personal data.
- Not a desktop task, or impossible with these steps -> {"steps": []}.

Examples:
"open notepad and write a short poem about rain" -> {"steps": [{"do": "open_app", "app": "notepad"}, {"do": "write", "prompt": "a short poem about rain"}]}
"find cheap flights to goa" -> {"steps": [{"do": "search", "query": "cheap flights to goa", "site": "google"}]}
"put on some relaxing music" -> {"steps": [{"do": "play_youtube", "query": "relaxing music"}]}
"save this file and close it" -> {"steps": [{"do": "press", "keys": "ctrl+s"}, {"do": "window", "op": "close", "window": ""}]}"""


def validate(steps) -> list[dict]:
    """Keep only well-formed steps of known types (a model's plan is untrusted until it passes this)."""
    if not isinstance(steps, list):
        raise ValueError("steps must be a list")
    out = []
    for s in steps[:12]:
        if not isinstance(s, dict) or s.get("do") not in STEP_FIELDS:
            raise ValueError(f"unknown step {s!r}")
        clean = {"do": s["do"]}
        for f in STEP_FIELDS[s["do"]]:
            v = s.get(f)
            if v is None:
                if f in OPTIONAL:
                    continue
                raise ValueError(f"step {s['do']} is missing {f}")
            if f == "seconds":
                v = max(0, min(int(v), 10))
            elif not isinstance(v, str) or len(v) > 4000:
                raise ValueError(f"step {s['do']}: {f} must be text")
            clean[f] = v
        out.append(clean)
    return out


def parse_model_plan(raw: str) -> list[dict]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        raise ValueError("no JSON in the plan")
    return validate(json.loads(m.group(0)).get("steps", []))


# ---------------------------------------------------------------- how sensitive is a step?
MESSAGING_APPS = re.compile(r"whatsapp|telegram|signal|discord|slack|teams|skype|messenger|outlook|thunderbird|"
                            r"mail|olk|zoom", re.I)
MESSAGING_TITLES = re.compile(r"whatsapp|telegram|gmail|outlook|inbox|compose|messages|messenger|direct|\bdm\b|"
                              r"discord|slack|teams|linkedin.*messag|instagram|chat\b", re.I)
MONEY_TITLES = re.compile(r"checkout|payment|\bpay\b|cart|upi|bank|paytm|phonepe|razorpay|billing|order summary|"
                          r"place order|wallet|net ?banking|credit card|debit card", re.I)
SYSTEM_APPS = re.compile(r"^(?:cmd|powershell|pwsh|windowsterminal|wt|conhost|bash|wsl|mintty|regedit|mmc|taskmgr|"
                         r"systemsettings|control|msconfig|diskmgmt|compmgmt|gpedit|services)\.exe$", re.I)
SYSTEM_TITLES = re.compile(r"^run$|command prompt|powershell|terminal|registry editor|task manager|"
                           r"device manager|disk management|group policy|services", re.I)
DANGER_CLICKS = re.compile(r"\b(send|post|publish|tweet|reply all|buy|purchase|order|pay|checkout|place order|"
                           r"transfer|delete|remove|uninstall|format|erase|wipe|confirm|submit|sign out|log ?out|"
                           r"reset|share|install|subscribe|unsubscribe|accept|allow|agree|grant|empty (recycle )?bin|"
                           r"permanently|discard|block|report|unfriend|leave group)\b", re.I)
DANGER_APPS = re.compile(r"\b(regedit|registry|diskpart|format|cmd|command prompt|powershell|pwsh|terminal|"
                         r"windows terminal|wsl|bash|group policy|gpedit|services|msconfig)\b", re.I)


def sensitivity(step: dict, app: str = "", title: str = "") -> tuple[str, str]:
    """("ok" | "approve" | "refuse", why). 'approve' = the owner must say approve for exactly this step."""
    do = step["do"]
    name = (title.split(" - ")[-1].strip() if title else "") or app       # "WhatsApp", "Gmail", "Notepad"
    messaging = bool(MESSAGING_APPS.search(app) or MESSAGING_TITLES.search(title))
    money = bool(MONEY_TITLES.search(title))
    system = bool(SYSTEM_APPS.match(app or "") or SYSTEM_TITLES.search(title))
    if do == "open_app" and DANGER_APPS.search(step["app"]):
        return "approve", f"{step['app']} can run commands or change system settings"
    if do == "open_url" and re.search(r"(^|//)(?:[^/]*\.)?(?:localhost|127\.|10\.|192\.168\.)", step["url"]):
        return "refuse", "I only open public websites"
    if do == "click":
        if DANGER_CLICKS.search(step["target"]):
            return "approve", f"clicking “{step['target']}” could send, buy, delete or change something"
        if money:
            return "approve", "this looks like a payment page"
    if do in ("type", "write", "press"):
        keys = step.get("keys", "").lower()
        if do == "press" and re.search(r"(^|\+)(delete|del)$", keys) and "shift" in keys:
            return "approve", "Shift+Delete deletes permanently"
        if system:
            return "approve", f"typing into {name} can run commands or change system settings"
        if money:
            return "approve", "this looks like a payment page"
        if messaging and (do == "press" and "enter" in keys):
            return "approve", f"pressing Enter in {name} would send a message"
        if messaging and do in ("type", "write") and step.get("text", step.get("prompt", "")).endswith("\n"):
            return "approve", f"this would send a message in {name}"
    if do == "window" and step.get("op") == "close" and system:
        return "ok", ""
    return "ok", ""


_HOST = re.compile(r"^https?://(www\.)?")


def describe(step: dict) -> str:
    """Past-tense summary for replies: 'searched YouTube for “lofi”'."""
    d = step["do"]
    short = lambda s, n=40: (s[:n] + "…") if len(s) > n else s   # noqa: E731
    return {
        "open_app": lambda: f"opened {step['app'].title() if step['app'].islower() else step['app']}",
        "open_url": lambda: "opened " + _HOST.sub("", step["url"]).rstrip("/"),
        "search": lambda: f"searched {step.get('site', 'google').title()} for “{short(step['query'])}”",
        "play_youtube": lambda: f"played “{short(step['query'])}” on YouTube",
        "type": lambda: f"typed “{short(step['text'])}”",
        "write": lambda: f"wrote {short(step['prompt'])}",
        "press": lambda: f"pressed {step['keys'].title()}",
        "click": lambda: f"clicked “{short(step['target'])}”",
        "switch": lambda: f"switched to {step['window']}",
        "window": lambda: f"{step['op']}d {step.get('window') or 'the window'}".replace("closed", "closed"),
        "scroll": lambda: f"scrolled {step['direction']}",
        "volume": lambda: {"up": "turned the volume up", "down": "turned the volume down", "mute": "toggled mute"}[step["op"]],
        "media": lambda: {"play_pause": "toggled play/pause", "next": "skipped to the next track",
                          "previous": "went back a track"}[step["op"]],
        "wait": lambda: f"waited {step['seconds']} s",
    }[d]()
