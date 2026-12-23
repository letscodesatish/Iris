"""Learning the owner's personal details from conversation, and giving them back to the model.

When the owner says something about themselves ("I'm in 3rd year BTech at VIT", "my sister's name is Riya"),
the facts are pulled out in the background after the answer, so learning never slows a reply. They go to the
local SQLite memory (never online) with the owner as the source; a changed fact supersedes the old one, so
history is kept and "correct …" / "forget …" work as before. Secrets are never stored.
"""
from __future__ import annotations

import json
import re

# Any first-person statement may hold a fact ("I moved to Bengaluru", "I got a new laptop"); questions are skipped.
_SELF = re.compile(r"\b(i|i'm|im|i've|i'd|my|mine|me|call me|remember|mera|meri|mere|mujhe|main)\b", re.I)
_QUESTION_ONLY = re.compile(r"^(what|who|when|where|which|how|why|is|are|do|does|can|could|should|would)\b.*\?$", re.I)
SECRET = re.compile(
    r"\b(pass ?words?|passcodes?|pins?|otps?|cvv|card (no|number)|credit card|debit card|bank account|account number|"
    r"ifsc|aadhaa?r|pan (no|number|card)|api ?keys?|secret|token|upi pin|net ?banking)\b", re.I)
_DIGITS = re.compile(r"\d[\d -]{7,}\d")          # long numbers: phone, card, account, Aadhaar-like

EXTRACT = """Read the user's message and pull out facts the user states about THEMSELVES: name, age, birthday,
studies (college, course, year), work, where they live, family, friends, pets, likes and dislikes, habits,
routines, goals, plans, devices they use.

Return JSON: {{"facts": [{{"subject": "...", "value": "..."}}]}}
- subject: 1 to 4 lowercase words naming the attribute, e.g. "name", "birthday", "college", "course",
  "year of study", "city", "hometown", "favourite food", "sister's name", "exam date", "goal", "laptop".
  Reuse a subject from KNOWN FACTS when it is the same attribute.
- value: short, in the user's own words.
- Include ONLY attributes the message actually states. Leave out everything it doesn't mention: never output
  an empty value.
- Only facts stated as true now. Not questions, not hypotheticals, not facts about other people's lives,
  not things the user asked you to look up or explain.
- Never include passwords, PINs, OTPs, card, bank, Aadhaar or PAN numbers, or phone numbers.
- No facts: {{"facts": []}}

KNOWN FACTS:
{known}

USER'S MESSAGE:
{message}"""


_PAIR = re.compile(r'"subject"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"value"\s*:\s*"((?:[^"\\]|\\.)*)"')
# "my password is …", "card number: …": the owner is sharing a secret; Iris says it won't keep it.
_SHARES_SECRET = re.compile(SECRET.pattern + r".{0,20}?(\s*[:=]|\b(is|are|hai)\b)", re.I)


def shares_secret(text: str) -> bool:
    return bool(_SHARES_SECRET.search(text)) and bool(re.search(r"\b(my|mera|meri|mere)\b", text, re.I))


def mentions_self(text: str) -> bool:
    t = text.strip()
    return bool(_SELF.search(t)) and not _QUESTION_ONLY.match(t)


def is_secret(subject: str, value: str) -> bool:
    return bool(SECRET.search(subject) or SECRET.search(value) or _DIGITS.search(value))


def normalise_subject(subject: str) -> str:
    s = re.sub(r"^(my|user'?s?|the user'?s?)\s+", "", subject.strip().lower())
    s = re.sub(r"\s+", " ", re.sub(r"[^\w' -]", "", s)).strip()
    return s[:60]


def known_lines(facts: list[dict], limit_chars: int = 1400) -> list[str]:
    out, size = [], 0
    for f in facts:
        line = f"- {f['subject']}: {f['content']}"
        if size + len(line) > limit_chars:
            break
        out.append(line)
        size += len(line) + 1
    return out


def prompt_block(facts: list[dict]) -> str:
    lines = known_lines(facts)
    if not lines:
        return ""
    return ("\n\nWhat you know about the user (they told you earlier; stored only on this laptop). Use it when it "
            "helps, address them by name now and then, and don't list it back unless asked:\n" + "\n".join(lines))


def extract(model, message: str, facts: list[dict]) -> list[tuple[str, str]]:
    """Ask the local model for the facts in one message. Returns [(subject, value)], secrets removed."""
    known = "\n".join(known_lines(facts, 800)) or "(none yet)"
    raw = model.answer([{"role": "user", "content": EXTRACT.format(known=known, message=message[:1500])}],
                       max_tokens=400, fmt="json")["text"]
    try:
        items = json.loads(raw).get("facts", [])
    except (ValueError, AttributeError):
        # Cut off mid-way: keep the complete pairs.
        items = [{"subject": a, "value": b} for a, b in _PAIR.findall(raw)]
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        subject = normalise_subject(str(it.get("subject", "")))
        value = re.sub(r"\s+", " ", str(it.get("value", ""))).strip().strip(".")[:300]
        if subject and value and not is_secret(subject, value):
            out.append((subject, value))
    return out[:8]
