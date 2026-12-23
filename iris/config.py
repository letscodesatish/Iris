"""Central, validated configuration (spec section 03)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = DATA_DIR / "config.json"

ENUMS = {
    "AUTONOMY_MODE": {"Observer", "Balanced", "Autonomous"},
    "DISCIPLINE_MODE": {"Disabled", "Gentle", "Contextual", "Authorized Enforcement"},
    "RESOURCE_PROFILE": {"Eco", "Balanced", "Performance", "Gaming", "Recording", "Heavy AI"},
    "EXECUTION_PROFILE": {"Interactive", "Overnight"},
    "PRESENCE_MODE": {"Normal", "Quiet", "Do Not Disturb", "Recording", "Meeting", "Gaming", "Privacy"},
    # parakeet: English-only, most accurate here (never mis-detects the language).
    # whisper: multilingual (Hindi/Devanagari), less accurate on short English phrases.
    "STT_ENGINE": {"parakeet", "whisper"},
}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_RANGE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    OWNER_TIMEZONE: str = "Asia/Kolkata"
    WORK_START: str = "15:00"
    PERSONAL_TIME: str = "13:00-15:00"
    WORK_PREPARATION_TIME: str = "14:50"
    FOCUS_REVIEW_TIME: str = "15:10"
    UPLOAD_CADENCE_DAYS: int = 3
    ADDITIONAL_SPENDING_LIMIT_INR: int = 0
    AUTONOMY_MODE: str = "Balanced"
    DISCIPLINE_MODE: str = "Gentle"
    RESOURCE_PROFILE: str = "Balanced"
    EXECUTION_PROFILE: str = "Interactive"
    PRESENCE_MODE: str = "Normal"
    SHUTDOWN_AFTER_OVERNIGHT: bool = False
    REDUCED_MOTION: bool = False
    LOCAL_MODEL: str = "qwen3:4b-instruct"
    OLLAMA_URL: str = "http://127.0.0.1:11434"
    SERVER_PORT: int = 47821
    STT_ENGINE: str = "parakeet"
    VOICE_REPLY_WORDS: int = 60          # spoken answers are kept short; the chat window has no such limit
    WEB_ACCESS: bool = True              # look things up online (free sources, no account): see iris/web.py
    HOME_CITY: str = ""                  # used for "what's the weather?" when no place is named (else the learned city)
    READ_ALOUD_CHARS: int = 6000         # most text read out in one go ("read this to me"); scroll and ask again for more
    LEARN_ABOUT_ME: bool = True          # pick up personal facts the owner mentions and remember them locally
    # Applications CONTROL may launch. name -> command (resolved on PATH or absolute).
    APP_ALLOWLIST: dict = field(default_factory=lambda: {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "explorer": "explorer.exe",
        "paint": "mspaint.exe",
        "chrome": "chrome.exe",
        "vscode": "code",
    })

    def validate(self) -> "Config":
        for key, allowed in ENUMS.items():
            if getattr(self, key) not in allowed:
                raise ConfigError(f"{key}={getattr(self, key)!r} not in {sorted(allowed)}")
        for key in ("WORK_START", "WORK_PREPARATION_TIME", "FOCUS_REVIEW_TIME"):
            if not _HHMM.match(getattr(self, key)):
                raise ConfigError(f"{key} must be HH:MM")
        if not _RANGE.match(self.PERSONAL_TIME):
            raise ConfigError("PERSONAL_TIME must be HH:MM-HH:MM")
        if not (1 <= int(self.UPLOAD_CADENCE_DAYS) <= 60):
            raise ConfigError("UPLOAD_CADENCE_DAYS must be 1..60")
        if int(self.ADDITIONAL_SPENDING_LIMIT_INR) < 0:
            raise ConfigError("ADDITIONAL_SPENDING_LIMIT_INR cannot be negative")
        if self.SHUTDOWN_AFTER_OVERNIGHT and self.EXECUTION_PROFILE != "Overnight":
            raise ConfigError("SHUTDOWN_AFTER_OVERNIGHT requires EXECUTION_PROFILE=Overnight")
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(self.OWNER_TIMEZONE)
        except Exception:
            # Windows Python may lack tzdata; fall back to a fixed IST offset in clock.py.
            if self.OWNER_TIMEZONE != "Asia/Kolkata":
                raise ConfigError(f"Unknown timezone {self.OWNER_TIMEZONE}")
        return self

    def to_dict(self) -> dict:
        return asdict(self)


def load_config(path: Path = CONFIG_PATH) -> Config:
    known = set(Config.__dataclass_fields__)
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        unknown = set(raw) - known
        if unknown:
            raise ConfigError(f"Unknown config keys: {sorted(unknown)}")
        cfg = Config(**raw)
    else:
        cfg = Config()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    return cfg.validate()


def now_local(cfg: Config):
    """Current time in the owner's timezone (falls back to fixed IST if tzdata is absent)."""
    from datetime import datetime, timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(cfg.OWNER_TIMEZONE))
    except Exception:
        return datetime.now(timezone(timedelta(hours=5, minutes=30), "IST"))
